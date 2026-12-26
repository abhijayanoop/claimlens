"""The Detector the worker uses: asks the detector service about each photo."""

import asyncio

import httpx

from claimlens.models import Box, Detections, PhotoArea, Upload


class DetectorService:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def detect(self, photos: list[Upload]) -> Detections:
        parts: list[Box] = []
        damage: list[Box] = []
        versions = set()
        for photo in photos:
            response = await self.client.post(
                "/detect",
                content=await asyncio.to_thread(photo.path.read_bytes),
                headers={"Content-Type": "application/octet-stream"},
            )
            response.raise_for_status()
            found = response.json()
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
