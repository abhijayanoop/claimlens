import asyncio
import uuid
from datetime import date
from typing import Any, cast

import pytest
from temporalio.client import Client
from temporalio.service import RPCError, RPCStatusCode

from claimlens.fakes import FakeBillReader, FakeLineChecker, fake_models
from claimlens.models import Bill, Detection, Finding, Upload

from .conftest import JPEG, PDF, PNG, System


class HeldBillReader(FakeBillReader):
    """Holds the assessment until the test releases it."""

    def __init__(self) -> None:
        self.release = asyncio.Event()

    async def read(self, claim_id: uuid.UUID, today: date, bill: Upload) -> Bill:
        await self.release.wait()
        return await super().read(claim_id, today, bill)


async def test_a_clear_claim_goes_from_submitted_through_assessing_to_approved(
    system: System,
) -> None:
    response = await system.submit()

    # No worker is running yet, so the ID came back without waiting for the assessment.
    assert response.status_code == 202
    claim_id = response.json()["id"]
    submitted = await system.claim(claim_id)
    assert submitted["state"] == "submitted"
    assert submitted["findings"] == []
    assert submitted["decision"] is None

    reader = HeldBillReader()
    async with system.worker(fake_models(bill_reader=reader)):
        await system.wait_for(claim_id, "assessing")
        reader.release.set()
        claim = await system.wait_for(claim_id, "decided")

    assert claim["decision"]["value"] == "approved"
    assert claim["decision"]["decided_by"] == "system"
    assert claim["decision"]["reason"]


async def test_a_claim_shows_each_finding_with_its_evidence_and_money_in_paise(
    system: System,
) -> None:
    claim_id = (await system.submit()).json()["id"]
    async with system.worker():
        claim = await system.wait_for(claim_id, "decided")

    [photo] = claim["photos"]
    assert claim["findings"] == [
        {
            "line_no": 1,
            "description": "Front bumper replacement",
            "amount_paise": 850000,
            "finding": "supported",
            "evidence": {
                "photo_area": {
                    "photo_id": photo["id"],
                    "x": 0.2,
                    "y": 0.5,
                    "width": 0.4,
                    "height": 0.25,
                },
                "linked_line_no": None,
            },
            "correction": None,
        },
        {
            "line_no": 2,
            "description": "Front bumper painting",
            "amount_paise": 320050,
            "finding": "linked",
            "evidence": {"photo_area": None, "linked_line_no": 1},
            "correction": None,
        },
    ]
    assert claim["tax_paise"] == 210609
    assert claim["discount_paise"] == 50000
    assert claim["printed_total_paise"] == 1330659


async def test_a_claim_that_breaks_an_approval_rule_is_not_decided_by_the_system(
    system: System,
) -> None:
    class UndamagedLineChecker(FakeLineChecker):
        async def check(
            self, bill: Bill, detections: list[Detection], photos: list[Upload]
        ) -> list[Finding]:
            findings = await super().check(bill, detections, photos)
            return [f.model_copy(update={"finding": "unsupported"}) for f in findings]

    claim_id = (await system.submit()).json()["id"]
    async with system.worker(fake_models(line_checker=UndamagedLineChecker())):
        claim = await system.wait_for(claim_id, "in_review")

    assert claim["decision"] is None
    assert [f["finding"] for f in claim["findings"]] == ["unsupported", "unsupported"]


async def test_an_unknown_claim_is_not_found(system: System) -> None:
    response = await system.api.get(f"/claims/{uuid.uuid4()}")

    assert response.status_code == 404


