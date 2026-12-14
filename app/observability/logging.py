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

"""Structured JSON logging with Cloud Logging severity & automatic PII redaction.

All application logs are emitted as machine-parseable JSON records via
``structlog`` (never bare ``print()`` statements), enriched with OpenTelemetry
trace/span IDs and scrubbed through ``PIIRedactor`` before emission.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

import structlog

from app.observability.pii import PIIRedactor
from app.observability.tracing import current_trace_context

_CONFIGURED = False
_DEFAULT_REDACTOR = PIIRedactor()


def _cloud_logging_severity(
    _logger: Any, method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Attach Google Cloud Logging ``severity`` and ISO-8601 UTC ``timestamp``."""
    event_dict["severity"] = method_name.upper()
    event_dict["timestamp"] = datetime.now(UTC).isoformat()
    event_dict.setdefault("service", "trippilot-agent")
    return event_dict


def _inject_trace_context(
    _logger: Any, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Correlate structured logs with active OpenTelemetry trace & span IDs."""
    trace_ctx = current_trace_context()
    if trace_ctx["trace_id"]:
        event_dict.setdefault("trace_id", trace_ctx["trace_id"])
    if trace_ctx["span_id"]:
        event_dict.setdefault("span_id", trace_ctx["span_id"])
    return event_dict


def _redact_pii_processor(
    _logger: Any, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Scrub PII from every field before serializing JSON logs."""
    return _DEFAULT_REDACTOR.redact_payload(event_dict)


def configure_structured_logging(
    *,
    level: int = logging.INFO,
    redactor: PIIRedactor | None = None,
    stream: Any = None,
) -> None:
    """Configure process-wide structured JSON logging."""
    global _CONFIGURED, _DEFAULT_REDACTOR
    if redactor is not None:
        _DEFAULT_REDACTOR = redactor

    target_stream = stream or sys.stdout
    handler = logging.StreamHandler(target_stream)
    handler.setFormatter(logging.Formatter("%(message)s"))

    root_logger = logging.getLogger("trippilot")
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(level)
    root_logger.propagate = False

    structlog.configure(
        processors=[
            _cloud_logging_severity,
            _inject_trace_context,
            _redact_pii_processor,
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(serializer=json.dumps, sort_keys=True),
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=False,
    )
    _CONFIGURED = True


def get_logger(name: str = "trippilot") -> structlog.stdlib.BoundLogger:
    """Return a structured JSON logger under the ``trippilot`` hierarchy."""
    if not _CONFIGURED:
        configure_structured_logging()
    full_name = name if name.startswith("trippilot") else f"trippilot.{name}"
    return structlog.get_logger(full_name)


def log_intent(
    logger: structlog.stdlib.BoundLogger,
    *,
    phase: str,
    agent_name: str,
    intended_action: str,
    session_id: str | None = None,
    invocation_id: str | None = None,
    target_model: str | None = None,
    parameters: dict[str, Any] | None = None,
) -> None:
    """Explicitly record an agent or tool's *intended* action prior to execution."""
    logger.info(
        "agent_intent",
        event_type="intent",
        phase=phase,
        agent_name=agent_name,
        intended_action=intended_action,
        session_id=session_id,
        invocation_id=invocation_id,
        target_model=target_model,
        parameters=parameters or {},
    )


def log_outcome(
    logger: structlog.stdlib.BoundLogger,
    *,
    phase: str,
    agent_name: str,
    intended_action: str,
    actual_outcome: str,
    status: str,
    latency_ms: float,
    session_id: str | None = None,
    invocation_id: str | None = None,
    outcome_matches_intent: bool = True,
    details: dict[str, Any] | None = None,
) -> None:
    """Explicitly record the *actual outcome* observed after execution."""
    logger.info(
        "agent_outcome",
        event_type="outcome",
        phase=phase,
        agent_name=agent_name,
        intended_action=intended_action,
        actual_outcome=actual_outcome,
        status=status,
        latency_ms=round(latency_ms, 2),
        session_id=session_id,
        invocation_id=invocation_id,
        outcome_matches_intent=outcome_matches_intent,
        details=details or {},
    )
