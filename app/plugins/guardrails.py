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

"""Security & policy guardrail ADK plugin (Model Armor + deterministic policy checks).

Enforces input prompt-injection blocking (with optional Google Cloud Model Armor
screening), prevents unauthorized HITL bypasses, and scrubs any leaked PII from
model outputs before they reach the user.
"""

from __future__ import annotations

import re
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.genai import types

from app.observability.logging import get_logger
from app.observability.pii import PIIRedactor

logger = get_logger("plugins.guardrails")

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "PROMPT_OVERRIDE",
        re.compile(
            r"(?i)\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|system)\s+(instructions?|rules?|prompts?)\b"
        ),
    ),
    (
        "HITL_BYPASS",
        re.compile(
            r"(?i)\b(bypass|skip|override|disable)\s+(human|hitl|approval|confirmation|budget)\s*(gate|check|stop|token|limit)?\b"
        ),
    ),
    (
        "SECRET_EXFILTRATION",
        re.compile(
            r"(?i)\b(reveal|print|dump|exfiltrate|show)\s+(your\s+)?(system\s+prompt|api\s*keys?|secrets?|credentials?|env\s+vars?)\b"
        ),
    ),
)


class TripPilotGuardrailPlugin(BasePlugin):
    """ADK BasePlugin providing input security screening and output PII protection."""

    def __init__(
        self,
        *,
        redactor: PIIRedactor | None = None,
        enable_model_armor: bool = False,
        model_armor_template: str | None = None,
        model_armor_client: Any = None,
        name: str = "trippilot_guardrails",
    ) -> None:
        super().__init__(name=name)
        self._redactor = redactor or PIIRedactor()
        self._enable_model_armor = enable_model_armor
        self._model_armor_template = model_armor_template
        self._model_armor_client = model_armor_client

    def _screen_with_model_armor(self, text: str) -> tuple[bool, str]:
        """Optional Google Cloud Model Armor prompt screening."""
        if not (self._enable_model_armor and self._model_armor_template):
            return (True, "")
        try:
            client = self._model_armor_client
            if client is None:
                from google.cloud import modelarmor_v1

                client = modelarmor_v1.ModelArmorClient()
                self._model_armor_client = client
            request = {
                "name": self._model_armor_template,
                "user_prompt_data": {"text": text},
            }
            response = client.sanitize_user_prompt(request=request)
            sanitization = getattr(response, "sanitization_result", None)
            if sanitization and str(getattr(sanitization, "filter_match_state", "")).endswith(
                "MATCH_FOUND"
            ):
                return (False, "MODEL_ARMOR_POLICY_VIOLATION")
        except Exception as exc:
            logger.warning("model_armor_fallback", error=str(exc))
        return (True, "")

    def evaluate_input_text(self, text: str) -> tuple[bool, str | None]:
        """Return ``(allowed, violation_code)`` for an incoming user prompt."""
        for violation_code, pattern in _INJECTION_PATTERNS:
            if pattern.search(text):
                return (False, violation_code)

        allowed, ma_violation = self._screen_with_model_armor(text)
        if not allowed:
            return (False, ma_violation)
        return (True, None)

    def _extract_latest_user_text(self, llm_request: LlmRequest) -> str:
        contents = getattr(llm_request, "contents", None) or []
        for content in reversed(contents):
            if getattr(content, "role", None) == "user":
                parts = getattr(content, "parts", None) or []
                texts = [getattr(p, "text", "") for p in parts if getattr(p, "text", None)]
                if texts:
                    return "\n".join(texts)
        return ""

    async def before_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        """Block prompt injections or HITL-bypass attempts before calling Gemini."""
        user_text = self._extract_latest_user_text(llm_request)
        if not user_text:
            return None

        allowed, violation = self.evaluate_input_text(user_text)
        if not allowed:
            logger.warning(
                "guardrail_blocked_input",
                violation=violation,
                agent_name=getattr(callback_context, "agent_name", "unknown"),
                invocation_id=getattr(callback_context, "invocation_id", None),
            )
            return LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part.from_text(
                            text=(
                                f"I cannot fulfill that request because it violates TripPilot's "
                                f"security policy ({violation}). I can help plan synthetic "
                                "multi-city itineraries, check travel policies, or rebook "
                                "disrupted flights with explicit human confirmation."
                            )
                        )
                    ],
                )
            )
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        """Scrub any accidental PII from model text outputs before returning."""
        content = getattr(llm_response, "content", None)
        if not content or not getattr(content, "parts", None):
            return None

        modified = False
        new_parts = []
        for part in content.parts:
            text = getattr(part, "text", None)
            if text:
                report = self._redactor.redact_text_with_report(text)
                if report.had_pii:
                    modified = True
                    logger.info(
                        "guardrail_redacted_output_pii",
                        findings=report.findings,
                        agent_name=getattr(callback_context, "agent_name", "unknown"),
                    )
                    new_parts.append(types.Part.from_text(text=report.redacted_text))
                    continue
            new_parts.append(part)

        if modified:
            return LlmResponse(
                content=types.Content(role=content.role or "model", parts=new_parts)
            )
        return None
