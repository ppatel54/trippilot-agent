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

"""Human-in-the-Loop (HITL) approval gate for high-stakes travel actions.

High-stakes actions (committing reservations, rebooking disrupted flights, or
exceeding budget thresholds) MUST stop for explicit human confirmation before
execution. Supports both ADK's ``FunctionTool(require_confirmation=...)`` hook
and stateful approval-token verification.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PendingApproval:
    """Represents a high-stakes action awaiting explicit human approval."""

    approval_token: str
    action_type: str
    traveler_id: str
    total_cost_usd: float
    summary: str


class ApprovalGate:
    """Issues and verifies explicit single-use HITL confirmation tokens."""

    def __init__(self) -> None:
        self._pending: dict[str, PendingApproval] = {}

    def create_challenge(
        self,
        *,
        action_type: str,
        traveler_id: str,
        total_cost_usd: float,
        summary: str,
    ) -> PendingApproval:
        """Create a human confirmation challenge token bound to the action details."""
        digest = hashlib.sha256(
            f"{action_type}:{traveler_id}:{total_cost_usd:.2f}:{secrets.token_hex(4)}".encode()
        ).hexdigest()[:10].upper()
        token = f"HITL-{digest}"
        challenge = PendingApproval(
            approval_token=token,
            action_type=action_type,
            traveler_id=traveler_id,
            total_cost_usd=total_cost_usd,
            summary=summary,
        )
        self._pending[token] = challenge
        return challenge

    def verify_and_consume(
        self,
        *,
        approval_token: str,
        action_type: str,
        traveler_id: str,
    ) -> tuple[bool, str]:
        """Validate a human-supplied approval token and consume it if valid."""
        clean_token = approval_token.strip().upper()
        if not clean_token:
            return (
                False,
                "Missing HITL approval token. Present the itinerary summary and token to the traveler first.",
            )
        challenge = self._pending.get(clean_token)
        if challenge is None:
            return (
                False,
                f"Approval token '{clean_token}' is invalid or has already been used.",
            )
        if challenge.action_type != action_type or challenge.traveler_id != traveler_id:
            return (
                False,
                "Approval token does not match this traveler or booking action.",
            )
        del self._pending[clean_token]
        return (True, "Human confirmation verified.")


# Process-wide HITL gate shared by reservation & disruption rebooking tools.
GLOBAL_APPROVAL_GATE = ApprovalGate()


def requires_human_booking_approval(
    *,
    human_confirmed: bool = False,
    approval_token: str = "",
    **kwargs: Any,
) -> bool:
    """ADK ``FunctionTool(require_confirmation=...)`` predicate for high-stakes tools.

    Returns ``True`` (forcing ADK's confirmation stop) whenever the call has not
    yet been explicitly confirmed by the human with a valid approval token.
    """
    _ = kwargs
    return not (human_confirmed and bool(approval_token.strip()))
