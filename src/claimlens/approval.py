"""The automatic approval rule (ADR-0001). Models supply evidence; this code decides."""

from claimlens.models import Bill, Finding, ReusedPhoto

# Total up to which the system may approve on its own: ₹50,000.
DEFAULT_APPROVAL_LIMIT_PAISE = 50_000_00


def can_approve(
    bill: Bill, findings: list[Finding], reused: list[ReusedPhoto], limit_paise: int
) -> bool:
    by_line = {finding.line_no: finding for finding in findings}
    supported = {finding.line_no for finding in findings if finding.finding == "supported"}

    def accounted_for(line_no: int) -> bool:
        finding = by_line.get(line_no)
        return line_no in supported or (
            finding is not None
            and finding.finding == "linked"
            and finding.linked_line_no in supported
        )

    total = sum(line.amount_paise for line in bill.lines) + bill.tax_paise - bill.discount_paise
    return (
        bool(bill.lines)
        and all(accounted_for(line.line_no) for line in bill.lines)
        and not reused
        and total == bill.printed_total_paise
        and bill.printed_total_paise <= limit_paise
    )
