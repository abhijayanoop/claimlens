from uuid import uuid4

import pytest

from claimlens.approval import review_recommendation
from claimlens.models import Bill, BillLine, Finding, ReusedPhoto

LIMIT = 50_000_00


def bill(first: int = 40_000_00, printed_total: int = 50_000_00) -> Bill:
    """₹40,000 + ₹8,000 of lines, plus ₹3,000 tax, minus ₹1,000 discount: ₹50,000."""
    return Bill(
        lines=[
            BillLine(line_no=1, description="Door", amount_paise=first),
            BillLine(line_no=2, description="Door paint", amount_paise=8_000_00),
        ],
        tax_paise=3_000_00,
        discount_paise=1_000_00,
        printed_total_paise=printed_total,
    )


SUPPORTED = Finding(line_no=1, finding="supported")
LINKED = Finding(line_no=2, finding="linked", linked_line_no=1)


def test_a_clear_claim_at_exactly_the_limit_is_approved() -> None:
    assert review_recommendation(bill(), [SUPPORTED, LINKED], [], LIMIT) is None


@pytest.mark.parametrize(
    ("claim_bill", "findings", "reason"),
    [
        (bill(printed_total=49_999_99), [SUPPORTED, LINKED], "come to ₹50,000.00, but"),
        (bill(), [SUPPORTED, Finding(line_no=2, finding="unsupported")], "Line 2 is unsupported"),
        (bill(), [SUPPORTED, Finding(line_no=2, finding="unexplained")], "Line 2 is unexplained"),
        (bill(), [SUPPORTED], "Line 2 has no finding"),
        (
            bill(),
            [SUPPORTED, Finding(line_no=2, finding="supported", disputed=True)],
            "Line 2 is disputed",
        ),
        (bill(), [SUPPORTED, Finding(line_no=2, finding="linked")], "Line 2 is linked, but"),
        (
            bill(),
            [SUPPORTED, Finding(line_no=2, finding="linked", linked_line_no=2)],
            "Line 2 is linked, but",
        ),
        (Bill(lines=[], tax_paise=0, discount_paise=0, printed_total_paise=0), [], "no lines"),
    ],
    ids=[
        "wrong arithmetic",
        "unsupported line",
        "unexplained line",
        "line without a finding",
        "disputed line",
        "link to nothing",
        "link to an unsupported line",
        "no lines",
    ],
)
def test_a_claim_that_breaks_a_rule_goes_to_review_with_the_reason(
    claim_bill: Bill, findings: list[Finding], reason: str
) -> None:
    recommendation = review_recommendation(claim_bill, findings, [], LIMIT)

    assert recommendation is not None
    assert recommendation.value == "reject"
    [only_reason] = recommendation.reasons
    assert reason in only_reason


def test_a_claim_with_a_reused_photo_goes_to_review_with_the_reason() -> None:
    reused = ReusedPhoto(photo_id=uuid4(), original_photo_id=uuid4())

    recommendation = review_recommendation(bill(), [SUPPORTED, LINKED], [reused], LIMIT)

    assert recommendation is not None
    assert recommendation.value == "reject"
    [reason] = recommendation.reasons
    assert str(reused.photo_id) in reason and str(reused.original_photo_id) in reason


def test_a_claim_that_is_only_over_the_limit_is_recommended_for_approval() -> None:
    over = bill(first=40_000_01, printed_total=50_000_01)

    recommendation = review_recommendation(over, [SUPPORTED, LINKED], [], LIMIT)

    assert recommendation is not None
    assert recommendation.value == "approve"
    assert recommendation.reasons == [
        "The total of ₹50,000.01 is over the automatic approval limit of ₹50,000.00."
    ]


def test_every_broken_rule_is_reported() -> None:
    over_and_wrong = bill(printed_total=60_000_00)

    recommendation = review_recommendation(over_and_wrong, [SUPPORTED], [], LIMIT)

    assert recommendation is not None
    assert recommendation.value == "reject"
    assert len(recommendation.reasons) == 3
