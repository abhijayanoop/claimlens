"""Stand-ins for the real models. By default they describe one clear claim."""

from datetime import date
from uuid import UUID

from claimlens.models import (
    Bill,
    BillLine,
    BillReader,
    Box,
    Detections,
    Detector,
    Finding,
    LineChecker,
    Models,
    PhotoArea,
    PhotoChecker,
    ReusedPhoto,
    Upload,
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
        self, bill: Bill, detections: Detections, photos: list[Upload]
    ) -> list[Finding]:
        """Supports the first line with the first damage found and links the rest to it.

        With no damage found nothing explains a line, so the claim cannot be approved (ADR-0001).
        """
        if not detections.damage:
            return [Finding(line_no=line.line_no, finding="unexplained") for line in bill.lines]
        first, *rest = bill.lines
        area = detections.damage[0].area
        return [
            Finding(line_no=first.line_no, finding="supported", photo_area=area),
            *(
                Finding(line_no=line.line_no, finding="linked", linked_line_no=first.line_no)
                for line in rest
            ),
        ]


class FakePhotoChecker:
    async def find_reused(self, claim_id: UUID, photos: list[Upload]) -> list[ReusedPhoto]:
        return []


def fake_models(
    bill_reader: BillReader | None = None,
    detector: Detector | None = None,
    line_checker: LineChecker | None = None,
    photo_checker: PhotoChecker | None = None,
) -> Models:
    return Models(
        bill_reader=bill_reader or FakeBillReader(),
        detector=detector or FakeDetector(),
        line_checker=line_checker or FakeLineChecker(),
        photo_checker=photo_checker or FakePhotoChecker(),
    )
