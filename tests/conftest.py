"""The HTTP-level harness: real PostgreSQL, a Temporal test server and fake models.

Tests talk to `system.api` and choose when a worker runs and which models it uses.
"""

import asyncio
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Any

import httpx
import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from temporalio.client import Client
from temporalio.contrib.opentelemetry import TracingInterceptor
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from testcontainers.community.postgres import PostgresContainer

from claimlens.api import create_app
from claimlens.fakes import fake_models
from claimlens.models import Models
from claimlens.store import Store, open_store
from claimlens.tracing import WithoutContent
from claimlens.worker import create_worker

JPEG = b"\xff\xd8\xff\xe0" + b"photo"
PNG = b"\x89PNG\r\n\x1a\n" + b"photo"
PDF = b"%PDF-1.7\n" + b"bill"

# Spans as they would be exported. A process can set its tracer provider only once.
SPANS = InMemorySpanExporter()
_provider = TracerProvider()
_provider.add_span_processor(SimpleSpanProcessor(WithoutContent(SPANS)))
trace.set_tracer_provider(_provider)


def pytest_asyncio_loop_factories(
    config: pytest.Config, item: pytest.Item
) -> dict[str, Callable[[], asyncio.AbstractEventLoop]]:
    # psycopg's async mode does not support the default Windows event loop.
    return {"selector": asyncio.SelectorEventLoop}


class System:
    def __init__(self, store: Store, env: WorkflowEnvironment) -> None:
        self.store = store
        self.env = env
        temporal = self.temporal = env.client
        self.task_queue = f"test-{uuid.uuid4()}"
        self.api = self.api_with(temporal)

    def api_with(self, temporal: Client) -> httpx.AsyncClient:
        app = create_app(self.store, temporal, self.task_queue)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test")

    def worker(
        self, models: Models | None = None, opus_recheck: bool = True
    ) -> AbstractAsyncContextManager[Any]:
        return create_worker(
            self.temporal,
            self.store,
            models or fake_models(),
            self.task_queue,
            opus_recheck=opus_recheck,
        )

    async def submit(
        self,
        key: str | None = None,
        photos: list[bytes] | None = None,
        bills: list[bytes] | None = None,
        api: httpx.AsyncClient | None = None,
    ) -> httpx.Response:
        files = [("photos", ("photo.jpg", p)) for p in ([JPEG] if photos is None else photos)]
        files += [("bill", ("bill.pdf", b)) for b in ([PDF] if bills is None else bills)]
        return await (api or self.api).post(
            "/claims", files=files, headers={"Idempotency-Key": key or str(uuid.uuid4())}
        )

    async def claim(self, claim_id: str) -> Any:
        response = await self.api.get(f"/claims/{claim_id}")
        assert response.status_code == 200, response.text
        return response.json()

    async def wait_for(self, claim_id: str, state: str, seconds: float = 20) -> Any:
        deadline = time.monotonic() + seconds
        while (claim := await self.claim(claim_id))["state"] != state:
            assert time.monotonic() < deadline, f"still {claim['state']}, expected {state}"
            await asyncio.sleep(0.05)
        return claim


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    with PostgresContainer("pgvector/pgvector:pg17", driver=None) as postgres:
        yield postgres.get_connection_url()


@pytest.fixture(scope="session")
async def env() -> AsyncIterator[WorkflowEnvironment]:
    async with await WorkflowEnvironment.start_time_skipping(
        data_converter=pydantic_data_converter, interceptors=[TracingInterceptor()]
    ) as env:
        yield env


@pytest.fixture
async def system(
    database_url: str, env: WorkflowEnvironment, tmp_path: Path
) -> AsyncIterator[System]:
    async with open_store(database_url, tmp_path) as store:
        await store.create_schema()
        async with store.pool.connection() as conn:
            await conn.execute("TRUNCATE claims CASCADE")
        system = System(store, env)
        async with system.api:
            yield system
