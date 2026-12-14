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

"""Guided error helpers returning structured recovery instructions to the LLM."""

from __future__ import annotations

from pydantic import ValidationError

from app.schemas import ToolErrorResponse


def make_guided_error(
    *,
    error_code: str,
    reason: str,
    suggested_next_action: str,
    valid_alternatives: list[str] | None = None,
    recoverable: bool = True,
) -> dict:
    """Build a JSON-serializable ``ToolErrorResponse`` dictionary."""
    return ToolErrorResponse(
        error_code=error_code,
        recoverable=recoverable,
        reason=reason,
        suggested_next_action=suggested_next_action,
        valid_alternatives=valid_alternatives or [],
    ).model_dump()


def validation_error_to_guided_response(
    exc: ValidationError,
    *,
    tool_name: str,
    valid_alternatives: list[str] | None = None,
) -> dict:
    """Convert a Pydantic ``ValidationError`` into actionable LLM recovery guidance."""
    issues = "; ".join(
        f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}"
        for err in exc.errors()
    )
    return make_guided_error(
        error_code="INVALID_TOOL_ARGUMENTS",
        reason=f"Input validation failed for '{tool_name}': {issues}",
        suggested_next_action=(
            f"Correct the invalid parameter(s) and retry '{tool_name}' using "
            "the exact expected types and formats (e.g., 3-letter IATA codes, "
            "YYYY-MM-DD dates, positive USD budgets)."
        ),
        valid_alternatives=valid_alternatives,
        recoverable=True,
    )
