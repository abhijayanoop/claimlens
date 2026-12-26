import asyncio
import subprocess
import sys
import time
from collections import Counter
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment

from claimlens.damage import PartStatus
from claimlens.fakes import (
    FakeBillReader,
    FakeDetector,
    FakeLineChecker,
    FakePhotoChecker,
    fake_models,
)
from claimlens.models import (
    Bill,
    Detections,
    Finding,
    LineCheck,
    Models,
    Recommendation,
    ReusedPhoto,
    Upload,
)
from claimlens.store import Store
from claimlens.worker import create_worker

from .conftest import System
from .test_refuse_and_fail import NoCarDetector


@pytest.fixture(scope="module")
async def env() -> AsyncIterator[WorkflowEnvironment]:
    # A real Temporal server: the time-skipping one never unlocks again after losing a worker.
    async with await WorkflowEnvironment.start_local(data_converter=pydantic_data_converter) as env:
        yield env


def counting_models(calls: Counter[str]) -> Models:
    class BillReader(FakeBillReader):
        async def read(self, claim_id: UUID, today: date, bill: Upload) -> Bill:
            calls["read_bill"] += 1
            return await super().read(claim_id, today, bill)

    class Detector(FakeDetector):
        async def detect(self, photos: list[Upload]) -> Detections:
            calls["detect_damage"] += 1
            return await super().detect(photos)

    class PhotoChecker(FakePhotoChecker):
        async def find_reused(self, claim_id: UUID, photos: list[Upload]) -> list[ReusedPhoto]:
            calls["find_reused_photos"] += 1
            return await super().find_reused(claim_id, photos)

    class LineChecker(FakeLineChecker):
        async def check(
            self,
            claim_id: UUID,
            today: date,
            bill: Bill,
            detections: Detections,
            photos: list[Upload],
        ) -> list[LineCheck]:
            calls["check_lines"] += 1
            return await super().check(claim_id, today, bill, detections, photos)

    return fake_models(BillReader(), Detector(), LineChecker(), PhotoChecker())


async def test_a_claim_finishes_after_its_worker_is_killed_without_repeating_completed_steps(
    system: System, database_url: str, tmp_path: Path
) -> None:
    claim_id = (await system.submit()).json()["id"]
    marker = tmp_path / "checking-lines"
    worker = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "tests.doomed_worker",
            database_url,
            system.temporal.service_client.config.target_host,
            str(system.store.upload_dir),
            system.task_queue,
            str(marker),
        ],
        cwd=Path(__file__).parent.parent,
    )
    try:
        deadline = time.monotonic() + 60
        while not marker.exists():
            assert worker.poll() is None, "the worker exited on its own"
            assert time.monotonic() < deadline, "the worker never reached the line check"
            await asyncio.sleep(0.05)
    finally:
        worker.kill()
        worker.wait()
    assert (await system.claim(claim_id))["state"] == "assessing"

    calls: Counter[str] = Counter()
    async with system.worker(counting_models(calls)):
        # The lost step is handed to this worker only after its two-minute timeout.
        claim = await system.wait_for(claim_id, "decided", seconds=180)
    assert claim["decision"]["value"] == "approved"
    assert calls == {"check_lines": 1}


class BrokenLineChecker(FakeLineChecker):
    async def check(
        self,
        claim_id: UUID,
        today: date,
        bill: Bill,
        detections: Detections,
        photos: list[Upload],
    ) -> list[LineCheck]:
        raise ApplicationError("broken", non_retryable=True)


@pytest.mark.parametrize(
    ("models", "state"),
    [
        (fake_models(), "decided"),
        (fake_models(detector=NoCarDetector()), "refused"),
        (fake_models(line_checker=BrokenLineChecker()), "failed"),
    ],
    ids=["approved", "refused", "failed"],
)
async def test_running_any_step_twice_leaves_the_same_stored_result(
    system: System, models: Models, state: str
) -> None:
    async def assess(store: Store) -> Any:
        claim_id = (await system.submit()).json()["id"]
        async with create_worker(system.temporal, store, models, system.task_queue):
            claim = await system.wait_for(claim_id, state)
        # What differs between any two claims is left out.
        for key in ("id", "submitted_at", "photos"):
            del claim[key]
        for finding in claim["findings"]:
            if area := finding["evidence"]["photo_area"]:
                del area["photo_id"]
        for box in claim["detections"]["parts"] + claim["detections"]["damage"]:
            del box["area"]["photo_id"]
        if claim["decision"]:
            del claim["decision"]["decided_at"]
        return claim

    once = await assess(system.store)
    twice = await assess(EverythingTwiceStore(system.store.pool, system.store.upload_dir))

    assert twice == once


class EverythingTwiceStore(Store):
    """Runs every write of an assessment twice, as when a step's result is lost and it reruns."""

    async def start_assessing(self, claim_id: UUID) -> None:
        for _ in range(2):
            await super().start_assessing(claim_id)

    async def save_detections(
        self, claim_id: UUID, found: Detections, statuses: dict[str, PartStatus]
    ) -> None:
        for _ in range(2):
            await super().save_detections(claim_id, found, statuses)

    async def finish_assessment(
        self,
        claim_id: UUID,
        bill: Bill,
        findings: list[Finding],
        recommendation: Recommendation | None,
    ) -> None:
        for _ in range(2):
            await super().finish_assessment(claim_id, bill, findings, recommendation)

    async def refuse(self, claim_id: UUID, reasons: list[str]) -> None:
        for _ in range(2):
            await super().refuse(claim_id, reasons)

    async def mark_failed(self, claim_id: UUID) -> None:
        for _ in range(2):
            await super().mark_failed(claim_id)
