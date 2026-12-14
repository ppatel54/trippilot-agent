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

"""Synthetic travel planning, policy lookup, preference, and HITL booking tools.

Design highlights:
- Highly descriptive verb-noun tool names (e.g., ``search_available_flights``,
  ``rebook_disrupted_leg``, ``commit_travel_reservation``).
- Comprehensive Google-style docstrings for every tool and parameter.
- Strict Pydantic v2 input and output schema validation (``app/schemas.py``).
- Guided recoverable error envelopes (never raw unhandled exceptions).
- Explicit Human-in-the-Loop (HITL) confirmation stops on high-stakes actions.
"""

from __future__ import annotations

import uuid

from google.adk.tools import FunctionTool
from pydantic import ValidationError

from app.data.synthetic_catalog import (
    SUPPORTED_AIRPORTS,
    SYNTHETIC_FLIGHTS,
    SYNTHETIC_HOTELS,
)
from app.hitl import GLOBAL_APPROVAL_GATE, requires_human_booking_approval
from app.memory.async_memory import get_async_memory_consolidator
from app.memory.knowledge_store import get_policy_store
from app.schemas import (
    DisruptionRebookInput,
    DisruptionRebookOutput,
    FlightOption,
    FlightSearchInput,
    FlightSearchOutput,
    HotelInventoryInput,
    HotelInventoryOutput,
    HotelOption,
    PolicyLookupInput,
    PolicyLookupOutput,
    PreferenceUpdateInput,
    PreferenceUpdateOutput,
    ReservationCommitInput,
    ReservationCommitOutput,
)
from app.tools.errors import make_guided_error, validation_error_to_guided_response

_FLIGHT_INDEX: dict[str, dict] = {f["flight_id"]: f for f in SYNTHETIC_FLIGHTS}
_HOTEL_INDEX: dict[str, dict] = {h["hotel_id"]: h for h in SYNTHETIC_HOTELS}


