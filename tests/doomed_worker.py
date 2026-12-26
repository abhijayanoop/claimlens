"""A worker for the crash test to kill. It stops dead at the line check and marks that it did.

Arguments: database URL, Temporal address, upload directory, task queue, marker file.
"""

import asyncio
import sys
from datetime import date
from pathlib import Path
from uuid import UUID

from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter

from claimlens.fakes import FakeLineChecker, fake_models
from claimlens.models import Bill, Detections, LineCheck, Upload
from claimlens.store import open_store
from claimlens.worker import create_worker


class NeverEndingLineChecker(FakeLineChecker):
    def __init__(self, marker: Path) -> None:
        self.marker = marker

    async def check(
        self,
        claim_id: UUID,
        today: date,
        bill: Bill,
        detections: Detections,
        photos: list[Upload],
    ) -> list[LineCheck]:
        self.marker.touch()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


async def main(database_url: str, address: str, upload_dir: str, queue: str, marker: str) -> None:
    temporal = await Client.connect(address, data_converter=pydantic_data_converter)
    async with open_store(database_url, Path(upload_dir)) as store:
        models = fake_models(line_checker=NeverEndingLineChecker(Path(marker)))
        await create_worker(temporal, store, models, queue).run()


if __name__ == "__main__":
    # The same event loop as in conftest.py, for the same reason.
    asyncio.run(main(*sys.argv[1:]), loop_factory=asyncio.SelectorEventLoop)
