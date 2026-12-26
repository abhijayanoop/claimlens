"""Which parts are damaged, worked out from what the detectors found."""

from dataclasses import dataclass
from typing import Literal, Protocol

from claimlens.models import Box, Detections

# Every class of the parts detector.
PARTS = (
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
)

PartStatus = Literal["damaged", "undamaged", "not found"]


@dataclass(frozen=True)
class Cutoffs:
    """Starting values, measured with training/damaged_parts.py."""

    damage: float = 0.35  # confidence
    part: float = 0.5  # confidence
    overlap: float = 0.5  # share of a damage box that must be on a part


DEFAULT_CUTOFFS = Cutoffs()


class Rectangle(Protocol):
    """In any one unit, pixels or fractions of the photo."""

    @property
    def x(self) -> float: ...
    @property
    def y(self) -> float: ...
    @property
    def width(self) -> float: ...
    @property
    def height(self) -> float: ...


def lies_on(damage: Rectangle, part: Rectangle, overlap: float = Cutoffs.overlap) -> bool:
    """Whether enough of the damage box is inside the part box."""
    width = min(damage.x + damage.width, part.x + part.width) - max(damage.x, part.x)
    height = min(damage.y + damage.height, part.y + part.height) - max(damage.y, part.y)
    return max(width, 0) * max(height, 0) >= overlap * damage.width * damage.height


def confident(found: Detections, cutoffs: Cutoffs) -> Detections:
    """Only the boxes sure enough to count."""

    def keep(boxes: list[Box], cutoff: float) -> list[Box]:
        return [box for box in boxes if box.confidence >= cutoff]

    return Detections(
        model_version=found.model_version,
        parts=keep(found.parts, cutoffs.part),
        damage=keep(found.damage, cutoffs.damage),
    )


def part_statuses(found: Detections, overlap: float) -> dict[str, PartStatus]:
    """A part is damaged if any photo shows damage on it."""
    statuses: dict[str, PartStatus] = dict.fromkeys(PARTS, "not found")
    for part in found.parts:
        if any(
            damage.area.photo_id == part.area.photo_id and lies_on(damage.area, part.area, overlap)
            for damage in found.damage
        ):
            statuses[part.name] = "damaged"
        elif statuses[part.name] == "not found":
            statuses[part.name] = "undamaged"
    return statuses