def search_available_flights(
    origin_airport: str,
    destination_airport: str,
    departure_date: str,
    max_price_usd: float,
    nonstop_only: bool,
) -> dict:
    """Search scheduled synthetic flights matching route, date, fare, and stop filters.

    Use this tool during itinerary planning or disruption recovery to discover
    bookable flights on fictional carriers (SkyPulse Air, CloudLine Express,
    PacificJet Synthetic). Canceled or sold-out flights are excluded from
    bookable results.

    Args:
        origin_airport: 3-letter IATA departure airport code (e.g., 'SFO').
            Supported codes: SFO, AUS, DEN, SEA, NYC, CHI.
        destination_airport: 3-letter IATA arrival airport code (e.g., 'AUS').
            Must differ from ``origin_airport``.
        departure_date: Departure date in strict ISO format ``YYYY-MM-DD``
            (e.g., '2026-05-10').
        max_price_usd: Maximum one-way ticket fare in US dollars (must be > 0).
        nonstop_only: Set to ``True`` to restrict results to direct nonstop
            flights; set to ``False`` to include 1-stop connections.

    Returns:
        A JSON-serializable dictionary conforming to ``FlightSearchOutput`` when
        valid, or a guided ``ToolErrorResponse`` with recovery instructions and
        valid alternatives when inputs are unsupported or no fares match.
    """
    try:
        req = FlightSearchInput(
            origin_airport=origin_airport,
            destination_airport=destination_airport,
            departure_date=departure_date,
            max_price_usd=max_price_usd,
            nonstop_only=nonstop_only,
        )
    except ValidationError as exc:
        return validation_error_to_guided_response(
            exc,
            tool_name="search_available_flights",
            valid_alternatives=sorted(SUPPORTED_AIRPORTS.keys()),
        )

    if req.origin_airport == req.destination_airport:
        return make_guided_error(
            error_code="IDENTICAL_ORIGIN_DESTINATION",
            reason=f"Origin and destination airport cannot both be '{req.origin_airport}'.",
            suggested_next_action="Ask the traveler for a distinct destination airport code and retry.",
            valid_alternatives=[c for c in SUPPORTED_AIRPORTS if c != req.origin_airport],
        )

    for label, code in [
        ("origin_airport", req.origin_airport),
        ("destination_airport", req.destination_airport),
    ]:
        if code not in SUPPORTED_AIRPORTS:
            return make_guided_error(
                error_code="UNSUPPORTED_AIRPORT_CODE",
                reason=f"Airport code '{code}' for {label} is not in TripPilot's synthetic network.",
                suggested_next_action=(
                    "Inform the traveler that only synthetic partner hubs are supported "
                    "and retry with one of the valid_alternatives."
                ),
                valid_alternatives=[f"{k} ({v})" for k, v in SUPPORTED_AIRPORTS.items()],
            )

    route_matches = [
        f
        for f in SYNTHETIC_FLIGHTS
        if f["origin_airport"] == req.origin_airport
        and f["destination_airport"] == req.destination_airport
        and f["operational_status"] == "scheduled"
        and f["seats_remaining"] > 0
    ]
    if not route_matches:
        available_routes = sorted(
            {
                f"{f['origin_airport']}->{f['destination_airport']} ({f['departure_date']})"
                for f in SYNTHETIC_FLIGHTS
                if f["operational_status"] == "scheduled"
            }
        )
        return make_guided_error(
            error_code="NO_ROUTE_AVAILABLE",
            reason=(
                f"No synthetic flights operate directly between {req.origin_airport} "
                f"and {req.destination_airport}."
            ),
            suggested_next_action=(
                "Consider routing via a connecting hub or offer one of the supported "
                "synthetic routes listed in valid_alternatives."
            ),
            valid_alternatives=available_routes,
        )

    date_matches = [f for f in route_matches if f["departure_date"] == req.departure_date]
    if not date_matches:
        available_dates = sorted({f["departure_date"] for f in route_matches})
        return make_guided_error(
            error_code="NO_FLIGHTS_ON_DATE",
            reason=(
                f"No scheduled flights from {req.origin_airport} to "
                f"{req.destination_airport} on {req.departure_date}."
            ),
            suggested_next_action=(
                "Retry `search_available_flights` using one of the available departure "
                "dates listed in valid_alternatives, or confirm date flexibility with the traveler."
            ),
            valid_alternatives=available_dates,
        )

    filtered = [
        FlightOption(**f)
        for f in date_matches
        if f["fare_usd"] <= req.max_price_usd
        and (not req.nonstop_only or f["stops"] == 0)
    ]
    if not filtered:
        cheapest = min(date_matches, key=lambda item: item["fare_usd"])
        return make_guided_error(
            error_code="NO_FLIGHTS_WITHIN_FILTERS",
            reason=(
                f"Flights exist on {req.departure_date} from {req.origin_airport} to "
                f"{req.destination_airport}, but none match max_price_usd=${req.max_price_usd:.2f} "
                f"and nonstop_only={req.nonstop_only}."
            ),
            suggested_next_action=(
                f"Relax `nonstop_only` to False or raise `max_price_usd` to at least "
                f"${cheapest['fare_usd']:.2f} (flight {cheapest['flight_id']}, "
                f"{cheapest['stops']} stop(s)) and retry."
            ),
            valid_alternatives=[
                f"{f['flight_id']}: ${f['fare_usd']:.2f} ({f['stops']} stops)"
                for f in sorted(date_matches, key=lambda x: x["fare_usd"])
            ],
        )

    filtered.sort(key=lambda opt: opt.fare_usd)
    return FlightSearchOutput(
        origin_airport=req.origin_airport,
        destination_airport=req.destination_airport,
        departure_date=req.departure_date,
        total_matches=len(filtered),
        flights=filtered,
    ).model_dump()


