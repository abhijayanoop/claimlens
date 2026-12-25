import asyncio
import uuid
from datetime import date
from typing import Any
from uuid import UUID

import pytest

from claimlens.fakes import FakeBillReader, FakeLineChecker, FakePhotoChecker, fake_models
from claimlens.models import Bill, Detection, Finding, Models, ReusedPhoto, Upload

from .conftest import System


class UndamagedLineChecker(FakeLineChecker):
    """Finds the first line unsupported, which also breaks the second line's link to it."""

    async def check(
        self, bill: Bill, detections: list[Detection], photos: list[Upload]
    ) -> list[Finding]:
        first, *rest = await super().check(bill, detections, photos)
        return [first.model_copy(update={"finding": "unsupported"}), *rest]


class WrongTotalBillReader(FakeBillReader):
    async def read(self, claim_id: uuid.UUID, today: date, bill: Upload) -> Bill:
        return (await super().read(claim_id, today, bill)).model_copy(
            update={"printed_total_paise": 1}
        )


class ReusedPhotoChecker(FakePhotoChecker):
    async def find_reused(self, claim_id: UUID, photos: list[Upload]) -> list[ReusedPhoto]:
        return [ReusedPhoto(photo_id=photo.id, original_photo_id=uuid.uuid4()) for photo in photos]


async def claim_in_review(system: System, models: Models | None = None) -> Any:
    claim_id = (await system.submit()).json()["id"]
    async with system.worker(models or fake_models(line_checker=UndamagedLineChecker())):
        return await system.wait_for(claim_id, "in_review")


async def queue(system: System) -> Any:
    response = await system.api.get("/review-queue")
    assert response.status_code == 200, response.text
    return response.json()


async def test_the_review_queue_lists_only_claims_in_review_oldest_first_with_reasons(
    system: System,
) -> None:
    approved_id = (await system.submit()).json()["id"]
    async with system.worker():
        await system.wait_for(approved_id, "decided")
    first = await claim_in_review(system)
    second = await claim_in_review(system)

    assert await queue(system) == [
        {
            "id": claim["id"],
            "submitted_at": claim["submitted_at"],
            "recommendation": {
                "value": "reject",
                "reasons": [
                    "Line 1 is unsupported: the photos show the part undamaged.",
                    "Line 2 is linked, but not to a supported line.",
                ],
            },
        }
        for claim in (first, second)
    ]
    assert first["recommendation"] == (await queue(system))[0]["recommendation"]


async def decide(system: System, claim_id: str, value: str, reason: str = "Checked.") -> Any:
    return await system.api.post(
        f"/claims/{claim_id}/decision", json={"value": value, "reason": reason}
    )


@pytest.mark.parametrize("value", ["approved", "rejected"])
async def test_a_reviewer_decides_a_claim_with_a_reason(system: System, value: str) -> None:
    claim = await claim_in_review(system)

    response = await decide(system, claim["id"], value, "  Called the garage.  ")

    assert response.status_code == 200
    decided = response.json()
    assert decided["state"] == "decided"
    assert decided["decision"]["value"] == value
    assert decided["decision"]["decided_by"] == "reviewer"
    assert decided["decision"]["reason"] == "Called the garage."
    assert decided["decision"]["decided_at"]
    assert decided["recommendation"] == claim["recommendation"]
    assert await system.claim(claim["id"]) == decided
    assert await queue(system) == []


@pytest.mark.parametrize(
    "body",
    [
        {"value": "rejected"},
        {"value": "rejected", "reason": " \n"},
        {"value": "refused", "reason": "Checked."},
        {"reason": "Checked."},
    ],
    ids=["no reason", "blank reason", "unknown value", "no value"],
)
async def test_an_incomplete_decision_is_turned_away(system: System, body: dict[str, str]) -> None:
    claim = await claim_in_review(system)

    response = await system.api.post(f"/claims/{claim['id']}/decision", json=body)

    assert response.status_code == 422
    assert (await system.claim(claim["id"]))["state"] == "in_review"


async def test_when_two_decisions_arrive_at_once_one_wins_and_the_other_conflicts(
    system: System,
) -> None:
    claim = await claim_in_review(system)

    responses = await asyncio.gather(
        decide(system, claim["id"], "approved"), decide(system, claim["id"], "rejected")
    )

    assert sorted(r.status_code for r in responses) == [200, 409]
    [winner] = [r.json() for r in responses if r.status_code == 200]
    [loser] = [r.json() for r in responses if r.status_code == 409]
    assert "decided" in loser["detail"]
    assert await system.claim(claim["id"]) == winner


