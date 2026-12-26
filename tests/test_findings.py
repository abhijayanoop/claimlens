"""The agreement rules and the link table, over every combination."""

from uuid import uuid4

import pytest

from claimlens.damage import PartStatus
from claimlens.findings import judge
from claimlens.models import (
    PARTS,
    Bill,
    BillLine,
    Finding,
    FindingValue,
    LineCheck,
    PartName,
    PhotoArea,
    Verdict,
    Work,
)

AREA = PhotoArea(photo_id=uuid4(), x=0.1, y=0.1, width=0.5, height=0.5)


def bill(*descriptions: str | None) -> Bill:
    return Bill(
        lines=[
            BillLine(line_no=n, description=description, amount_paise=100)
            for n, description in enumerate(descriptions, start=1)
        ],
        tax_paise=0,
        discount_paise=0,
        printed_total_paise=100 * len(descriptions),
    )


def check(
    line_no: int,
    part: PartName | None = "Hood",
    work: Work = "part",
    verdict: Verdict = "supported",
    area: PhotoArea | None = AREA,
) -> LineCheck:
    return LineCheck(line_no=line_no, part=part, work=work, verdict=verdict, photo_area=area)


@pytest.mark.parametrize(
    ("status", "verdict", "finding", "disputed"),
    [
        ("damaged", "supported", "supported", False),
        ("damaged", "unsupported", "unsupported", True),
        ("damaged", "unexplained", "unexplained", True),
        ("damaged", "unclear", "unexplained", True),
        ("undamaged", "supported", "supported", True),
        ("undamaged", "unsupported", "unsupported", False),
        ("undamaged", "unexplained", "unexplained", True),
        ("undamaged", "unclear", "unexplained", True),
        ("not found", "supported", "supported", True),
        ("not found", "unsupported", "unsupported", True),
        ("not found", "unexplained", "unexplained", False),
        ("not found", "unclear", "unexplained", True),
    ],
)
def test_the_detector_and_sonnet_agree_or_the_line_is_disputed(
    status: PartStatus, verdict: Verdict, finding: FindingValue, disputed: bool
) -> None:
    [judged] = judge(bill("Hood"), [check(1, verdict=verdict)], {"Hood": status})

    assert judged == Finding(line_no=1, finding=finding, photo_area=AREA, disputed=disputed)


@pytest.mark.parametrize("verdict", ["supported", "unsupported"])
def test_a_verdict_with_no_photo_area_counts_as_unclear(verdict: Verdict) -> None:
    [judged] = judge(bill("Hood"), [check(1, verdict=verdict, area=None)], {"Hood": "damaged"})

    assert judged == Finding(line_no=1, finding="unexplained", disputed=True)


PAINTED = {
    "Back-bumper",
    "Back-door",
    "Fender",
    "Front-bumper",
    "Front-door",
    "Grille",
    "Hood",
    "Mirror",
    "Quarter-panel",
    "Rocker-panel",
    "Roof",
    "Trunk",
}


@pytest.mark.parametrize("part", PARTS)
@pytest.mark.parametrize("work", ["paint", "labour", "fitting", "other"])
def test_only_work_in_the_table_is_linked_to_its_part(part: PartName, work: Work) -> None:
    checks = [check(1, part), check(2, part, work, verdict="unexplained", area=None)]

    [_, second] = judge(bill("Part", "Work"), checks, {part: "damaged"})

    if work in ("labour", "fitting") or (work == "paint" and part in PAINTED):
        assert second == Finding(line_no=2, finding="linked", linked_line_no=1)
    else:
        # Neither the part nor work that goes with it, so seeing damage there says nothing.
        assert second == Finding(line_no=2, finding="unexplained")


@pytest.mark.parametrize(
    ("anchor", "status"),
    [
        (check(1, "Roof"), "damaged"),
        (check(1, verdict="unsupported"), "undamaged"),
        (check(1, work="labour"), "damaged"),
    ],
    ids=["another part", "unsupported part", "not the part itself"],
)
def test_a_link_needs_a_supported_line_for_the_same_part(
    anchor: LineCheck, status: PartStatus
) -> None:
    checks = [anchor, check(2, work="paint", verdict="unexplained", area=None)]
    statuses: dict[str, PartStatus] = {"Hood": status, "Roof": "damaged"}

    [_, second] = judge(bill("First", "Hood paint"), checks, statuses)

    assert second.finding == "unexplained"
    assert second.linked_line_no is None


def test_a_link_prefers_an_agreed_line_and_may_come_before_it() -> None:
    checks = [check(1, work="paint"), check(2, area=None), check(3)]

    [first, _, _] = judge(bill("Paint", "Hood", "Hood again"), checks, {"Hood": "damaged"})

    assert first == Finding(line_no=1, finding="linked", linked_line_no=3)


def test_work_is_linked_to_a_disputed_supported_line_which_still_needs_review() -> None:
    [first, second] = judge(
        bill("Hood", "Hood paint"),
        [check(1), check(2, work="paint")],
        {"Hood": "undamaged"},
    )

    assert first.disputed and first.finding == "supported"
    assert second == Finding(line_no=2, finding="linked", linked_line_no=1)


@pytest.mark.parametrize(
    ("description", "checks"),
    [
        ("Sundries", [check(1, part=None)]),
        (None, [check(1)]),
        ("Hood", []),
        ("Hood", [check(1), check(1)]),
    ],
    ids=["no visible part", "unreadable", "not checked", "checked twice"],
)
def test_a_line_with_nothing_to_judge_is_unexplained(
    description: str | None, checks: list[LineCheck]
) -> None:
    [judged] = judge(bill(description), checks, {"Hood": "damaged"})

    assert judged == Finding(line_no=1, finding="unexplained")
