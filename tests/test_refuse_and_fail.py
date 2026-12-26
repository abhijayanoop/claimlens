import asyncio
import uuid
from datetime import date, timedelta
from typing import Any, cast
from uuid import UUID

import pytest
from temporalio import activity
from temporalio.client import Client, WorkflowFailureError
from temporalio.service import RPCError, RPCStatusCode

from claimlens.fakes import FakeBillReader, FakeDetector, FakeLineChecker, fake_models
from claimlens.models import (
    Bill,
    Detections,
    LineCheck,
    LineChecker,
    Models,
    Upload,
)

from .conftest import System


class NoCarDetector(FakeDetector):
    async def detect(self, photos: list[Upload]) -> Detections:
        return Detections(model_version="fake", parts=[], damage=[])


class BlankBillReader(FakeBillReader):
    async def read(self, claim_id: uuid.UUID, today: date, bill: Upload) -> Bill:
        return Bill(lines=[], tax_paise=0, discount_paise=0, printed_total_paise=0)


NO_CAR = "No photo shows a car. Upload photos of the damaged car."
BLANK_BILL = "Nothing on the bill could be read. Upload a clearer bill."


@pytest.mark.parametrize(
    ("models", "reasons"),
    [
        (fake_models(detector=NoCarDetector()), [NO_CAR]),
        (fake_models(bill_reader=BlankBillReader()), [BLANK_BILL]),
        (
            fake_models(detector=NoCarDetector(), bill_reader=BlankBillReader()),
            [NO_CAR, BLANK_BILL],
        ),
    ],
    ids=["no car", "unreadable bill", "both"],
)
async def test_a_claim_that_cannot_be_assessed_is_refused_and_says_why(
    system: System, models: Models, reasons: list[str]
) -> None:
    claim_id = (await system.submit()).json()["id"]
    async with system.worker(models):
        claim = await system.wait_for(claim_id, "refused")

    assert claim["refusal_reasons"] == reasons
    assert claim["decision"] is None
    assert claim["recommendation"] is None
    assert claim["findings"] == []
    assert (await system.api.get("/review-queue")).json() == []


class UnavailableLineChecker(FakeLineChecker):
    """An outage that never ends. Remembers how long after the first try each attempt was due."""

    def __init__(self) -> None:
        self.waits: list[timedelta] = []

    async def check(
        self,
        claim_id: UUID,
        today: date,
        bill: Bill,
        detections: Detections,
        photos: list[Upload],
    ) -> list[LineCheck]:
        info = activity.info()
        self.waits.append(info.current_attempt_scheduled_time - info.scheduled_time)
        raise ConnectionError("the model is unreachable")


async def failed_claim(system: System, line_checker: LineChecker | None = None) -> str:
    claim_id: str = (await system.submit()).json()["id"]
    models = fake_models(line_checker=line_checker or UnavailableLineChecker())
    async with system.worker(models):
        with pytest.raises(WorkflowFailureError):
            await system.env.sleep(timedelta(hours=1, minutes=5))
            await system.temporal.get_workflow_handle(claim_id).result()
    assert (await system.claim(claim_id))["state"] == "failed"
    return claim_id


async def retry(system: System, claim_id: str, api: Any = None) -> Any:
    return await (api or system.api).post(f"/claims/{claim_id}/retry")


async def test_an_outage_is_retried_with_backoff_for_up_to_an_hour_then_the_claim_fails(
    system: System,
) -> None:
    outage = UnavailableLineChecker()

    claim_id = await failed_claim(system, outage)

    gaps = [later - earlier for earlier, later in zip(outage.waits, outage.waits[1:], strict=False)]
    assert gaps[0] < gaps[1] < gaps[2]
    assert timedelta(minutes=45) < outage.waits[-1] <= timedelta(hours=1)
    claim = await system.claim(claim_id)
    assert claim["decision"] is None
    assert claim["findings"] == []
    assert (await system.api.get("/review-queue")).json() == []


async def test_retrying_a_failed_claim_returns_it_to_assessing(system: System) -> None:
    claim_id = await failed_claim(system)

    response = await retry(system, claim_id)

    assert response.status_code == 202
    assert response.json()["state"] == "assessing"
    async with system.worker():
        await system.wait_for(claim_id, "decided")


async def test_a_claim_stays_failed_when_its_retry_cannot_start(system: System) -> None:
    class UnreachableTemporal:
        async def start_workflow(self, *args: Any, **kwargs: Any) -> None:
            raise RPCError("unreachable", RPCStatusCode.UNAVAILABLE, b"")

    claim_id = await failed_claim(system)

    async with system.api_with(cast(Client, UnreachableTemporal())) as broken_api:
        response = await retry(system, claim_id, broken_api)

    assert response.status_code == 503
    assert (await system.claim(claim_id))["state"] == "failed"


async def test_only_one_of_two_simultaneous_retries_is_accepted(system: System) -> None:
    claim_id = await failed_claim(system)

    responses = await asyncio.gather(retry(system, claim_id), retry(system, claim_id))

    assert sorted(r.status_code for r in responses) == [202, 409]


async def test_only_a_failed_claim_can_be_retried(system: System) -> None:
    claim_id = (await system.submit()).json()["id"]
    early = await retry(system, claim_id)
    assert early.status_code == 409
    assert early.json()["detail"] == "This claim is submitted, not failed."

    async with system.worker():
        await system.wait_for(claim_id, "decided")
    assert (await retry(system, claim_id)).status_code == 409

    refused_id = (await system.submit()).json()["id"]
    async with system.worker(fake_models(detector=NoCarDetector())):
        await system.wait_for(refused_id, "refused")
    assert (await retry(system, refused_id)).status_code == 409

    assert (await retry(system, str(uuid.uuid4()))).status_code == 404
