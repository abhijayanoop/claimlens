"""OpenTelemetry: one trace for each claim, from the API through the worker to the models.

Temporal's TracingInterceptor carries the context into each step, and each attempt is a span.
"""

import os
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from opentelemetry import propagate, trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import Status
from temporalio import activity
from temporalio.worker import ActivityInboundInterceptor, ExecuteActivityInput, Interceptor

tracer = trace.get_tracer("claimlens")


def _without_messages(span: ReadableSpan) -> ReadableSpan:
    """The span without error messages or stack traces, which can quote a bill."""
    events = [
        Event(
            event.name,
            {k: v for k, v in (event.attributes or {}).items() if k == "exception.type"},
            event.timestamp,
        )
        for event in span.events
    ]
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=span.attributes,
        events=events,
        links=span.links,
        kind=span.kind,
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class WithoutContent(SpanExporter):
    """Every span leaves through this, whichever library made it."""

    def __init__(self, exporter: SpanExporter) -> None:
        self.exporter = exporter

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self.exporter.export([_without_messages(span) for span in spans])

    def shutdown(self) -> None:
        self.exporter.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self.exporter.force_flush(timeout_millis)


def setup_tracing(service: str) -> None:
    """Send spans to the collector in OTEL_EXPORTER_OTLP_ENDPOINT, or nowhere without one."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return
    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    # shortcut: spans go out every few seconds, so a killed process loses its last ones.
    provider.add_span_processor(BatchSpanProcessor(WithoutContent(OTLPSpanExporter())))
    trace.set_tracer_provider(provider)


def current_trace_parent() -> str | None:
    """The current span as a W3C traceparent, to carry to another request or process."""
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    return carrier.get("traceparent")


def context_of(trace_parent: str | None) -> Context:
    """The context a traceparent names, or the current one if there is none."""
    return propagate.extract({"traceparent": trace_parent} if trace_parent else {})


def record_reviewer_wait(
    trace_parent: str | None, claim_id: UUID, began: datetime, ended: datetime
) -> None:
    """A span made after the fact, so reviewer time can be taken out of the claim's total."""
    start, end = (int(moment.timestamp() * 1_000_000) * 1000 for moment in (began, ended))
    tracer.start_span(
        "waiting for reviewer",
        context=context_of(trace_parent),
        start_time=start,
        attributes={"claim.id": str(claim_id)},
    ).end(end)


class _Attempt(ActivityInboundInterceptor):
    async def execute_activity(self, input: ExecuteActivityInput) -> Any:
        trace.get_current_span().set_attribute("attempt", activity.info().attempt)
        return await super().execute_activity(input)


class RecordAttempt(Interceptor):
    """Numbers each step's span, so that retries show as such."""

    def intercept_activity(self, next: ActivityInboundInterceptor) -> ActivityInboundInterceptor:
        return _Attempt(next)
