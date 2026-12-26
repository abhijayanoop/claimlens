"""The automatic approval rule (ADR-0001). Models supply evidence; this code decides."""

from typing import Literal

from claimlens.models import Bill, Detections, Finding, Recommendation, ReusedPhoto

# Total up to which the system may approve on its own: ₹50,000.
DEFAULT_APPROVAL_LIMIT_PAISE = 50_000_00

APPROVAL_REASON = (
    "Every bill line is supported or linked, no photo is reused, the bill adds up"
    " and the total is within the automatic approval limit."
)


def refusal_reasons(bill: Bill, detections: Detections) -> list[str]:
    """What makes a claim impossible to assess, or nothing if it can be assessed."""
    reasons = (
        [] if detections.parts else ["No photo shows a car. Upload photos of the damaged car."]
    )
    if not any(line.description or line.amount_paise is not None for line in bill.lines):
        reasons.append("Nothing on the bill could be read. Upload a clearer bill.")
    return reasons


def review_recommendation(
    bill: Bill, findings: list[Finding], reused: list[ReusedPhoto], limit_paise: int
) -> Recommendation | None:
    """Why a reviewer must decide the claim, or None if the system may approve it."""
    by_line = {finding.line_no: finding for finding in findings}
    supported = {finding.line_no for finding in findings if finding.finding == "supported"}

    reasons = [] if bill.lines else ["The bill has no lines."]
    for line in bill.lines:
        finding = by_line.get(line.line_no)
        if finding is None:
            reasons.append(f"Line {line.line_no} has no finding.")
        elif finding.disputed:
            reasons.append(
                f"Line {line.line_no} is disputed:"
                " the detector and Claude do not agree on it, or Claude could not tell."
            )
        elif finding.finding == "unsupported":
            reasons.append(
                f"Line {line.line_no} is unsupported: the photos show the part undamaged."
            )
        elif finding.finding == "unexplained":
            reasons.append(
                f"Line {line.line_no} is unexplained:"
                " nothing in the photos or the bill accounts for it."
            )
        elif finding.finding == "linked" and finding.linked_line_no not in supported:
            reasons.append(f"Line {line.line_no} is linked, but not to a supported line.")
    for photo in reused:
        reasons.append(
            f"Photo {photo.photo_id} reuses photo {photo.original_photo_id} from another claim."
        )
    unreadable = [
        f"Line {line.line_no}'s {field}"
        for line in bill.lines
        for field, value in (("description", line.description), ("amount", line.amount_paise))
        if value is None
    ]
    unreadable += [
        f"The {field}"
        for field, value in (
            ("tax", bill.tax_paise),
            ("discount", bill.discount_paise),
            ("printed total", bill.printed_total_paise),
        )
        if value is None
    ]
    reasons += [f"{field} is unreadable." for field in unreadable]

    amounts = [line.amount_paise for line in bill.lines if line.amount_paise is not None]
    if (
        len(amounts) == len(bill.lines)
        and bill.tax_paise is not None
        and bill.discount_paise is not None
        and bill.printed_total_paise is not None
    ):
        total = sum(amounts) + bill.tax_paise - bill.discount_paise
        if total != bill.printed_total_paise:
            reasons.append(
                f"The lines plus tax minus discount come to {_rupees(total)},"
                f" but the printed total is {_rupees(bill.printed_total_paise)}."
            )

    # Being over the limit says nothing against the claim, so alone it still suggests approval.
    value: Literal["approve", "reject"] = "reject" if reasons else "approve"
    if bill.printed_total_paise is not None and bill.printed_total_paise > limit_paise:
        reasons.append(
            f"The total of {_rupees(bill.printed_total_paise)} is over"
            f" the automatic approval limit of {_rupees(limit_paise)}."
        )
    return Recommendation(value, reasons) if reasons else None


def _rupees(paise: int) -> str:
    return f"₹{paise / 100:,.2f}"
