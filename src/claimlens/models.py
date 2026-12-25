"""Domain types, and the interfaces the real models will implement.

Fakes and real implementations are interchangeable behind these protocols.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel


@dataclass(frozen=True)
class Upload:
    """A stored photo or bill."""

    id: UUID
    path: Path
    content_type: str


class BillLine(BaseModel):
    line_no: int
    description: str
    amount_paise: int


class Bill(BaseModel):
    lines: list[BillLine]
    tax_paise: int
    discount_paise: int
    printed_total_paise: int


class PhotoArea(BaseModel):
    """A box in one photo, as fractions of its width and height."""

    photo_id: UUID
    x: float
    y: float
    width: float
    height: float


class Detection(BaseModel):
    part: str
    damaged: bool
    area: PhotoArea


FindingValue = Literal["supported", "linked", "unsupported", "unexplained"]
DecisionValue = Literal["approved", "rejected"]


class Finding(BaseModel):
    line_no: int
    finding: FindingValue
    photo_area: PhotoArea | None = None
    linked_line_no: int | None = None


class ReusedPhoto(BaseModel):
    photo_id: UUID
    original_photo_id: UUID


@dataclass(frozen=True)
class Recommendation:
    """What the system suggests to a reviewer. It never decides the claim."""

    value: Literal["approve", "reject"]
    reasons: list[str]


class BillReader(Protocol):
    async def read(self, bill: Upload) -> Bill: ...


class Detector(Protocol):
    async def detect(self, photos: list[Upload]) -> list[Detection]: ...


class LineChecker(Protocol):
    async def check(
        self, bill: Bill, detections: list[Detection], photos: list[Upload]
    ) -> list[Finding]: ...


class PhotoChecker(Protocol):
    async def find_reused(self, claim_id: UUID, photos: list[Upload]) -> list[ReusedPhoto]: ...


@dataclass(frozen=True)
class Models:
    bill_reader: BillReader
    detector: Detector
    line_checker: LineChecker
    photo_checker: PhotoChecker