async def test_only_a_claim_in_review_can_be_decided(system: System) -> None:
    claim_id = (await system.submit()).json()["id"]
    assert (await decide(system, claim_id, "rejected")).status_code == 409

    async with system.worker():
        approved = await system.wait_for(claim_id, "decided")
    assert (await decide(system, claim_id, "rejected")).status_code == 409
    assert await system.claim(claim_id) == approved

    assert (await decide(system, str(uuid.uuid4()), "rejected")).status_code == 404


async def test_a_claim_waits_in_review_with_nothing_left_running_that_could_decide_it(
    system: System,
) -> None:
    claim_id = (await system.submit()).json()["id"]
    async with system.worker(fake_models(line_checker=UndamagedLineChecker())):
        # The test server skips over any timer, so a decision by timeout would show up here.
        await system.temporal.get_workflow_handle(claim_id).result()

    claim = await system.claim(claim_id)
    assert claim["state"] == "in_review"
    assert claim["decision"] is None


async def test_the_system_does_not_reject_even_when_everything_is_wrong(system: System) -> None:
    claim = await claim_in_review(
        system,
        fake_models(
            bill_reader=WrongTotalBillReader(),
            line_checker=UndamagedLineChecker(),
            photo_checker=ReusedPhotoChecker(),
        ),
    )

    assert claim["decision"] is None
    assert claim["recommendation"]["value"] == "reject"
    assert len(claim["recommendation"]["reasons"]) == 4


async def correct(system: System, claim_id: str, line_no: int, **body: Any) -> Any:
    return await system.api.put(f"/claims/{claim_id}/findings/{line_no}/correction", json=body)


async def test_a_correction_is_kept_beside_the_original_finding(system: System) -> None:
    claim = await claim_in_review(system)
    assert [f["correction"] for f in claim["findings"]] == [None, None]

    await correct(system, claim["id"], 1, finding="unexplained")
    response = await correct(system, claim["id"], 1, finding="supported")
    assert response.status_code == 200
    response = await correct(system, claim["id"], 2, finding="linked", linked_line_no=1)
    assert response.status_code == 200

    corrected = await system.claim(claim["id"])
    assert response.json() == corrected
    assert corrected == claim | {
        "findings": [
            claim["findings"][0] | {"correction": {"finding": "supported", "linked_line_no": None}},
            claim["findings"][1] | {"correction": {"finding": "linked", "linked_line_no": 1}},
        ]
    }
    assert corrected["findings"][0]["finding"] == "unsupported"

    decided = (await decide(system, claim["id"], "approved")).json()
    assert decided["findings"] == corrected["findings"]


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"finding": "fine"}, "finding"),
        ({"finding": "linked"}, "must name another, supported line"),
        ({"finding": "linked", "linked_line_no": 2}, "must name another, supported line"),
        ({"finding": "linked", "linked_line_no": 9}, "must name another, supported line"),
        ({"finding": "linked", "linked_line_no": 1}, "must name another, supported line"),
        ({"finding": "supported", "linked_line_no": 1}, "Only a linked finding"),
    ],
    ids=[
        "unknown finding",
        "no link",
        "link to itself",
        "link to no line",
        "link to an unsupported line",
        "needless link",
    ],
)
async def test_an_invalid_correction_is_turned_away(
    system: System, body: dict[str, Any], message: str
) -> None:
    claim = await claim_in_review(system)

    response = await correct(system, claim["id"], 2, **body)

    assert response.status_code == 422
    assert message in response.text
    assert await system.claim(claim["id"]) == claim


async def test_only_a_line_of_a_claim_in_review_can_be_corrected(system: System) -> None:
    submitted_id = (await system.submit()).json()["id"]
    early = await correct(system, submitted_id, 1, finding="linked", linked_line_no=2)
    assert early.status_code == 409

    claim = await claim_in_review(system)
    missing_line = await correct(system, claim["id"], 9, finding="supported")
    assert missing_line.status_code == 404
    missing_claim = await correct(system, str(uuid.uuid4()), 1, finding="supported")
    assert missing_claim.status_code == 404

    decided = (await decide(system, claim["id"], "rejected")).json()
    late = await correct(system, claim["id"], 1, finding="supported")
    assert late.status_code == 409
    assert await system.claim(claim["id"]) == decided
