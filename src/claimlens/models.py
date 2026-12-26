"""Domain types, and the interfaces the real models will implement.

Fakes and real implementations are interchangeable behind these protocols.
"""

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal, Protocol, get_args
from uuid import UUID

from pydantic import BaseModel


@dataclass(frozen=True)
class Upload:
    """A stored photo or bill."""

    id: UUID
    path: Path
    content_type: str


# Every class of the parts detector.
PartName = Literal[
    "Back-bumper",
    "Back-door",
    "Back-wheel",
    "Back-window",
    "Back-windshield",
    "Fender",
    "Front-bumper",
    "Front-door",
    "Front-wheel",
    "Front-window",
    "Grille",
    "Headlight",
    "Hood",
    "License-plate",
    "Mirror",
    "Quarter-panel",
    "Rocker-panel",
    "Roof",
    "Tail-light",
    "Trunk",
    "Windshield",
]
PARTS: tuple[PartName, ...] = get_args(PartName)

# What a bill line charges for: the part itself (replaced or repaired), or work that goes with it.
Work = Literal["part", "paint", "labour", "fitting", "other"]
# What Sonnet saw of the part a line names.
Verdict = Literal["supported", "unsupported", "unexplained", "unclear"]


class BillLine(BaseModel):
    """One charge. None means the field is on the bill but could not be read."""

    line_no: int
    description: str | None
    amount_paise: int | None


class Bill(BaseModel):
    lines: list[BillLine]
    tax_paise: int | None
    discount_paise: int | None
    printed_total_paise: int | None


class PhotoArea(BaseModel):
    """A box in one photo, as fractions of its width and height."""

    photo_id: UUID
    x: float
    y: float
    width: float
    height: float


class Box(BaseModel):
    """A part or a kind of damage that a detector found."""

    name: str
    confidence: float
    area: PhotoArea


class Detections(BaseModel):
    """Everything the detectors found in one claim's photos."""

    model_version: str
    parts: list[Box]
    damage: list[Box]


FindingValue = Literal["supported", "linked", "unsupported", "unexplained"]
DecisionValue = Literal["approved", "rejected"]


class Finding(BaseModel):
    line_no: int
    finding: FindingValue
    photo_area: PhotoArea | None = None
    linked_line_no: int | None = None
    # The detector and Sonnet disagree, or Sonnet could not tell.
    disputed: bool = False
    # What the finding was before the Opus re-check, on a line it looked at or changed.
    before_opus: FindingValue | None = None


class LineCheck(BaseModel):
    """What Sonnet makes of one bill line. The finding is worked out from it."""

    line_no: int
    part: PartName | None
    work: Work
    verdict: Verdict
    photo_area: PhotoArea | None = None


class Recheck(BaseModel):
    """What Opus makes of one disputed line."""

    line_no: int
    verdict: Verdict
    photo_area: PhotoArea | None = None


class ReusedPhoto(BaseModel):
    photo_id: UUID
    original_photo_id: UUID


@dataclass(frozen=True)
class Recommendation:
    """What the system suggests to a reviewer. It never decides the claim."""

    value: Literal["approve", "reject"]
    reasons: list[str]


class BudgetExhausted(Exception):
    """No Claude call fits in what is left of today's budget. The claim waits."""


class ClaudeCannotAnswer(Exception):
    """A Claude call cannot succeed by trying again. The claim fails."""


class BillReader(Protocol):
    async def read(self, claim_id: UUID, today: date, bill: Upload) -> Bill: ...


class Detector(Protocol):
    async def detect(self, photos: list[Upload]) -> Detections: ...


class LineChecker(Protocol):
    async def check(
        self,
        claim_id: UUID,
        today: date,
        bill: Bill,
        detections: Detections,
        photos: list[Upload],
    ) -> list[LineCheck]: ...


class LineRechecker(Protocol):
    async def recheck(
        self,
        claim_id: UUID,
        today: date,
        bill: Bill,
        disputed: list[LineCheck],
        photos: list[Upload],
    ) -> list[Recheck]: ...


class PhotoChecker(Protocol):
    async def find_reused(self, claim_id: UUID, photos: list[Upload]) -> list[ReusedPhoto]: ...


@dataclass(frozen=True)
class Models:
    bill_reader: BillReader
    detector: Detector
    line_checker: LineChecker
    line_rechecker: LineRechecker
    photo_checker: PhotoChecker
