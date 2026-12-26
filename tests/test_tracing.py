"""One trace for each claim, read from the spans as they would be exported."""

import uuid
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import StatusCode
from PIL import Image

from claimlens.detector import Found, create_detector_app
from claimlens.detector_client import DetectorService
from claimlens.fakes import FakeBillReader, fake_models
from claimlens.models import Bill, Upload

from .conftest import SPANS, System
from .test_detection import ScriptedDetector
from .test_read_bill import FakeAnthropic, assess, real_reader, submit

SECRET = "Front bumper replacement for MH12AB1234"


@pytest.fixture(autouse=True)
def clear_spans() -> None:
    SPANS.clear()


def named(name: str) -> list[ReadableSpan]:
    return [span for span in SPANS.get_finished_spans() if span.name == name]


def traces() -> set[int]:
    return {span.context.trace_id for span in SPANS.get_finished_spans() if span.context}


def exported() -> str:
    return "".join(span.to_json() for span in SPANS.get_finished_spans())


async def test_one_trace_follows_a_claim_to_its_decision(system: System) -> None:
    claim_id = await submit(system)
    # No damage found, so the claim goes to review.
    models = fake_models(detector=ScriptedDetector([("Hood", 0.9, 0.0, 0.4)], []))
    async with system.worker(models):
        await system.wait_for(claim_id, "in_review")
    response = await system.api.post(
        f"/claims/{claim_id}/decision", json={"value": "rejected", "reason": SECRET}
    )
    assert response.status_code == 200

    assert len(traces()) == 1
    assert not [s for s in SPANS.get_finished_spans() if s.name.startswith("GET")]
    for name in ("submit claim", "RunActivity:read_bill", "RunActivity:finish_assessment"):
        assert named(name), name
    assert named("decide claim")
    [waited] = named("waiting for reviewer")
    assert waited.start_time and waited.end_time and waited.end_time > waited.start_time
    assert SECRET not in exported()


class FailsOnce(FakeBillReader):
    failed = False

    async def read(self, claim_id: UUID, today: date, bill: Upload) -> Bill:
        if not self.failed:
            self.failed = True
            raise RuntimeError(SECRET)
        return await super().read(claim_id, today, bill)


async def test_each_attempt_is_a_span_and_no_error_message_is_kept(system: System) -> None:
    claim_id = await submit(system)
    async with system.worker(fake_models(bill_reader=FailsOnce())):
        await system.wait_for(claim_id, "decided")

    first, second = named("RunActivity:read_bill")
    assert [span.attributes and span.attributes["attempt"] for span in (first, second)] == [1, 2]
    assert first.status.status_code == StatusCode.ERROR
    assert [event.attributes for event in first.events] == [{"exception.type": "RuntimeError"}]
    assert SECRET not in exported()


async def test_a_claude_step_records_model_tokens_and_cost_but_no_content(
    system: System, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_OPEN_TELEMETRY_TRACES_CONTENT_MODE", "content")

    await assess(system, FakeAnthropic(), "decided")

    [step] = named("RunActivity:read_bill")
    assert step.attributes
    assert step.attributes["gen_ai.response.model"] == "claude-sonnet-5-6"
    assert step.attributes["gen_ai.usage.input_tokens"] == 3000
    assert step.attributes["gen_ai.usage.output_tokens"] == 1000
    assert step.attributes["claimlens.cost_usd"] == 0.016
    sdk = [s for s in SPANS.get_finished_spans() if s.name.startswith("anthropic.")]
    assert sdk or any(
        s.instrumentation_scope and s.instrumentation_scope.name.startswith("anthropic")
        for s in SPANS.get_finished_spans()
    )
    assert len(traces()) == 1
    assert "Front bumper" not in exported()


async def test_a_retried_claim_stays_in_its_trace(system: System) -> None:
    broken = real_reader(system, FakeAnthropic(stop_reason="refusal"))
    claim_id = await submit(system)
    async with system.worker(broken):
        await system.wait_for(claim_id, "failed")
    async with system.worker():
        assert (await system.api.post(f"/claims/{claim_id}/retry")).status_code == 202
        await system.wait_for(claim_id, "decided")

    assert named("retry claim")
    assert len(named("RunActivity:read_bill")) == 2
    assert len(traces()) == 1


async def test_a_repeated_submission_stays_in_the_first_trace_without_an_error(
    system: System,
) -> None:
    key = str(uuid.uuid4())
    await system.submit(key)
    await system.submit(key)

    assert len(named("submit claim")) == 2
    assert len(traces()) == 1
    assert all(s.status.status_code != StatusCode.ERROR for s in SPANS.get_finished_spans())


async def test_the_detector_service_joins_the_trace(tmp_path: Path) -> None:
    def find(image: Image.Image) -> tuple[list[Found], list[Found]]:
        return [], []

    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (10, 10)).save(photo)
    app = create_detector_app(find, "v1", lambda image: [1.0])
    upload = Upload(uuid.uuid4(), photo, "image/jpeg")
    tracer = trace.get_tracer(__name__)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://d") as client:
        with tracer.start_as_current_span("step"):
            await DetectorService(client).detect([upload])
            await DetectorService(client).embed(upload)

    served: list[Any] = named("POST /detect") + named("POST /embed")
    assert len(served) == 2
    # Remote: the context came in the request's headers, not from sharing a process.
    assert all(span.parent.is_remote for span in served)
    assert len(traces()) == 1