async def test_repeating_a_submission_returns_the_same_claim_and_workflow(system: System) -> None:
    async def run_id() -> str | None:
        return (await system.temporal.get_workflow_handle(claim_id).describe()).run_id

    first = await system.submit(key="same")
    claim_id = first.json()["id"]
    first_run = await run_id()

    while_running = await system.submit(key="same")
    assert while_running.status_code == 202
    assert while_running.json()["id"] == claim_id
    assert await run_id() == first_run

    async with system.worker():
        await system.wait_for(claim_id, "decided")
        await system.temporal.get_workflow_handle(claim_id).result()

    after_decision = await system.submit(key="same")
    assert after_decision.json() == {"id": claim_id, "state": "decided"}
    assert await run_id() == first_run


async def test_simultaneous_submissions_with_one_key_make_one_claim(system: System) -> None:
    responses = await asyncio.gather(*(system.submit(key="same") for _ in range(5)))

    assert {r.status_code for r in responses} == {202}
    assert len({r.json()["id"] for r in responses}) == 1


async def test_repeating_a_submission_starts_a_workflow_that_never_started(
    system: System,
) -> None:
    class UnreachableTemporal:
        async def start_workflow(self, *args: Any, **kwargs: Any) -> None:
            raise RPCError("unreachable", RPCStatusCode.UNAVAILABLE, b"")

    async with system.api_with(cast(Client, UnreachableTemporal())) as broken_api:
        interrupted = await system.submit(key="same", api=broken_api)
    assert interrupted.status_code == 503
    assert "same Idempotency-Key" in interrupted.json()["detail"]

    claim_id = (await system.submit(key="same")).json()["id"]
    async with system.worker():
        await system.wait_for(claim_id, "decided")


@pytest.mark.parametrize(
    ("photos", "bills", "status", "message"),
    [
        ([], [PDF], 422, "between 1 and 10 photos"),
        ([JPEG] * 11, [PDF], 422, "between 1 and 10 photos"),
        ([JPEG], [], 422, "exactly one bill"),
        ([JPEG], [PDF, PDF], 422, "exactly one bill"),
        ([JPEG, PDF], [PDF], 415, "Photo 2 must be a JPEG or PNG"),
        ([JPEG, b""], [PDF], 415, "Photo 2 must be a JPEG or PNG"),
        ([JPEG], [b"MZ not a bill"], 415, "bill must be a PDF, JPEG or PNG"),
        ([JPEG + b"0" * 10 * 1024 * 1024], [PDF], 413, "Photo 1 is larger than 10 MB"),
        ([JPEG], [PDF + b"0" * 10 * 1024 * 1024], 413, "bill is larger than 10 MB"),
    ],
    ids=[
        "no photos",
        "too many photos",
        "no bill",
        "two bills",
        "pdf as photo",
        "empty photo",
        "unknown bill type",
        "photo too large",
        "bill too large",
    ],
)
async def test_unacceptable_uploads_are_turned_away_with_a_clear_message(
    system: System, photos: list[bytes], bills: list[bytes], status: int, message: str
) -> None:
    response = await system.submit(key="same", photos=photos, bills=bills)

    assert response.status_code == status
    assert message in response.json()["detail"]
    # Nothing was saved under the key, so a corrected submission goes through.
    assert (await system.submit(key="same")).status_code == 202


@pytest.mark.parametrize("bill", [PDF, JPEG, PNG], ids=["pdf", "jpeg", "png"])
async def test_a_bill_may_be_a_pdf_or_a_photo(system: System, bill: bytes) -> None:
    assert (await system.submit(photos=[JPEG, PNG], bills=[bill])).status_code == 202


async def test_a_submission_needs_an_idempotency_key(system: System) -> None:
    response = await system.api.post(
        "/claims", files=[("photos", ("a.jpg", JPEG)), ("bill", ("b.pdf", PDF))]
    )

    assert response.status_code == 422
    assert "idempotency-key" in response.text


async def test_an_oversized_request_is_turned_away_before_its_files_are_checked(
    system: System,
) -> None:
    response = await system.submit(photos=[b"not a photo" + b"0" * 10 * 1024 * 1024] * 12)

    assert response.status_code == 413
    assert "too large" in response.text.lower()