def check_hotel_inventory(
    city_code: str,
    check_in_date: str,
    nights: int,
    max_nightly_rate_usd: float,
) -> dict:
    """Check synthetic hotel availability, nightly rates, and cancellation policies.

    Use this tool to find lodging options at a destination city within a nightly
    budget cap and calculate total stay cost across ``nights``.

    Args:
        city_code: 3-letter destination city/airport code (e.g., 'AUS', 'DEN').
        check_in_date: Check-in date in ``YYYY-MM-DD`` format.
        nights: Number of nights to stay (integer between 1 and 30).
        max_nightly_rate_usd: Maximum acceptable nightly room rate in USD.

    Returns:
        A JSON-serializable ``HotelInventoryOutput`` dictionary listing matching
        hotels sorted by nightly rate, or a guided ``ToolErrorResponse`` if the
        city is unsupported or all hotels exceed the nightly cap.
    """
    try:
        req = HotelInventoryInput(
            city_code=city_code,
            check_in_date=check_in_date,
            nights=nights,
            max_nightly_rate_usd=max_nightly_rate_usd,
        )
    except ValidationError as exc:
        return validation_error_to_guided_response(
            exc,
            tool_name="check_hotel_inventory",
            valid_alternatives=sorted({h["city_code"] for h in SYNTHETIC_HOTELS}),
        )

    city_hotels = [
        h
        for h in SYNTHETIC_HOTELS
        if h["city_code"] == req.city_code and h["rooms_available"] > 0
    ]
    if not city_hotels:
        return make_guided_error(
            error_code="UNSUPPORTED_HOTEL_CITY",
            reason=f"No synthetic partner hotels available in city '{req.city_code}'.",
            suggested_next_action="Retry with one of the supported partner cities in valid_alternatives.",
            valid_alternatives=sorted({h["city_code"] for h in SYNTHETIC_HOTELS}),
        )

    matching = [
        HotelOption(
            **h,
            total_stay_usd=round(h["nightly_rate_usd"] * req.nights, 2),
        )
        for h in city_hotels
        if h["nightly_rate_usd"] <= req.max_nightly_rate_usd
    ]
    if not matching:
        cheapest = min(city_hotels, key=lambda h: h["nightly_rate_usd"])
        return make_guided_error(
            error_code="HOTEL_RATE_EXCEEDS_CAP",
            reason=(
                f"All available hotels in {req.city_code} exceed "
                f"${req.max_nightly_rate_usd:.2f}/night."
            ),
            suggested_next_action=(
                f"Raise `max_nightly_rate_usd` to at least ${cheapest['nightly_rate_usd']:.2f} "
                f"({cheapest['hotel_name']}) or reduce nights to fit the overall trip budget."
            ),
            valid_alternatives=[
                f"{h['hotel_id']} ({h['hotel_name']}): ${h['nightly_rate_usd']:.2f}/night"
                for h in sorted(city_hotels, key=lambda x: x["nightly_rate_usd"])
            ],
        )

    matching.sort(key=lambda h: h.nightly_rate_usd)
    return HotelInventoryOutput(
        city_code=req.city_code,
        check_in_date=req.check_in_date,
        nights=req.nights,
        total_matches=len(matching),
        hotels=matching,
    ).model_dump()


def lookup_travel_policy(query: str, top_k: int) -> dict:
    """Retrieve synthetic corporate/concierge travel policies from persistent store.

    Queries Vertex AI Search when configured, or falls back to TripPilot's
    persistent SQLite vector store covering budget caps, disruption waivers,
    HITL booking governance, hotel check-in rules, and privacy standards.

    Args:
        query: Natural-language policy search query (e.g., 'canceled flight
            rebooking fee waiver cap').
        top_k: Number of top matching policy snippets to return (1 to 10).

    Returns:
        A JSON-serializable ``PolicyLookupOutput`` dictionary containing ranked
        policy snippets and the storage backend used.
    """
    try:
        req = PolicyLookupInput(query=query, top_k=top_k)
    except ValidationError as exc:
        return validation_error_to_guided_response(
            exc, tool_name="lookup_travel_policy"
        )

    backend, matches = get_policy_store().search(req.query, top_k=req.top_k)
    return PolicyLookupOutput(
        backend=backend,  # type: ignore[arg-type]
        matches=matches,
    ).model_dump()


