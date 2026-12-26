"""The real Opus re-check, with only Anthropic's HTTP API replaced."""

import io
import json
from dataclasses import replace
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import httpx2
import pytest
from anthropic import AsyncAnthropic, DefaultAsyncHttpxClient
from PIL import Image

from claimlens.claude import OpusLineRechecker
from claimlens.fakes import FakeDetector, FakeLineChecker, fake_models
from claimlens.models import Bill, Detections, LineCheck, Models, Upload

from .conftest import System
from .test_check_lines import photo_on_its_side
from .test_read_bill import BUDGET, FakeAnthropic

# 3,000 input tokens at $4 and 1,000 output tokens at $20 per million.
OPUS_COST = 32_000
AREA = {"photo": 1, "left": 0, "top": 0, "right": 392, "bottom": 784}


class Unsure(FakeLineChecker):
    """Sonnet cannot tell on the first line, so the detector's damage leaves it disputed."""

    async def check(
        self,
        claim_id: UUID,
        today: date,
        bill: Bill,
        detections: Detections,
        photos: list[Upload],
    ) -> list[LineCheck]:
        first, *rest = await super().check(claim_id, today, bill, detections, photos)
        return [first.model_copy(update={"verdict": "unclear", "photo_area": None}), *rest]


class Unnamed(Unsure):
    """As Unsure, and the second line names no part, which alone needs a reviewer."""

    async def check(
        self,
        claim_id: UUID,
        today: date,
        bill: Bill,
        detections: Detections,
        photos: list[Upload],
    ) -> list[LineCheck]:
        first, second = await super().check(claim_id, today, bill, detections, photos)
        return [first, second.model_copy(update={"part": None})]


class NothingDamaged(FakeDetector):
    async def detect(self, photos: list[Upload]) -> Detections:
        return (await super().detect(photos)).model_copy(update={"damage": []})


def opus_says(verdict: str, area: dict[str, Any] | None = AREA) -> FakeAnthropic:
    answer = {"lines": [{"line_no": 1, "verdict": verdict, "area": area}]}
    return FakeAnthropic(answer, model="claude-opus-5-6")


def models(
    system: System, api: FakeAnthropic, checker: FakeLineChecker, budget: int = BUDGET
) -> Models:
    client = AsyncAnthropic(
        api_key="test",
        max_retries=0,
        http_client=DefaultAsyncHttpxClient(transport=httpx2.MockTransport(api.handle)),
    )
    rechecker = OpusLineRechecker(client, system.store, budget)
    return fake_models(line_checker=checker, line_rechecker=rechecker)


def small_photo() -> bytes:
    data = io.BytesIO()
    Image.new("RGB", (40, 20)).save(data, "JPEG")
    return data.getvalue()


async def submit(system: System, photo: bytes | None = None) -> str:
    response = await system.submit(photos=[photo or photo_on_its_side()])
    claim_id: str = response.json()["id"]
    return claim_id


async def assess(
    system: System,
    api: FakeAnthropic,
    state: str,
    checker: FakeLineChecker | None = None,
    opus_recheck: bool = True,
) -> Any:
    claim_id = await submit(system)
    async with system.worker(models(system, api, checker or Unsure()), opus_recheck):
        return await system.wait_for(claim_id, state)


async def test_opus_settles_a_disputed_line_and_the_claim_is_approved(system: System) -> None:
    api = opus_says("supported")

    claim = await assess(system, api, "decided")

    [request] = api.requests
    assert request["model"] == "claude-opus-5-6"
    assert request["fallbacks"] == [{"model": "claude-opus-5-5"}]
    text = request["messages"][0]["content"][-1]["text"]
    assert json.loads(text.split("\n", 1)[1]) == [
        {"line_no": 1, "description": "Front bumper replacement", "part": "Front-bumper"}
    ]
    first, second = claim["findings"]
    assert (first["finding"], first["disputed"]) == ("supported", False)
    assert first["before_opus"] == "unexplained"
    assert first["evidence"]["photo_area"]["width"] == 0.5
    # The paint now has a supported line to be linked to, though Opus never saw it.
    assert (second["finding"], second["before_opus"]) == ("linked", "supported")
    assert claim["decision"]["value"] == "approved"
    assert claim["claude_costs"] == [{"model": "claude-opus-5-6", "cost_microusd": OPUS_COST}]


@pytest.mark.parametrize(
    ("verdict", "area", "finding", "disputed"),
    [
        ("unsupported", AREA, "unsupported", False),
        ("unexplained", None, "unexplained", False),
        ("unclear", None, "unexplained", True),
        ("supported", None, "unexplained", True),
    ],
    ids=["unsupported", "unexplained", "unclear", "no photo area"],
)
async def test_anything_but_supported_sends_the_claim_to_review(
    system: System, verdict: str, area: dict[str, Any] | None, finding: str, disputed: bool
) -> None:
    claim = await assess(system, opus_says(verdict, area), "in_review")

    first = claim["findings"][0]
    assert (first["finding"], first["disputed"]) == (finding, disputed)
    assert first["before_opus"] == "unexplained"


@pytest.mark.parametrize(
    ("checker", "opus_recheck"),
    [(Unnamed(), True), (Unsure(), False)],
    ids=["another reason for review", "switched off"],
)
async def test_opus_is_not_asked(
    system: System, checker: FakeLineChecker, opus_recheck: bool
) -> None:
    api = opus_says("supported")

    claim = await assess(system, api, "in_review", checker, opus_recheck)

    assert api.requests == []
    assert claim["findings"][0]["disputed"]
    assert claim["findings"][0]["before_opus"] is None


async def test_opus_is_asked_when_settling_a_line_would_also_settle_its_paint(
    system: System,
) -> None:
    # The paint is unsupported on its own, but would be linked if the part turned out supported.
    models_ = replace(models(system, opus_says("supported"), Unsure()), detector=NothingDamaged())
    claim_id = await submit(system)

    async with system.worker(models_):
        claim = await system.wait_for(claim_id, "decided")

    assert claim["findings"][1]["finding"] == "linked"


async def test_opus_calls_wait_for_the_daily_budget(system: System) -> None:
    api = opus_says("supported", {"photo": 1, "left": 0, "top": 0, "right": 20, "bottom": 10})
    # A small photo, because skipping a day prepares it again in over a hundred retries.
    first = await submit(system, small_photo())

    # Room for one call a day at its worst case.
    async with system.worker(models(system, api, Unsure(), budget=360_000)):
        await system.wait_for(first, "decided")
        second = await submit(system, small_photo())
        await system.wait_for(second, "assessing")
        await system.env.sleep(timedelta(days=1, minutes=15))
        await system.wait_for(second, "decided")

    assert len(api.requests) == 2
