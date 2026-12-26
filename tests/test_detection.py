import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from PIL import Image

from claimlens.damage import DEFAULT_CUTOFFS, Cutoffs
from claimlens.detector import Found, create_detector_app
from claimlens.detector_client import DetectorService
from claimlens.fakes import FakeDetector, fake_models
from claimlens.models import PARTS, Box, Detections, PhotoArea, Upload
from claimlens.worker import create_worker

from .conftest import System


class ScriptedDetector(FakeDetector):
    """Finds the same boxes on the first photo, each given as (name, confidence, x, width)."""

    def __init__(self, parts: list[tuple[Any, ...]], damage: list[tuple[Any, ...]]) -> None:
        self.parts, self.damage = parts, damage

    async def detect(self, photos: list[Upload]) -> Detections:
        def boxes(rows: list[tuple[Any, ...]]) -> list[Box]:
            return [
                Box(
                    name=name,
                    confidence=confidence,
                    area=PhotoArea(photo_id=photos[0].id, x=x, y=0, width=width, height=1),
                )
                for name, confidence, x, width in rows
            ]

        return Detections(model_version="v1", parts=boxes(self.parts), damage=boxes(self.damage))


async def assess(
    system: System,
    detector: FakeDetector,
    state: str = "decided",
    cutoffs: Cutoffs = DEFAULT_CUTOFFS,
) -> Any:
    claim_id = (await system.submit()).json()["id"]
    models = fake_models(detector=detector)
    async with create_worker(
        system.temporal, system.store, models, system.task_queue, cutoffs=cutoffs
    ):
        return await system.wait_for(claim_id, state)


async def test_a_claim_shows_what_was_found_where_and_by_which_model(system: System) -> None:
    detector = ScriptedDetector([("Hood", 0.9, 0.0, 0.4)], [("Dent", 0.8, 0.1, 0.2)])

    claim = await assess(system, detector)

    [photo] = claim["photos"]
    found = claim["detections"]
    assert found["model_version"] == "v1"
    assert found["parts"] == [
        {
            "name": "Hood",
            "confidence": 0.9,
            "area": {"photo_id": photo["id"], "x": 0.0, "y": 0.0, "width": 0.4, "height": 1.0},
        }
    ]
    assert [(d["name"], d["confidence"], d["area"]["x"]) for d in found["damage"]] == [
        ("Dent", 0.8, 0.1)
    ]


async def test_each_part_is_damaged_undamaged_or_not_found(system: System) -> None:
    detector = ScriptedDetector(
        [("Hood", 0.9, 0.0, 0.3), ("Roof", 0.9, 0.5, 0.3)],
        # Two thirds of the first lies on the hood, one third of the second on the roof.
        [("Dent", 0.9, 0.2, 0.15), ("Scratch", 0.9, 0.7, 0.3)],
    )

    statuses = (await assess(system, detector))["detections"]["part_statuses"]

    assert set(statuses) == set(PARTS)
    assert statuses["Hood"] == "damaged"
    assert statuses["Roof"] == "undamaged"
    assert statuses["Trunk"] == "not found"


@pytest.mark.parametrize(
    ("cutoffs", "status", "shown"),
    [
        (Cutoffs(), "undamaged", 0),
        (Cutoffs(damage=0.2), "damaged", 1),
        (Cutoffs(damage=0.2, overlap=0.9), "undamaged", 1),
    ],
    ids=["unsure damage is dropped", "lower damage cut-off", "stricter overlap"],
)
async def test_the_cutoffs_decide_what_counts(
    system: System, cutoffs: Cutoffs, status: str, shown: int
) -> None:
    detector = ScriptedDetector([("Hood", 0.9, 0.0, 0.3)], [("Dent", 0.3, 0.2, 0.15)])
    # Sonnet's "supported" needs the detector to see damage on the part too.
    state = "decided" if status == "damaged" else "in_review"

    found = (await assess(system, detector, state, cutoffs))["detections"]

    assert found["part_statuses"]["Hood"] == status
    assert len(found["damage"]) == shown


async def test_damage_without_a_confident_part_means_no_car(system: System) -> None:
    detector = ScriptedDetector([("Hood", 0.4, 0.0, 0.4)], [("Dent", 0.9, 0.1, 0.2)])

    claim = await assess(system, detector, "refused")

    assert claim["refusal_reasons"] == ["No photo shows a car. Upload photos of the damaged car."]
    assert claim["detections"]["model_version"] == "v1"


async def test_a_car_with_no_damage_found_is_assessed_but_never_approved(system: System) -> None:
    claim = await assess(system, ScriptedDetector([("Hood", 0.9, 0.0, 0.4)], []), "in_review")

    assert claim["detections"]["part_statuses"]["Hood"] == "undamaged"


def test_the_part_names_are_the_ones_the_detector_was_trained_on() -> None:
    results = Path(__file__).parents[1] / "training" / "results" / "parts.json"
    trained = json.loads(results.read_text("utf-8"))["test"]["per_class"]

    assert set(PARTS) == set(trained)


async def test_the_detector_service_places_boxes_on_the_upright_photo(tmp_path: Path) -> None:
    sizes = []

    def find(image: Image.Image) -> tuple[list[Found], list[Found]]:
        sizes.append(image.size)
        # In pixels, as (name, confidence, left, top, right, bottom). The second sticks out.
        return [("Hood", 0.9, 10, 20, 50, 60)], [("Dent", 0.5, -10, 0, 25, 200)]

    photo = tmp_path / "photo"
    exif = Image.Exif()
    exif[0x0112] = 6  # stored lying on its side, as phones do
    Image.new("RGB", (200, 100)).save(photo, "JPEG", exif=exif)
    app = create_detector_app(find, "v7", lambda image: [0.0])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://d") as client:
        upload = Upload(uuid4(), photo, "image/jpeg")
        found = await DetectorService(client).detect([upload])

    assert sizes == [(100, 200)]
    assert found.model_version == "v7"
    [part], [damage] = found.parts, found.damage
    assert part.area.photo_id == upload.id
    sides = [(a.x, a.y, a.width, a.height) for a in (part.area, damage.area)]
    assert sides == [pytest.approx((0.1, 0.1, 0.4, 0.2)), pytest.approx((0, 0, 0.25, 1))]


async def test_a_photo_that_cannot_be_opened_shows_nothing(tmp_path: Path) -> None:
    photo = tmp_path / "photo"
    photo.write_bytes(b"\xff\xd8\xff\xe0 not really a photo")
    app = create_detector_app(
        lambda image: ([("Hood", 0.9, 0, 0, 1, 1)], []), "v7", lambda image: [1.0]
    )

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://d") as client:
        service = DetectorService(client)
        upload = Upload(uuid4(), photo, "image/jpeg")
        found = await service.detect([upload])
        embedding = await service.embed(upload)

    assert found == Detections(model_version="v7", parts=[], damage=[])
    assert embedding is None


async def test_the_detector_service_embeds_the_upright_photo(tmp_path: Path) -> None:
    photo = tmp_path / "photo"
    exif = Image.Exif()
    exif[0x0112] = 6  # stored lying on its side
    Image.new("RGB", (200, 100)).save(photo, "JPEG", exif=exif)
    app = create_detector_app(
        lambda image: ([], []), "v7", lambda image: [float(image.width), float(image.height)]
    )

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://d") as client:
        upload = Upload(uuid4(), photo, "image/jpeg")
        embedding = await DetectorService(client).embed(upload)

    assert embedding == [100.0, 200.0]
