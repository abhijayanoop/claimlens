"""The reused-photo check: exact file hash, then a DINOv2 shortlist, then keypoint matching."""

import asyncio
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple, Protocol
from uuid import UUID

import cv2
import numpy as np

from claimlens.detector import open_upright
from claimlens.models import ReusedPhoto, Upload
from claimlens.store import Store

# Keypoints are found on photos no longer than this on either side.
MATCH_SIZE = 1024


@dataclass(frozen=True)
class MatchCutoffs:
    """Starting values, measured on edited copies of the dataset's photos; tuned later."""

    similarity: float = 0.4  # DINOv2 cosine similarity that puts a photo on the shortlist
    # To confirm a shortlisted photo, this many keypoints must line up, and this share of those of
    # whichever photo has fewer. The share tells a copy from two cars in front of one poster.
    keypoints: int = 15
    share: float = 0.1
    keypoint_check: bool = True  # off: the shortlist alone decides, for the evaluation


class Embedder(Protocol):
    async def embed(self, photo: Upload) -> list[float] | None:
        """A vector that is close for photos that look alike, or None if it can't be opened."""
        ...


class Keypoints(NamedTuple):
    """Where the keypoints of one photo are, and what each looks like."""

    points: Any
    descriptors: Any


def keypoints(path: Path) -> Keypoints | None:
    image = open_upright(path)
    if image is None:
        return None
    image.thumbnail((MATCH_SIZE, MATCH_SIZE))
    found, descriptors = cv2.SIFT.create(nfeatures=2000).detectAndCompute(
        np.array(image.convert("L")), None
    )
    if len(found) < 2:
        return None
    return Keypoints(np.array([point.pt for point in found], dtype=np.float32), descriptors)


def points_lining_up(one: Keypoints, other: Keypoints) -> int:
    """How many keypoints of one photo land on their look-alikes in the other under one warp."""
    pairs = cv2.BFMatcher().knnMatch(one.descriptors, other.descriptors, k=2)
    # Lowe's ratio test, and each point of the other photo used once.
    matches = {
        best.trainIdx: best.queryIdx
        for best, second in pairs
        if best.distance < 0.75 * second.distance
    }
    if len(matches) < 4:  # the fewest that define a warp
        return 0
    _, inliers = cv2.findHomography(
        one.points[list(matches.values())], other.points[list(matches)], cv2.RANSAC, 5.0
    )
    return 0 if inliers is None else int(inliers.sum())


class PhotoMatcher:
    def __init__(self, store: Store, embedder: Embedder, cutoffs: MatchCutoffs) -> None:
        self.store = store
        self.embedder = embedder
        self.cutoffs = cutoffs

    async def find_reused(self, claim_id: UUID, photos: list[Upload]) -> list[ReusedPhoto]:
        """The claim's photos that are in another claim, and keeps them for the reviewer."""
        hashes = {
            photo.id: hashlib.sha256(await asyncio.to_thread(photo.path.read_bytes)).hexdigest()
            for photo in photos
        }
        # A photo repeated within the claim is looked up once.
        distinct = {hashes[photo.id]: photo for photo in photos}
        embeddings = {sha: await self.embedder.embed(photo) for sha, photo in distinct.items()}
        # Saved before looking, so of two claims checked together at least one sees the other.
        # Exact hashes were saved with the claim.
        await self.store.save_embeddings(
            [(photo.id, embeddings[hashes[photo.id]]) for photo in photos]
        )

        # Claims still waiting, or failed, have no embeddings yet. They are compared all the same.
        # shortcut: a photo that can't be opened is tried again by every check.
        await self.store.save_embeddings(
            [
                (other.id, await self.embedder.embed(other))
                for other in await self.store.unembedded_photos(claim_id)
            ]
        )

        # By original, so that two versions of one photo within the claim count once too.
        reused: dict[UUID, ReusedPhoto] = {}
        for sha, photo in distinct.items():
            original = await self.store.photo_with_hash(claim_id, sha)
            embedding = embeddings[sha]
            if original is None and embedding is not None:
                original = await self._look_alike(claim_id, photo, embedding)
            if original is not None:
                reused.setdefault(
                    original.id, ReusedPhoto(photo_id=photo.id, original_photo_id=original.id)
                )
        found = list(reused.values())
        await self.store.save_reused_photos(claim_id, found)
        return found

    async def _look_alike(
        self, claim_id: UUID, photo: Upload, embedding: list[float]
    ) -> Upload | None:
        shortlist = await self.store.similar_photos(claim_id, embedding, self.cutoffs.similarity)
        if not self.cutoffs.keypoint_check:
            return shortlist[0] if shortlist else None
        if not shortlist or (mine := await asyncio.to_thread(keypoints, photo.path)) is None:
            return None
        for candidate in shortlist:
            theirs = await asyncio.to_thread(keypoints, candidate.path)
            if theirs is None:
                continue
            points = await asyncio.to_thread(points_lining_up, mine, theirs)
            fewer = min(len(mine.points), len(theirs.points))
            if points >= max(self.cutoffs.keypoints, self.cutoffs.share * fewer):
                return candidate
        return None
