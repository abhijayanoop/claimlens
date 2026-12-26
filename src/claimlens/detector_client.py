"""The worker's client of the detector service: it detects and embeds, one photo at a time."""

import asyncio
from typing import Any

import httpx
from opentelemetry import propagate

from claimlens.models import Box, Detections, PhotoArea, Upload


class DetectorService:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def _post(self, path: str, photo: Upload) -> Any:
        headers = {"Content-Type": "application/octet-stream"}
        propagate.inject(headers)
        response = await self.client.post(
            path,
            content=await asyncio.to_thread(photo.path.read_bytes),
            headers=headers,
        )
        response.raise_for_status()
        return response.json()

    async def embed(self, photo: Upload) -> list[float] | None:
        embedding: list[float] | None = (await self._post("/embed", photo))["embedding"]
        return embedding

    async def detect(self, photos: list[Upload]) -> Detections:
        parts: list[Box] = []
        damage: list[Box] = []
        versions = set()
        for photo in photos:
            found = await self._post("/detect", photo)
            versions.add(found["model_version"])
            for boxes, received in ((parts, found["parts"]), (damage, found["damage"])):
                boxes += [
                    Box(
                        name=box["name"],
                        confidence=box["confidence"],
                        area=PhotoArea(
                            photo_id=photo.id,
                            x=box["x"],
                            y=box["y"],
                            width=box["width"],
                            height=box["height"],
                        ),
                    )
                    for box in received
                ]
        # Fails, and is retried, if the service changed models partway through the claim.
        [version] = versions
        return Detections(model_version=version, parts=parts, damage=damage)
