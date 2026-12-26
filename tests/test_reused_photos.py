"""The real reused-photo check, with a stand-in for DINOv2.

The photos are generated: blurred random blobs, which have plenty of keypoints.
"""

import io
from collections.abc import Callable
from typing import Any
from uuid import UUID

import numpy as np
import pytest
from PIL import Image
from temporalio.exceptions import ApplicationError

from claimlens.fakes import FakeLineChecker, fake_models
from claimlens.models import ClaudeCannotAnswer, LineCheck, Models, Upload
from claimlens.photos import MatchCutoffs, PhotoMatcher

from .conftest import System
from .test_refuse_and_fail import NoCarDetector


def blobs(seed: int, width: int, height: int) -> Image.Image:
    rng = np.random.default_rng(seed)
    small = rng.integers(0, 255, (height // 10, width // 10), dtype=np.uint8)
    return Image.fromarray(small).resize((width, height), Image.Resampling.BICUBIC).convert("RGB")


def encoded(image: Image.Image, format: str = "JPEG", quality: int = 90) -> bytes:
    stored = io.BytesIO()
    image.save(stored, format, quality=quality)
    return stored.getvalue()


def car(seed: int) -> Image.Image:
    """A photo of one car, taken in a yard with the same poster on its wall."""
    photo = blobs(seed, 800, 600)
    photo.paste(blobs(1000, 140, 100), (20, 20))
    return photo


PHOTO = encoded(car(1))


class SameLook:
    """Everything looks alike, so the shortlist holds every other photo."""

    async def embed(self, photo: Upload) -> list[float] | None:
        return [1.0, 0.0]


class NothingAlike:
    """No two photos look alike, so the shortlist is always empty."""

    def __init__(self) -> None:
        self.seen = 0

    async def embed(self, photo: Upload) -> list[float] | None:
        self.seen += 1
        return [float(n == self.seen) for n in range(1, 9)]


def matching(
    system: System,
    embedder: Any = None,
    cutoffs: MatchCutoffs | None = None,
    **fakes: Any,
) -> Models:
    matcher = PhotoMatcher(system.store, embedder or SameLook(), cutoffs or MatchCutoffs())
    return fake_models(photo_checker=matcher, **fakes)


async def submitted(system: System, *photos: bytes) -> str:
    claim_id: str = (await system.submit(photos=list(photos))).json()["id"]
    return claim_id


async def assessed(
    system: System, *photos: bytes, models: Models | None = None, state: str = "decided"
) -> Any:
    claim_id = await submitted(system, *photos)
    async with system.worker(models or matching(system)):
        return await system.wait_for(claim_id, state)


async def test_a_photo_from_another_claim_is_shown_beside_the_original(system: System) -> None:
    first = await assessed(system, PHOTO)

    second = await assessed(system, PHOTO, state="in_review")

    [original], [copy] = first["photos"], second["photos"]
    assert second["reused_photos"] == [
        {"photo_id": copy["id"], "original_photo_id": original["id"]}
    ]
    assert second["recommendation"]["reasons"] == [
        f"Photo {copy['id']} reuses photo {original['id']} from another claim."
    ]
    served = await system.api.get(f"/photos/{original['id']}")
    assert served.content == PHOTO
    assert served.headers["content-type"] == "image/jpeg"


async def test_there_is_no_photo_at_an_unknown_id(system: System) -> None:
    response = await system.api.get(f"/photos/{UUID(int=0)}")

    assert response.status_code == 404


@pytest.mark.parametrize(
    "edit",
    [
        lambda photo: encoded(photo.crop((200, 100, 700, 500))),
        lambda photo: encoded(photo.resize((320, 240))),
        lambda photo: encoded(photo, quality=25),
        lambda photo: encoded(photo.crop((100, 100, 660, 520)).resize((400, 300)), quality=50),
        lambda photo: encoded(photo, "PNG"),
    ],
    ids=["cropped", "resized", "recompressed", "all three", "saved as PNG"],
)
async def test_an_edited_copy_is_caught(
    system: System, edit: Callable[[Image.Image], bytes]
) -> None:
    first = await assessed(system, PHOTO)

    second = await assessed(system, edit(car(1)), state="in_review")

    [reused] = second["reused_photos"]
    assert reused["original_photo_id"] == first["photos"][0]["id"]


async def test_two_cars_photographed_in_the_same_yard_are_not_flagged(system: System) -> None:
    await assessed(system, PHOTO)

    second = await assessed(system, encoded(car(2)))

    assert second["reused_photos"] == []


async def test_the_same_photo_twice_in_one_claim_is_not_flagged(system: System) -> None:
    copy = encoded(car(1).resize((640, 480)))

    claim = await assessed(system, PHOTO, PHOTO, copy)

    assert claim["reused_photos"] == []


async def test_a_photo_repeated_within_a_claim_is_counted_once(system: System) -> None:
    await assessed(system, PHOTO)

    second = await assessed(
        system, PHOTO, PHOTO, encoded(car(1).resize((640, 480))), state="in_review"
    )

    assert len(second["reused_photos"]) == 1
    assert len(second["recommendation"]["reasons"]) == 1


async def test_photos_of_a_refused_claim_are_ignored(system: System) -> None:
    await assessed(
        system, PHOTO, models=matching(system, detector=NoCarDetector()), state="refused"
    )

    again = await assessed(system, PHOTO)

    assert again["reused_photos"] == []


@pytest.mark.parametrize("copy", [PHOTO, encoded(car(1), quality=60)], ids=["exact", "edited"])
async def test_a_claim_that_was_never_assessed_is_still_compared(
    system: System, copy: bytes
) -> None:
    waiting = await submitted(system, PHOTO)

    second = await submitted(system, copy)
    # Only the second claim's assessment runs.
    await system.temporal.get_workflow_handle(waiting).terminate()
    async with system.worker(matching(system)):
        claim = await system.wait_for(second, "in_review")

    assert len(claim["reused_photos"]) == 1


async def test_two_claims_checked_together_cannot_both_miss_a_copy(system: System) -> None:
    claims = [
        await submitted(system, PHOTO),
        await submitted(system, encoded(car(1), quality=60)),
    ]

    async with system.worker(matching(system)):
        for claim_id in claims:
            await system.temporal.get_workflow_handle(claim_id).result()

    assert any([(await system.claim(claim_id))["reused_photos"] for claim_id in claims])


async def test_retrying_a_failed_claim_does_not_match_its_own_photos(system: System) -> None:
    class Unanswerable(FakeLineChecker):
        async def check(self, *args: Any) -> list[LineCheck]:
            raise ApplicationError("no", type=ClaudeCannotAnswer.__name__)

    failed = await assessed(
        system,
        PHOTO,
        models=matching(system, line_checker=Unanswerable()),
        state="failed",
    )

    async with system.worker(matching(system)):
        await system.api.post(f"/claims/{failed['id']}/retry")
        claim = await system.wait_for(failed["id"], "decided")

    assert claim["reused_photos"] == []


async def test_only_shortlisted_photos_are_compared_but_an_exact_copy_needs_no_shortlist(
    system: System,
) -> None:
    embedder = NothingAlike()
    await assessed(system, PHOTO, models=matching(system, embedder))

    edited = await assessed(system, encoded(car(1), quality=60), models=matching(system, embedder))
    exact = await assessed(system, PHOTO, models=matching(system, embedder), state="in_review")

    assert edited["reused_photos"] == []
    assert len(exact["reused_photos"]) == 1


async def test_keypoint_matching_can_be_switched_off(system: System) -> None:
    models = matching(system, cutoffs=MatchCutoffs(keypoint_check=False))
    await assessed(system, PHOTO, models=models)

    second = await assessed(system, encoded(car(2)), models=models, state="in_review")

    assert len(second["reused_photos"]) == 1
