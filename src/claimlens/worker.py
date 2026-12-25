"""Runs assessments."""

import asyncio

from temporalio.client import Client
from temporalio.worker import Worker

from claimlens.approval import DEFAULT_APPROVAL_LIMIT_PAISE
from claimlens.config import TASK_QUEUE, Settings, connect_temporal
from claimlens.fakes import fake_models
from claimlens.models import Models
from claimlens.store import Store, open_store
from claimlens.workflow import AssessClaim, Steps


def create_worker(
    temporal: Client,
    store: Store,
    models: Models,
    task_queue: str = TASK_QUEUE,
    approval_limit_paise: int = DEFAULT_APPROVAL_LIMIT_PAISE,
) -> Worker:
    steps = Steps(store, models, approval_limit_paise)
    return Worker(
        temporal,
        task_queue=task_queue,
        workflows=[AssessClaim],
        activities=[
            steps.start_assessing,
            steps.read_bill,
            steps.detect_damage,
            steps.find_reused_photos,
            steps.refuse,
            steps.mark_failed,
            steps.check_lines,
            steps.finish_assessment,
        ],
    )


async def main() -> None:
    settings = Settings.from_env()
    temporal = await connect_temporal(settings)
    async with open_store(settings.database_url, settings.upload_dir) as store:
        worker = create_worker(
            temporal, store, fake_models(), approval_limit_paise=settings.approval_limit_paise
        )
        await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
