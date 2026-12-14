# Copyright 2026 TripPilot Contributors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""OpenTelemetry distributed tracing setup for TripPilot.

Links parent and child spans end-to-end across user requests, coordinator
delegation, sub-agent turns, tool executions, and asynchronous memory
consolidation. Exports to Google Cloud Trace in GCP mode and supports in-memory
or console span exporters for local development and automated testing.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.trace import Span, Status, StatusCode, Tracer

_TRACER_PROVIDER: TracerProvider | None = None


def configure_tracing(
    *,
    service_name: str = "trippilot-agent",
    enable_cloud_trace: bool = False,
    project_id: str | None = None,
    exporter: SpanExporter | None = None,
    enable_console_export: bool = False,
) -> TracerProvider:
    """Initialize OpenTelemetry TracerProvider with GCP Cloud Trace or local exporter."""
    global _TRACER_PROVIDER
    resource = Resource.create(
        {
            "service.name": service_name,
            "service.namespace": "trippilot",
            "telemetry.sdk.language": "python",
        }
    )
    provider = TracerProvider(resource=resource)

    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    elif enable_cloud_trace:
        try:
            from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

            gcp_exporter = (
                CloudTraceSpanExporter(project_id=project_id)
                if project_id
                else CloudTraceSpanExporter()
            )
            provider.add_span_processor(BatchSpanProcessor(gcp_exporter))
        except Exception:
            if enable_console_export:
                provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    elif enable_console_export:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    _TRACER_PROVIDER = provider
    # Set as global provider when not already locked by an external runner.
    if not isinstance(trace.get_tracer_provider(), TracerProvider):
        trace.set_tracer_provider(provider)
    return provider


def add_span_processor(processor: SpanProcessor) -> None:
    """Attach an additional SpanProcessor (e.g., for testing or custom sinks)."""
    provider = _TRACER_PROVIDER or trace.get_tracer_provider()
    if isinstance(provider, TracerProvider):
        provider.add_span_processor(processor)


def get_tracer(name: str = "trippilot") -> Tracer:
    """Return an OpenTelemetry Tracer bound to TripPilot's configured provider."""
    if _TRACER_PROVIDER is not None:
        return _TRACER_PROVIDER.get_tracer(name)
    return trace.get_tracer(name)


def current_trace_context() -> dict[str, str | None]:
    """Return active W3C trace_id and span_id hex strings, if any."""
    span = trace.get_current_span()
    ctx = span.get_span_context() if span is not None else None
    if ctx is None or not ctx.is_valid:
        return {"trace_id": None, "span_id": None}
    return {
        "trace_id": format(ctx.trace_id, "032x"),
        "span_id": format(ctx.span_id, "016x"),
    }


@contextmanager
def traced_span(
    name: str,
    *,
    attributes: dict[str, Any] | None = None,
    tracer_name: str = "trippilot",
) -> Iterator[Span]:
    """Context manager creating a linked OpenTelemetry child span."""
    tracer = get_tracer(tracer_name)
    with tracer.start_as_current_span(name) as span:
        if attributes:
            for key, value in attributes.items():
                if value is not None:
                    span.set_attribute(key, str(value) if not isinstance(value, (bool, int, float)) else value)
        try:
            yield span
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            raise
