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

"""Strict Pydantic v2 JSON schemas for TripPilot tool I/O and critic verdicts.

All models enforce ``extra="forbid"`` and explicit field validation so tool
arguments and structured agent outputs are strictly validated before execution.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictSchema(BaseModel):
    """Base schema forbidding unknown fields to strictly constrain LLM payloads."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------------------
# Tool Error Envelope (Guided Error Handling)
# ---------------------------------------------------------------------------


class ToolErrorResponse(StrictSchema):
    """Structured recoverable error returned to the LLM instead of crashing."""

    status: Literal["error"] = "error"
    error_code: str = Field(description="Machine-readable error identifier.")
    recoverable: bool = Field(
        default=True, description="Whether the agent can recover by adjusting parameters."
    )
    reason: str = Field(description="Human-readable explanation of what failed.")
    suggested_next_action: str = Field(
        description="Concrete step-by-step recovery guidance for the LLM."
    )
    valid_alternatives: list[str] = Field(
        default_factory=list,
        description="Valid options (e.g., supported airport codes or dates) to retry with.",
    )


# ---------------------------------------------------------------------------
# Flight Search I/O
# ---------------------------------------------------------------------------


class FlightSearchInput(StrictSchema):
    """Validated input schema for ``search_available_flights``."""

    origin_airport: str = Field(
        min_length=3,
        max_length=3,
        description="3-letter IATA airport code for departure (e.g., 'SFO').",
    )
    destination_airport: str = Field(
        min_length=3,
        max_length=3,
        description="3-letter IATA airport code for arrival (e.g., 'AUS').",
    )
    departure_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Departure date in ISO format YYYY-MM-DD.",
    )
    max_price_usd: float = Field(
        gt=0,
        le=10000,
        description="Maximum acceptable fare in USD.",
    )
    nonstop_only: bool = Field(
        default=False,
        description="If true, return only nonstop flights.",
    )

    @field_validator("origin_airport", "destination_airport")
    @classmethod
    def _uppercase_iata(cls, value: str) -> str:
        code = value.upper()
        if not code.isalpha():
            raise ValueError("Airport code must consist of 3 alphabetic characters.")
        return code


class FlightOption(StrictSchema):
    """Single synthetic flight offer."""

    flight_id: str = Field(description="Unique synthetic flight identifier (e.g., SP-101).")
    carrier: str = Field(description="Fictional airline name.")
    origin_airport: str
    destination_airport: str
    departure_date: str
    departure_time_local: str
    arrival_time_local: str
    stops: int = Field(ge=0)
    duration_minutes: int = Field(gt=0)
    fare_usd: float = Field(gt=0)
    cabin_class: Literal["economy", "premium_economy", "business"]
    refundable: bool
    seats_remaining: int = Field(ge=0)
    operational_status: Literal["scheduled", "delayed", "canceled"] = "scheduled"


class FlightSearchOutput(StrictSchema):
    """Validated output schema for ``search_available_flights``."""

    status: Literal["success"] = "success"
    origin_airport: str
    destination_airport: str
    departure_date: str
    total_matches: int = Field(ge=0)
    flights: list[FlightOption]


# ---------------------------------------------------------------------------
# Hotel Inventory I/O
# ---------------------------------------------------------------------------


class HotelInventoryInput(StrictSchema):
    """Validated input schema for ``check_hotel_inventory``."""

    city_code: str = Field(
        min_length=3,
        max_length=3,
        description="3-letter destination city/airport code (e.g., 'AUS', 'DEN').",
    )
    check_in_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Check-in date in YYYY-MM-DD format.",
    )
    nights: int = Field(ge=1, le=30, description="Number of nights to stay.")
    max_nightly_rate_usd: float = Field(
        gt=0,
        le=2500,
        description="Maximum acceptable nightly rate in USD.",
    )

    @field_validator("city_code")
    @classmethod
    def _uppercase_city(cls, value: str) -> str:
        return value.upper()


class HotelOption(StrictSchema):
    """Single synthetic hotel inventory record."""

    hotel_id: str
    hotel_name: str
    city_code: str
    nightly_rate_usd: float = Field(gt=0)
    total_stay_usd: float = Field(gt=0)
    free_cancellation: bool
    loyalty_program: str
    amenities: list[str]
    rooms_available: int = Field(ge=0)


class HotelInventoryOutput(StrictSchema):
    """Validated output schema for ``check_hotel_inventory``."""

    status: Literal["success"] = "success"
    city_code: str
    check_in_date: str
    nights: int
    total_matches: int = Field(ge=0)
    hotels: list[HotelOption]


# ---------------------------------------------------------------------------
# Policy & Preference I/O
# ---------------------------------------------------------------------------


class PolicyLookupInput(StrictSchema):
    """Validated input schema for ``lookup_travel_policy``."""

    query: str = Field(
        min_length=2,
        max_length=300,
        description="Natural-language travel policy question (e.g., 'canceled flight rebooking cap').",
    )
    top_k: int = Field(default=3, ge=1, le=10, description="Number of policy snippets to return.")


