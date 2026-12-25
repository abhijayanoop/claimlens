from uuid import uuid4

import pytest

from claimlens.approval import can_approve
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
    assert can_approve(bill(), [SUPPORTED, LINKED], [], LIMIT)


@pytest.mark.parametrize(
    ("claim_bill", "findings"),
    [
        (bill(first=40_000_01, printed_total=50_000_01), [SUPPORTED, LINKED]),
        (bill(printed_total=49_999_99), [SUPPORTED, LINKED]),
        (bill(), [SUPPORTED, Finding(line_no=2, finding="unsupported")]),
        (bill(), [SUPPORTED, Finding(line_no=2, finding="unexplained")]),
        (bill(), [SUPPORTED]),
        (bill(), [SUPPORTED, Finding(line_no=2, finding="linked")]),
        (bill(), [SUPPORTED, Finding(line_no=2, finding="linked", linked_line_no=2)]),
        (Bill(lines=[], tax_paise=0, discount_paise=0, printed_total_paise=0), []),
    ],
    ids=[
        "over the limit",
        "wrong arithmetic",
        "unsupported line",
        "unexplained line",
        "line without a finding",
        "link to nothing",
        "link to an unsupported line",
        "no lines",
    ],
)
def test_a_claim_that_breaks_a_rule_is_not_approved(
    claim_bill: Bill, findings: list[Finding]
) -> None:
    assert not can_approve(claim_bill, findings, [], LIMIT)


def test_a_claim_with_a_reused_photo_is_not_approved() -> None:
    reused = ReusedPhoto(photo_id=uuid4(), original_photo_id=uuid4())

    assert not can_approve(bill(), [SUPPORTED, LINKED], [reused], LIMIT)