def save_traveler_preference(
    traveler_id: str,
    category: str,
    preference_value: str,
) -> dict:
    """Queue a durable, PII-scrubbed traveler preference for async memory storage.

    Saves non-sensitive travel preferences (seat, meal, airline, hotel, budget,
    or layover preferences) asynchronously in the background without blocking
    the response turn. Any accidentally included PII is actively scrubbed before
    persistence.

    Args:
        traveler_id: Synthetic traveler identifier (e.g., 'traveler_alex').
        category: Preference category — one of 'seat', 'meal', 'airline',
            'hotel', 'budget', 'layover', or 'general'.
        preference_value: Short description of the preference (e.g., 'aisle seat,
            max 90 min layover').

    Returns:
        A ``PreferenceUpdateOutput`` confirming the redacted value and async task
        scheduling, or a guided ``ToolErrorResponse`` on invalid input.
    """
    try:
        req = PreferenceUpdateInput(
            traveler_id=traveler_id,
            category=category,  # type: ignore[arg-type]
            preference_value=preference_value,
        )
    except ValidationError as exc:
        return validation_error_to_guided_response(
            exc,
            tool_name="save_traveler_preference",
            valid_alternatives=[
                "seat",
                "meal",
                "airline",
                "hotel",
                "budget",
                "layover",
                "general",
            ],
        )

    redacted = get_async_memory_consolidator().schedule_preference_write(
        app_name="app",
        user_id=req.traveler_id,
        category=req.category,
        preference_value=req.preference_value,
    )
    return PreferenceUpdateOutput(
        traveler_id=req.traveler_id,
        category=req.category,
        redacted_value=redacted,
        async_task_scheduled=True,
    ).model_dump()