class PolicySnippet(StrictSchema):
    """Single policy document returned from persistent policy store."""

    policy_id: str
    title: str
    category: str
    summary: str
    relevance_score: float = Field(ge=0.0, le=1.0)


class PolicyLookupOutput(StrictSchema):
    """Validated output schema for ``lookup_travel_policy``."""

    status: Literal["success"] = "success"
    backend: Literal["vertex_ai_search", "local_sqlite_vector"]
    matches: list[PolicySnippet]


class PreferenceUpdateInput(StrictSchema):
    """Validated input schema for ``save_traveler_preference``."""

    traveler_id: str = Field(min_length=2, max_length=64)
    category: Literal["seat", "meal", "airline", "hotel", "budget", "layover", "general"]
    preference_value: str = Field(min_length=1, max_length=200)


class PreferenceUpdateOutput(StrictSchema):
    """Validated output schema for ``save_traveler_preference``."""

    status: Literal["queued"] = "queued"
    traveler_id: str
    category: str
    redacted_value: str
    async_task_scheduled: bool = True


# ---------------------------------------------------------------------------
# HITL Reservation Commit & Disruption Rebooking I/O
# ---------------------------------------------------------------------------


class ReservationCommitInput(StrictSchema):
    """Validated input schema for ``commit_travel_reservation``."""

    traveler_id: str = Field(min_length=2, max_length=64)
    flight_ids: list[str] = Field(min_length=1, max_length=6)
    hotel_ids: list[str] = Field(default_factory=list, max_length=4)
    hotel_nights: int = Field(default=1, ge=0, le=30)
    trip_budget_cap_usd: float = Field(gt=0, le=20000)
    human_confirmed: bool = Field(
        default=False,
        description="Must be True ONLY after the human user explicitly confirmed the booking.",
    )
    approval_token: str = Field(
        default="",
        description="Confirmation token returned by the HITL approval gate.",
    )


class ReservationCommitOutput(StrictSchema):
    """Validated output schema for ``commit_travel_reservation``."""

    status: Literal["confirmed", "awaiting_human_confirmation"]
    confirmation_code: str | None = None
    approval_token: str | None = None
    flight_ids: list[str]
    hotel_ids: list[str]
    total_cost_usd: float = Field(ge=0)
    budget_cap_usd: float = Field(gt=0)
    within_budget: bool
    message: str


class DisruptionRebookInput(StrictSchema):
    """Validated input schema for ``rebook_disrupted_leg``."""

    traveler_id: str = Field(min_length=2, max_length=64)
    disrupted_flight_id: str = Field(min_length=3, max_length=20)
    replacement_flight_id: str = Field(min_length=3, max_length=20)
    max_rebooking_budget_usd: float = Field(gt=0, le=10000)
    human_confirmed: bool = Field(
        default=False,
        description="Must be True ONLY after explicit human confirmation.",
    )
    approval_token: str = Field(default="")


class DisruptionRebookOutput(StrictSchema):
    """Validated output schema for ``rebook_disrupted_leg``."""

    status: Literal["rebooked", "awaiting_human_confirmation"]
    rebooking_reference: str | None = None
    approval_token: str | None = None
    disrupted_flight_id: str
    replacement_flight_id: str
    replacement_fare_usd: float = Field(ge=0)
    budget_cap_usd: float = Field(gt=0)
    policy_waiver_applied: bool
    message: str


# ---------------------------------------------------------------------------
# Self-Evaluation Critic Structured Output
# ---------------------------------------------------------------------------


class BudgetCriticVerdict(StrictSchema):
    """Structured output schema enforced on ``budget_feasibility_critic_agent``."""

    grade: Literal["pass", "revise", "block"] = Field(
        description="pass if itinerary satisfies budget, policy, and connection rules; revise if fixable; block if infeasible."
    )
    estimated_total_usd: float = Field(ge=0.0)
    budget_cap_usd: float = Field(ge=0.0)
    within_budget: bool
    policy_violations: list[str] = Field(default_factory=list)
    requires_human_approval: bool = Field(
        default=True,
        description="Always True before any booking or rebooking execution.",
    )
    revision_instructions: str = Field(
        default="",
        description="Concrete fixes for itinerary_strategist_agent when grade == 'revise'.",
    )

    @field_validator("budget_cap_usd")
    @classmethod
    def _positive_budget_cap(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("budget_cap_usd must be positive.")
        return value


def export_tool_json_schemas() -> dict[str, dict]:
    """Export JSON Schema definitions for all TripPilot tool inputs and outputs."""
    models = [
        FlightSearchInput,
        FlightSearchOutput,
        HotelInventoryInput,
        HotelInventoryOutput,
        PolicyLookupInput,
        PolicyLookupOutput,
        PreferenceUpdateInput,
        PreferenceUpdateOutput,
        ReservationCommitInput,
        ReservationCommitOutput,
        DisruptionRebookInput,
        DisruptionRebookOutput,
        BudgetCriticVerdict,
        ToolErrorResponse,
    ]
    return {model.__name__: model.model_json_schema() for model in models}
