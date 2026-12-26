"""Stand-ins for the real models. By default they describe one clear claim."""

from datetime import date
from typing import cast
from uuid import UUID

from claimlens.models import (
    Bill,
    BillLine,
    BillReader,
    Box,
    Detections,
    Detector,
    LineCheck,
    LineChecker,
    LineRechecker,
    Models,
    PartName,
    PhotoArea,
    PhotoChecker,
    Recheck,
    ReusedPhoto,
    Upload,
    Verdict,
)


class FakeBillReader:
    async def read(self, claim_id: UUID, today: date, bill: Upload) -> Bill:
        return Bill(
            lines=[
                BillLine(line_no=1, description="Front bumper replacement", amount_paise=8_500_00),
                BillLine(line_no=2, description="Front bumper painting", amount_paise=3_200_50),
            ],
            tax_paise=2_106_09,
            discount_paise=500_00,
            printed_total_paise=13_306_59,
        )


class FakeDetector:
    async def detect(self, photos: list[Upload]) -> Detections:
        photo_id = photos[0].id
        part = PhotoArea(photo_id=photo_id, x=0.1, y=0.45, width=0.6, height=0.35)
        damage = PhotoArea(photo_id=photo_id, x=0.2, y=0.5, width=0.4, height=0.25)
        return Detections(
            model_version="fake",
            parts=[Box(name="Front-bumper", confidence=0.9, area=part)],
            damage=[Box(name="Dent", confidence=0.8, area=damage)],
        )


class FakeLineChecker:
    async def check(
        self,
        claim_id: UUID,
        today: date,
        bill: Bill,
        detections: Detections,
        photos: list[Upload],
    ) -> list[LineCheck]:
        """Takes the first line for the first part found, and the rest for its paint.

        It says what a detector that found damage on that part would: supported if there is any
        damage, else unsupported.
        """
        part = cast(PartName, detections.parts[0].name)
        verdict: Verdict = "supported" if detections.damage else "unsupported"
        area = (detections.damage or detections.parts)[0].area
        return [
            LineCheck(
                line_no=line.line_no,
                part=part,
                work="part" if number == 0 else "paint",
                verdict=verdict,
                photo_area=area,
            )
            for number, line in enumerate(bill.lines)
        ]


class FakeLineRechecker:
    async def recheck(
        self,
        claim_id: UUID,
        today: date,
        bill: Bill,
        disputed: list[LineCheck],
        photos: list[Upload],
    ) -> list[Recheck]:
        """Settles nothing."""
        return []


class FakePhotoChecker:
    async def find_reused(self, claim_id: UUID, photos: list[Upload]) -> list[ReusedPhoto]:
        return []


def fake_models(
    bill_reader: BillReader | None = None,
    detector: Detector | None = None,
    line_checker: LineChecker | None = None,
    photo_checker: PhotoChecker | None = None,
    line_rechecker: LineRechecker | None = None,
) -> Models:
    return Models(
        bill_reader=bill_reader or FakeBillReader(),
        detector=detector or FakeDetector(),
        line_checker=line_checker or FakeLineChecker(),
        line_rechecker=line_rechecker or FakeLineRechecker(),
        photo_checker=photo_checker or FakePhotoChecker(),
    )
