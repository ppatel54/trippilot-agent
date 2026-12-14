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

"""Active PII redaction pipeline for logs, traces, and persistent memory.

Supports Google Cloud Sensitive Data Protection (Cloud DLP ``dlp_v2``) when
``ENABLE_GCP_DLP=true`` and a GCP project is configured, with a deterministic
local scrubber fallback covering synthetic emails, phone numbers, passports,
payment cards, SSNs, and loyalty/frequent-flyer account IDs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Ordered rules so specific IDs (cards, passports, loyalty IDs) match before generic numbers.
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "EMAIL_ADDRESS",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "CREDIT_CARD_NUMBER",
        re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
        "[REDACTED_CARD]",
    ),
    (
        "SSN",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
        "[REDACTED_SSN]",
    ),
    (
        "PASSPORT_NUMBER",
        re.compile(
            r"(?i)\b(?:passport(?:\s*(?:number|no\.?|#|id))?[\s:=#-]*[A-Z0-9]{6,10}|P[0-9]{7,9})\b"
        ),
        "[REDACTED_PASSPORT]",
    ),
    (
        "LOYALTY_ID",
        re.compile(r"(?i)\b(?:FF|SKY|CL|LOY)-[0-9]{5,10}\b"),
        "[REDACTED_LOYALTY_ID]",
    ),
    (
        "PHONE_NUMBER",
        re.compile(
            r"(?<!\w)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}(?!\w)"
        ),
        "[REDACTED_PHONE]",
    ),
)

_SENSITIVE_KEY_SUBSTRINGS: tuple[str, ...] = (
    "passport",
    "email",
    "phone",
    "card",
    "cvv",
    "ssn",
    "secret",
    "password",
    "api_key",
    "token",
    "loyalty_id",
)


@dataclass
class RedactionReport:
    """Summary of PII redactions applied to a text string."""

    redacted_text: str
    findings: list[str] = field(default_factory=list)
    used_cloud_dlp: bool = False

    @property
    def had_pii(self) -> bool:
        return bool(self.findings)


class PIIRedactor:
    """Scrubs PII from strings and nested JSON-like payloads prior to storage."""

    def __init__(
        self,
        *,
        project_id: str | None = None,
        enable_gcp_dlp: bool = False,
        dlp_location: str = "global",
        inspect_template_name: str | None = None,
        deidentify_template_name: str | None = None,
        dlp_client: Any = None,
    ) -> None:
        self._project_id = project_id
        self._enable_gcp_dlp = enable_gcp_dlp
        self._dlp_location = dlp_location
        self._inspect_template_name = inspect_template_name
        self._deidentify_template_name = deidentify_template_name
        self._dlp_client = dlp_client

    def _get_dlp_client(self):
        if self._dlp_client is None and self._enable_gcp_dlp and self._project_id:
            from google.cloud import dlp_v2

            self._dlp_client = dlp_v2.DlpServiceClient()
        return self._dlp_client

    def _resolve_dlp_parent(self) -> str:
        """Align the DLP parent location with any configured regional SDP template."""
        for tmpl in (self._deidentify_template_name, self._inspect_template_name):
            if tmpl and "/locations/" in tmpl:
                parts = tmpl.split("/")
                loc_idx = parts.index("locations")
                if loc_idx + 1 < len(parts):
                    return f"projects/{self._project_id}/locations/{parts[loc_idx + 1]}"
        return f"projects/{self._project_id}/locations/{self._dlp_location}"

    def _deidentify_with_cloud_dlp(self, text: str) -> str | None:
        client = self._get_dlp_client()
        if client is None or not self._project_id:
            return None
        request: dict[str, Any] = {
            "parent": self._resolve_dlp_parent(),
            "item": {"value": text},
        }
        if self._inspect_template_name:
            request["inspect_template_name"] = self._inspect_template_name
        else:
            request["inspect_config"] = {
                "info_types": [
                    {"name": "EMAIL_ADDRESS"},
                    {"name": "PHONE_NUMBER"},
                    {"name": "CREDIT_CARD_NUMBER"},
                    {"name": "PASSPORT"},
                    {"name": "US_SOCIAL_SECURITY_NUMBER"},
                ]
            }

        if self._deidentify_template_name:
            request["deidentify_template_name"] = self._deidentify_template_name
        else:
            request["deidentify_config"] = {
                "info_type_transformations": {
                    "transformations": [
                        {
                            "primitive_transformation": {
                                "replace_with_info_type_config": {}
                            }
                        }
                    ]
                }
            }

        response = client.deidentify_content(request=request)
        return response.item.value

    def redact_text_with_report(self, text: str) -> RedactionReport:
        """Redact PII from text and return both scrubbed text and finding types."""
        if not text:
            return RedactionReport(redacted_text=text)

        working = text
        findings: list[str] = []
        used_dlp = False

        if self._enable_gcp_dlp and self._project_id:
            try:
                dlp_out = self._deidentify_with_cloud_dlp(working)
                if dlp_out is not None and dlp_out != working:
                    findings.append("GCP_CLOUD_DLP")
                    working = dlp_out
                    used_dlp = True
            except Exception:
                # Fall through cleanly to deterministic local scrubbing so PII
                # is never persisted unredacted even if Cloud DLP is unreachable.
                pass

        for label, pattern, replacement in _PII_PATTERNS:
            if pattern.search(working):
                findings.append(label)
                working = pattern.sub(replacement, working)

        return RedactionReport(
            redacted_text=working, findings=findings, used_cloud_dlp=used_dlp
        )

    def redact_text(self, text: str) -> str:
        """Return text with all detected PII replaced by redaction markers."""
        return self.redact_text_with_report(text).redacted_text

    def redact_payload(self, data: Any) -> Any:
        """Recursively scrub PII from dicts, lists, tuples, and strings."""
        if isinstance(data, str):
            return self.redact_text(data)
        if isinstance(data, dict):
            scrubbed: dict[Any, Any] = {}
            for key, value in data.items():
                key_lower = str(key).lower()
                if any(tok in key_lower for tok in _SENSITIVE_KEY_SUBSTRINGS) and isinstance(
                    value, str
                ):
                    scrubbed[key] = f"[REDACTED_{key_lower.upper()}]"
                else:
                    scrubbed[key] = self.redact_payload(value)
            return scrubbed
        if isinstance(data, list):
            return [self.redact_payload(item) for item in data]
        if isinstance(data, tuple):
            return tuple(self.redact_payload(item) for item in data)
        return data
