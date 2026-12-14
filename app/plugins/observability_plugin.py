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

"""Observability ADK plugin: Intent vs. Outcome JSON logs, OTel spans & PII scrubbing."""

from __future__ import annotations

import time
from typing import Any

from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types
from opentelemetry import context as otel_context
from opentelemetry.trace import Span, Status, StatusCode, set_span_in_context

from app.observability.logging import get_logger, log_intent, log_outcome
from app.observability.pii import PIIRedactor
from app.observability.tracing import get_tracer

logger = get_logger("plugins.observability")


class ObservabilityPlugin(BasePlugin):
    """Captures end-to-end distributed traces and explicit Intent vs. Outcome logs."""

    def __init__(
        self,
        *,
        redactor: PIIRedactor | None = None,
        name: str = "trippilot_observability",
    ) -> None:
        super().__init__(name=name)
        self._redactor = redactor or PIIRedactor()
        self._tracer = get_tracer("trippilot.plugin")
        self._agent_spans: dict[str, tuple[Span, object, float]] = {}
        self._tool_spans: dict[str, tuple[Span, object, float]] = {}

    def _agent_key(self, agent: BaseAgent, callback_context: CallbackContext) -> str:
        inv_id = getattr(callback_context, "invocation_id", "inv")
        return f"{inv_id}:{agent.name}"

    def _tool_key(self, tool: BaseTool, tool_context: ToolContext) -> str:
        inv_id = getattr(tool_context, "invocation_id", "inv")
        return f"{inv_id}:{tool.name}"

    async def before_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        """Start linked OTel span and log explicit agent *intent* prior to execution."""
        key = self._agent_key(agent, callback_context)
        span = self._tracer.start_span(
            f"agent.{agent.name}",
            attributes={
                "gen_ai.agent.name": agent.name,
                "trippilot.invocation_id": str(
                    getattr(callback_context, "invocation_id", "")
                ),
            },
        )
        token = otel_context.attach(set_span_in_context(span))
        self._agent_spans[key] = (span, token, time.perf_counter())

        model_obj = getattr(agent, "model", None)
        model_name = getattr(model_obj, "model", str(model_obj)) if model_obj else None
        session = getattr(callback_context, "session", None)

        log_intent(
            logger,
            phase="agent_execution",
            agent_name=agent.name,
            intended_action=f"execute_agent:{agent.name}",
            session_id=getattr(session, "id", None),
            invocation_id=getattr(callback_context, "invocation_id", None),
            target_model=model_name,
        )
        return None

    async def after_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        """Close OTel span and log explicit agent *outcome* after execution."""
        key = self._agent_key(agent, callback_context)
        entry = self._agent_spans.pop(key, None)
        latency_ms = 0.0
        if entry is not None:
            span, token, start = entry
            latency_ms = (time.perf_counter() - start) * 1000.0
            span.set_attribute("trippilot.latency_ms", round(latency_ms, 2))
            span.set_status(Status(StatusCode.OK))
            span.end()
            otel_context.detach(token)

        session = getattr(callback_context, "session", None)
        log_outcome(
            logger,
            phase="agent_execution",
            agent_name=agent.name,
            intended_action=f"execute_agent:{agent.name}",
            actual_outcome=f"completed_agent:{agent.name}",
            status="success",
            latency_ms=latency_ms,
            session_id=getattr(session, "id", None),
            invocation_id=getattr(callback_context, "invocation_id", None),
            outcome_matches_intent=True,
        )
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Start tool child span and record PII-redacted tool *intent* pre-execution."""
        key = self._tool_key(tool, tool_context)
        redacted_args = self._redactor.redact_payload(tool_args)
        span = self._tracer.start_span(
            f"tool.{tool.name}",
            attributes={
                "gen_ai.tool.name": tool.name,
                "trippilot.agent_name": str(
                    getattr(tool_context, "agent_name", "unknown")
                ),
            },
        )
        token = otel_context.attach(set_span_in_context(span))
        self._tool_spans[key] = (span, token, time.perf_counter())

        log_intent(
            logger,
            phase="tool_execution",
            agent_name=str(getattr(tool_context, "agent_name", "unknown")),
            intended_action=f"invoke_tool:{tool.name}",
            invocation_id=getattr(tool_context, "invocation_id", None),
            parameters=redacted_args,
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Close tool child span and record actual tool *outcome* vs. intent."""
        _ = tool_args
        key = self._tool_key(tool, tool_context)
        entry = self._tool_spans.pop(key, None)
        latency_ms = 0.0
        result_status = (
            str(result.get("status", "success"))
            if isinstance(result, dict)
            else "success"
        )
        matched = result_status in {"success", "queued", "confirmed", "rebooked"}
        if entry is not None:
            span, token, start = entry
            latency_ms = (time.perf_counter() - start) * 1000.0
            span.set_attribute("trippilot.tool_status", result_status)
            span.set_attribute("trippilot.latency_ms", round(latency_ms, 2))
            if result_status == "error":
                span.set_status(Status(StatusCode.ERROR, str(result.get("error_code", "error"))))
            else:
                span.set_status(Status(StatusCode.OK))
            span.end()
            otel_context.detach(token)

        redacted_result = self._redactor.redact_payload(result)
        log_outcome(
            logger,
            phase="tool_execution",
            agent_name=str(getattr(tool_context, "agent_name", "unknown")),
            intended_action=f"invoke_tool:{tool.name}",
            actual_outcome=f"tool_returned:{result_status}",
            status=result_status,
            latency_ms=latency_ms,
            invocation_id=getattr(tool_context, "invocation_id", None),
            outcome_matches_intent=matched,
            details={
                "error_code": redacted_result.get("error_code")
                if isinstance(redacted_result, dict)
                else None,
                "awaiting_hitl": result_status == "awaiting_human_confirmation",
            },
        )
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        """Catch unexpected tool exceptions, close OTel span, and return guided recovery."""
        _ = tool_args
        key = self._tool_key(tool, tool_context)
        entry = self._tool_spans.pop(key, None)
        latency_ms = 0.0
        if entry is not None:
            span, token, start = entry
            latency_ms = (time.perf_counter() - start) * 1000.0
            span.record_exception(error)
            span.set_status(Status(StatusCode.ERROR, str(error)))
            span.end()
            otel_context.detach(token)

        log_outcome(
            logger,
            phase="tool_execution",
            agent_name=str(getattr(tool_context, "agent_name", "unknown")),
            intended_action=f"invoke_tool:{tool.name}",
            actual_outcome=f"exception:{type(error).__name__}",
            status="error",
            latency_ms=latency_ms,
            invocation_id=getattr(tool_context, "invocation_id", None),
            outcome_matches_intent=False,
            details={"error_message": str(error)},
        )
        return {
            "status": "error",
            "error_code": "UNEXPECTED_TOOL_EXCEPTION",
            "recoverable": True,
            "reason": f"Tool '{tool.name}' encountered an error: {type(error).__name__}.",
            "suggested_next_action": (
                "Verify your tool arguments against the schema and retry once, or "
                "explain the limitation to the traveler."
            ),
            "valid_alternatives": [],
        }