def commit_travel_reservation(
    traveler_id: str,
    flight_ids: list[str],
    hotel_ids: list[str],
    hotel_nights: int,
    trip_budget_cap_usd: float,
    human_confirmed: bool,
    approval_token: str,
) -> dict:
    """Commit a synthetic multi-city flight and hotel reservation (HITL gated).

    High-stakes financial action: when called with ``human_confirmed=False`` or
    without a valid ``approval_token``, this tool MUST NOT commit the booking.
    Instead it halts and returns ``status='awaiting_human_confirmation'`` with a
    single-use ``approval_token`` and itemized total cost for human review.

    Args:
        traveler_id: Synthetic traveler identifier (e.g., 'traveler_alex').
        flight_ids: Non-empty list of valid synthetic flight IDs to reserve
            (e.g., ['SP-101', 'SP-305']).
        hotel_ids: List of synthetic hotel IDs to reserve (pass ``[]`` if no hotel).
        hotel_nights: Number of hotel nights per selected hotel (0 to 30).
        trip_budget_cap_usd: Traveler's approved total trip budget in USD.
        human_confirmed: Must be ``True`` ONLY after the human explicitly approved
            the itemized cost and ``approval_token``.
        approval_token: Single-use HITL token returned during the confirmation
            challenge step (pass ``""`` on the initial confirmation request).

    Returns:
        A ``ReservationCommitOutput`` with ``status='awaiting_human_confirmation'``
        (before confirmation) or ``status='confirmed'`` (after verified human
        confirmation), or a guided ``ToolErrorResponse`` on invalid IDs or
        budget/token violations.
    """
    try:
        req = ReservationCommitInput(
            traveler_id=traveler_id,
            flight_ids=flight_ids,
            hotel_ids=hotel_ids,
            hotel_nights=hotel_nights,
            trip_budget_cap_usd=trip_budget_cap_usd,
            human_confirmed=human_confirmed,
            approval_token=approval_token,
        )
    except ValidationError as exc:
        return validation_error_to_guided_response(
            exc, tool_name="commit_travel_reservation"
        )

    total_cost = 0.0
    for fid in req.flight_ids:
        flight = _FLIGHT_INDEX.get(fid)
        if flight is None:
            return make_guided_error(
                error_code="UNKNOWN_FLIGHT_ID",
                reason=f"Flight ID '{fid}' does not exist in TripPilot's synthetic catalog.",
                suggested_next_action="Run `search_available_flights` and pass only valid returned flight IDs.",
                valid_alternatives=sorted(
                    f["flight_id"]
                    for f in SYNTHETIC_FLIGHTS
                    if f["operational_status"] == "scheduled"
                ),
            )
        if flight["operational_status"] != "scheduled" or flight["seats_remaining"] <= 0:
            return make_guided_error(
                error_code="FLIGHT_NOT_BOOKABLE",
                reason=(
                    f"Flight '{fid}' is currently '{flight['operational_status']}' "
                    f"with {flight['seats_remaining']} seats remaining."
                ),
                suggested_next_action=(
                    "Call `search_available_flights` for an active replacement flight "
                    "or use `rebook_disrupted_leg` if replacing a canceled flight."
                ),
            )
        total_cost += flight["fare_usd"]

    for hid in req.hotel_ids:
        hotel = _HOTEL_INDEX.get(hid)
        if hotel is None:
            return make_guided_error(
                error_code="UNKNOWN_HOTEL_ID",
                reason=f"Hotel ID '{hid}' does not exist in TripPilot's synthetic catalog.",
                suggested_next_action="Run `check_hotel_inventory` and pass only valid returned hotel IDs.",
                valid_alternatives=sorted(_HOTEL_INDEX.keys()),
            )
        total_cost += hotel["nightly_rate_usd"] * max(1, req.hotel_nights)

    total_cost = round(total_cost, 2)
    within_budget = total_cost <= req.trip_budget_cap_usd

    if not req.human_confirmed or not req.approval_token:
        challenge = GLOBAL_APPROVAL_GATE.create_challenge(
            action_type="commit_travel_reservation",
            traveler_id=req.traveler_id,
            total_cost_usd=total_cost,
            summary=f"Flights={req.flight_ids}, Hotels={req.hotel_ids}, Total=${total_cost:.2f}",
        )
        budget_note = (
            "within budget"
            if within_budget
            else f"EXCEEDS budget cap of ${req.trip_budget_cap_usd:.2f} by ${total_cost - req.trip_budget_cap_usd:.2f}"
        )
        return ReservationCommitOutput(
            status="awaiting_human_confirmation",
            approval_token=challenge.approval_token,
            flight_ids=req.flight_ids,
            hotel_ids=req.hotel_ids,
            total_cost_usd=total_cost,
            budget_cap_usd=req.trip_budget_cap_usd,
            within_budget=within_budget,
            message=(
                f"HUMAN CONFIRMATION REQUIRED: Total cost is ${total_cost:.2f} ({budget_note}). "
                f"Present this breakdown to the traveler and obtain explicit confirmation "
                f"referencing approval token '{challenge.approval_token}' before calling "
                "commit_travel_reservation with human_confirmed=True."
            ),
        ).model_dump()

    valid_token, reason = GLOBAL_APPROVAL_GATE.verify_and_consume(
        approval_token=req.approval_token,
        action_type="commit_travel_reservation",
        traveler_id=req.traveler_id,
    )
    if not valid_token:
        return make_guided_error(
            error_code="INVALID_HITL_APPROVAL_TOKEN",
            reason=reason,
            suggested_next_action=(
                "Call `commit_travel_reservation` with `human_confirmed=False` and "
                "`approval_token=''` to generate a fresh HITL approval token, then ask "
                "the traveler to confirm explicitly."
            ),
        )

    confirmation_code = f"TP-{uuid.uuid4().hex[:8].upper()}"
    return ReservationCommitOutput(
        status="confirmed",
        confirmation_code=confirmation_code,
        flight_ids=req.flight_ids,
        hotel_ids=req.hotel_ids,
        total_cost_usd=total_cost,
        budget_cap_usd=req.trip_budget_cap_usd,
        within_budget=within_budget,
        message=(
            f"Synthetic reservation {confirmation_code} confirmed for flights "
            f"{req.flight_ids} and hotels {req.hotel_ids} totaling ${total_cost:.2f}."
        ),
    ).model_dump()


