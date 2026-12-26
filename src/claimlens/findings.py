"""The finding on each bill line, from what the detector, Sonnet and any Opus re-check saw.

Models say what a line is for and what the photos show. This code alone decides what agrees and
what is linked.
"""

from collections import Counter
from collections.abc import Sequence
from uuid import UUID

from claimlens.damage import PartStatus
from claimlens.models import (
    Bill,
    Finding,
    FindingValue,
    LineCheck,
    PartName,
    PhotoArea,
    Recheck,
    Verdict,
    Work,
)

# What Sonnet has to say to agree with the detector.
_AGREES: dict[PartStatus, Verdict] = {
    "damaged": "supported",
    "undamaged": "unsupported",
    "not found": "unexplained",
}

_FITTED: frozenset[Work] = frozenset({"labour", "fitting"})
_PAINTED: frozenset[Work] = _FITTED | {"paint"}

# The fixed link table: the work that normally goes with each part.
LINKS: dict[PartName, frozenset[Work]] = {
    "Back-bumper": _PAINTED,
    "Back-door": _PAINTED,
    "Back-wheel": _FITTED,
    "Back-window": _FITTED,
    "Back-windshield": _FITTED,
    "Fender": _PAINTED,
    "Front-bumper": _PAINTED,
    "Front-door": _PAINTED,
    "Front-wheel": _FITTED,
    "Front-window": _FITTED,
    "Grille": _PAINTED,
    "Headlight": _FITTED,
    "Hood": _PAINTED,
    "License-plate": _FITTED,
    "Mirror": _PAINTED,
    "Quarter-panel": _PAINTED,
    "Rocker-panel": _PAINTED,
    "Roof": _PAINTED,
    "Tail-light": _FITTED,
    "Trunk": _PAINTED,
    "Windshield": _FITTED,
}


def _cited(verdict: Verdict, area: PhotoArea | None) -> Verdict:
    """A claim about what a photo shows counts only if it says where."""
    return "unclear" if verdict in ("supported", "unsupported") and area is None else verdict


def _finding(line_no: int, verdict: Verdict, area: PhotoArea | None, disputed: bool) -> Finding:
    finding: FindingValue = "unexplained" if verdict == "unclear" else verdict
    return Finding(line_no=line_no, finding=finding, photo_area=area, disputed=disputed)


def _judged(line_no: int, check: LineCheck, status: PartStatus) -> Finding:
    """The finding on a line that names a visible part."""
    verdict = _cited(check.verdict, check.photo_area)
    return _finding(line_no, verdict, check.photo_area, verdict != _AGREES[status])


def supporting(line_nos: set[int]) -> list[Recheck]:
    """The answers that would support these lines, to see what that would lead to."""
    # The area only has to exist: these answers are never stored.
    area = PhotoArea(photo_id=UUID(int=0), x=0, y=0, width=1, height=1)
    return [Recheck(line_no=n, verdict="supported", photo_area=area) for n in line_nos]


def judge(
    bill: Bill,
    checks: list[LineCheck],
    statuses: dict[str, PartStatus],
    rechecks: Sequence[Recheck] = (),
) -> list[Finding]:
    """One finding for every line of the bill.

    Opus's answer on a disputed line replaces the finding, and settles it unless Opus cannot tell.
    """
    answers = Counter(check.line_no for check in checks)
    readable = {line.line_no for line in bill.lines if line.description is not None}
    # A line answered twice is left out, like one not answered: neither answer can be trusted.
    named = {
        check.line_no: (check, check.part)
        for check in checks
        if check.part is not None
        # Only the part itself and the work in the table can be seen on it.
        and (check.work == "part" or check.work in LINKS[check.part])
        and answers[check.line_no] == 1
        and check.line_no in readable
    }
    judged = {
        line_no: _judged(line_no, check, statuses.get(part, "not found"))
        for line_no, (check, part) in named.items()
    }

    rechecked = Counter(recheck.line_no for recheck in rechecks)
    for recheck in rechecks:
        line_no = recheck.line_no
        if rechecked[line_no] == 1 and line_no in judged and judged[line_no].disputed:
            verdict = _cited(recheck.verdict, recheck.photo_area)
            judged[line_no] = _finding(line_no, verdict, recheck.photo_area, verdict == "unclear")

    # The line each part's work can be linked to. Agreed lines come last, so they win.
    anchors = {
        part: line_no
        for line_no, (check, part) in sorted(
            named.items(), key=lambda item: not judged[item[0]].disputed
        )
        if check.work == "part" and judged[line_no].finding == "supported"
    }
    for line_no, (check, part) in named.items():
        if check.work in LINKS[part] and part in anchors:
            judged[line_no] = Finding(
                line_no=line_no, finding="linked", linked_line_no=anchors[part]
            )

    return [
        judged.get(line.line_no) or Finding(line_no=line.line_no, finding="unexplained")
        for line in bill.lines
    ]