def rebook_disrupted_leg(
    traveler_id: str,
    disrupted_flight_id: str,
    replacement_flight_id: str,
    max_rebooking_budget_usd: float,
    human_confirmed: bool,
    approval_token: str,
) -> dict:
    """Rebook a canceled or severely delayed synthetic flight leg (HITL gated).

    Verifies that ``disrupted_flight_id`` is eligible for disruption recovery,
    validates that ``replacement_flight_id`` operates on the same route within
    ``max_rebooking_budget_usd``, applies the synthetic disruption fee waiver
    when fare <= $400, and requires explicit human confirmation via an approval
    token before finalizing the rebooking.

    Args:
        traveler_id: Synthetic traveler identifier (e.g., 'traveler_alex').
        disrupted_flight_id: Flight ID of the canceled/delayed leg (e.g., 'SP-402').
        replacement_flight_id: Active replacement flight ID (e.g., 'SP-101' or 'PJ-518').
        max_rebooking_budget_usd: Maximum allowed replacement fare in USD.
        human_confirmed: Must be ``True`` ONLY after explicit human confirmation.
        approval_token: Single-use HITL approval token from the confirmation step.

    Returns:
        A ``DisruptionRebookOutput`` pausing for confirmation or returning a
        rebooking reference, or a guided ``ToolErrorResponse`` on invalid flight
        IDs, route mismatch, or budget exceedance.
    """
    try:
        req = DisruptionRebookInput(
            traveler_id=traveler_id,
            disrupted_flight_id=disrupted_flight_id,
            replacement_flight_id=replacement_flight_id,
            max_rebooking_budget_usd=max_rebooking_budget_usd,
            human_confirmed=human_confirmed,
            approval_token=approval_token,
        )
    except ValidationError as exc:
        return validation_error_to_guided_response(
            exc, tool_name="rebook_disrupted_leg"
        )

    original = _FLIGHT_INDEX.get(req.disrupted_flight_id)
    if original is None:
        return make_guided_error(
            error_code="UNKNOWN_DISRUPTED_FLIGHT",
            reason=f"Original flight '{req.disrupted_flight_id}' not found.",
            suggested_next_action="Verify the disrupted flight ID with the traveler and retry.",
            valid_alternatives=[
                f["flight_id"]
                for f in SYNTHETIC_FLIGHTS
                if f["operational_status"] in {"canceled", "delayed"}
            ],
        )

    replacement = _FLIGHT_INDEX.get(req.replacement_flight_id)
    if replacement is None or replacement["operational_status"] != "scheduled":
        return make_guided_error(
            error_code="INVALID_REPLACEMENT_FLIGHT",
            reason=f"Replacement flight '{req.replacement_flight_id}' is unavailable or not scheduled.",
            suggested_next_action="Call `search_available_flights` for active alternatives on the same route.",
            valid_alternatives=[
                f["flight_id"]
                for f in SYNTHETIC_FLIGHTS
                if f["origin_airport"] == original["origin_airport"]
                and f["destination_airport"] == original["destination_airport"]
                and f["operational_status"] == "scheduled"
            ],
        )

    if (
        replacement["origin_airport"] != original["origin_airport"]
        or replacement["destination_airport"] != original["destination_airport"]
    ):
        return make_guided_error(
            error_code="ROUTE_MISMATCH",
            reason=(
                f"Replacement flight {req.replacement_flight_id} flies "
                f"{replacement['origin_airport']}->{replacement['destination_airport']}, "
                f"not {original['origin_airport']}->{original['destination_airport']}."
            ),
            suggested_next_action="Select a replacement flight matching the original origin and destination.",
        )

    fare = replacement["fare_usd"]
    if fare > req.max_rebooking_budget_usd:
        cheaper = [
            f"{f['flight_id']} (${f['fare_usd']:.2f})"
            for f in SYNTHETIC_FLIGHTS
            if f["origin_airport"] == original["origin_airport"]
            and f["destination_airport"] == original["destination_airport"]
            and f["operational_status"] == "scheduled"
            and f["fare_usd"] <= req.max_rebooking_budget_usd
        ]
        return make_guided_error(
            error_code="REBOOKING_BUDGET_EXCEEDED",
            reason=(
                f"Replacement flight {req.replacement_flight_id} costs ${fare:.2f}, "
                f"exceeding max_rebooking_budget_usd=${req.max_rebooking_budget_usd:.2f}."
            ),
            suggested_next_action="Choose a lower-cost replacement flight from valid_alternatives or request a budget increase from the traveler.",
            valid_alternatives=cheaper,
        )

    waiver_applied = original["operational_status"] == "canceled" and fare <= 400.0

    if not req.human_confirmed or not req.approval_token:
        challenge = GLOBAL_APPROVAL_GATE.create_challenge(
            action_type="rebook_disrupted_leg",
            traveler_id=req.traveler_id,
            total_cost_usd=fare,
            summary=(
                f"Rebook {req.disrupted_flight_id} -> {req.replacement_flight_id} "
                f"(${fare:.2f}, waiver={waiver_applied})"
            ),
        )
        return DisruptionRebookOutput(
            status="awaiting_human_confirmation",
            approval_token=challenge.approval_token,
            disrupted_flight_id=req.disrupted_flight_id,
            replacement_flight_id=req.replacement_flight_id,
            replacement_fare_usd=fare,
            budget_cap_usd=req.max_rebooking_budget_usd,
            policy_waiver_applied=waiver_applied,
            message=(
                f"HUMAN CONFIRMATION REQUIRED: Rebooking {req.disrupted_flight_id} onto "
                f"{req.replacement_flight_id} (${fare:.2f}, fee waiver applied={waiver_applied}). "
                f"Confirm explicitly with approval token '{challenge.approval_token}' to execute."
            ),
        ).model_dump()

    valid_token, reason = GLOBAL_APPROVAL_GATE.verify_and_consume(
        approval_token=req.approval_token,
        action_type="rebook_disrupted_leg",
        traveler_id=req.traveler_id,
    )
    if not valid_token:
        return make_guided_error(
            error_code="INVALID_HITL_APPROVAL_TOKEN",
            reason=reason,
            suggested_next_action=(
                "Request a fresh approval token by calling `rebook_disrupted_leg` "
                "with `human_confirmed=False` and `approval_token=''`."
            ),
        )

    rebook_ref = f"RBK-{uuid.uuid4().hex[:8].upper()}"
    return DisruptionRebookOutput(
        status="rebooked",
        rebooking_reference=rebook_ref,
        disrupted_flight_id=req.disrupted_flight_id,
        replacement_flight_id=req.replacement_flight_id,
        replacement_fare_usd=fare,
        budget_cap_usd=req.max_rebooking_budget_usd,
        policy_waiver_applied=waiver_applied,
        message=(
            f"Rebooking {rebook_ref} confirmed: {req.disrupted_flight_id} replaced by "
            f"{req.replacement_flight_id} at ${fare:.2f} (fee waiver={waiver_applied})."
        ),
    ).model_dump()


# ADK FunctionTools with conditional HITL confirmation hooks enabled.
commit_travel_reservation_tool = FunctionTool(
    func=commit_travel_reservation,
    require_confirmation=requires_human_booking_approval,
)

rebook_disrupted_leg_tool = FunctionTool(
    func=rebook_disrupted_leg,
    require_confirmation=requires_human_booking_approval,
)
