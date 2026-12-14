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

"""Unit & contract tests for Pillar 1 (Tools, Schemas, Guided Errors) & HITL."""

from __future__ import annotations

import inspect

import pytest
from pydantic import ValidationError

from app.hitl import requires_human_booking_approval
from app.schemas import FlightSearchInput, export_tool_json_schemas
from app.tools.travel_tools import (
    check_hotel_inventory,
    commit_travel_reservation,
    lookup_travel_policy,
    rebook_disrupted_leg,
    save_traveler_preference,
    search_available_flights,
)


def test_all_tools_have_comprehensive_docstrings_and_descriptive_names() -> None:
    tools = [
        search_available_flights,
        check_hotel_inventory,
        lookup_travel_policy,
        save_traveler_preference,
        commit_travel_reservation,
        rebook_disrupted_leg,
    ]
    for fn in tools:
        doc = inspect.getdoc(fn) or ""
        assert len(doc) >= 120, f"{fn.__name__} docstring is too short"
        assert "Args:" in doc and "Returns:" in doc
        assert "_" in fn.__name__


def test_strict_json_schemas_forbid_extra_fields() -> None:
    schemas = export_tool_json_schemas()
    assert "FlightSearchInput" in schemas
    assert "BudgetCriticVerdict" in schemas
    assert schemas["FlightSearchInput"]["additionalProperties"] is False

    with pytest.raises(ValidationError):
        FlightSearchInput(
            origin_airport="SFO",
            destination_airport="AUS",
            departure_date="2026-05-10",
            max_price_usd=400.0,
            nonstop_only=True,
            unexpected_field="should_fail",  # type: ignore[call-arg]
        )


def test_search_available_flights_happy_path_and_excludes_canceled() -> None:
    res = search_available_flights(
        origin_airport="sfo",
        destination_airport="aus",
        departure_date="2026-05-10",
        max_price_usd=350.0,
        nonstop_only=True,
    )
    assert res["status"] == "success"
    flight_ids = [f["flight_id"] for f in res["flights"]]
    assert "SP-101" in flight_ids
    assert "PJ-518" in flight_ids
    assert "SP-402" not in flight_ids  # canceled flight must not appear
    assert "CL-204" not in flight_ids  # 1-stop excluded by nonstop_only=True


def test_search_available_flights_guided_error_recovery() -> None:
    bad_airport = search_available_flights(
        origin_airport="ZZZ",
        destination_airport="AUS",
        departure_date="2026-05-10",
        max_price_usd=400.0,
        nonstop_only=False,
    )
    assert bad_airport["status"] == "error"
    assert bad_airport["error_code"] == "UNSUPPORTED_AIRPORT_CODE"
    assert bad_airport["recoverable"] is True
    assert len(bad_airport["valid_alternatives"]) >= 5
    assert "valid_alternatives" in bad_airport["suggested_next_action"]

    bad_date = search_available_flights(
        origin_airport="SFO",
        destination_airport="AUS",
        departure_date="2026-12-25",
        max_price_usd=400.0,
        nonstop_only=False,
    )
    assert bad_date["status"] == "error"
    assert bad_date["error_code"] == "NO_FLIGHTS_ON_DATE"
    assert "2026-05-10" in bad_date["valid_alternatives"]

    too_cheap = search_available_flights(
        origin_airport="SFO",
        destination_airport="AUS",
        departure_date="2026-05-10",
        max_price_usd=50.0,
        nonstop_only=True,
    )
    assert too_cheap["status"] == "error"
    assert too_cheap["error_code"] == "NO_FLIGHTS_WITHIN_FILTERS"
    assert len(too_cheap["valid_alternatives"]) > 0


def test_check_hotel_inventory_happy_and_guided_error() -> None:
    ok = check_hotel_inventory(
        city_code="AUS",
        check_in_date="2026-05-10",
        nights=2,
        max_nightly_rate_usd=150.0,
    )
    assert ok["status"] == "success"
    assert ok["hotels"][0]["hotel_id"] == "HTL-AUS-01"
    assert ok["hotels"][0]["total_stay_usd"] == 250.0

    capped = check_hotel_inventory(
        city_code="AUS",
        check_in_date="2026-05-10",
        nights=2,
        max_nightly_rate_usd=50.0,
    )
    assert capped["status"] == "error"
    assert capped["error_code"] == "HOTEL_RATE_EXCEEDS_CAP"


def test_lookup_travel_policy_returns_disruption_waiver() -> None:
    res = lookup_travel_policy(query="canceled flight rebooking fee waiver", top_k=2)
    assert res["status"] == "success"
    assert res["backend"] == "local_sqlite_vector"
    assert res["matches"][0]["policy_id"] == "POL-DISRUPTION-01"


def test_hitl_reservation_commit_requires_confirmation_then_succeeds() -> None:
    assert requires_human_booking_approval(human_confirmed=False, approval_token="") is True
    assert requires_human_booking_approval(human_confirmed=True, approval_token="HITL-123") is False

    # Step 1: Unconfirmed call halts at HITL gate and returns approval token.
    pending = commit_travel_reservation(
        traveler_id="traveler_alex",
        flight_ids=["SP-101", "SP-305"],
        hotel_ids=["HTL-AUS-01"],
        hotel_nights=2,
        trip_budget_cap_usd=850.0,
        human_confirmed=False,
        approval_token="",
    )
    assert pending["status"] == "awaiting_human_confirmation"
    assert pending["total_cost_usd"] == 670.0
    assert pending["within_budget"] is True
    token = pending["approval_token"]
    assert token and token.startswith("HITL-")

    # Step 2: Invalid token is rejected with guided recovery instructions.
    wrong = commit_travel_reservation(
        traveler_id="traveler_alex",
        flight_ids=["SP-101", "SP-305"],
        hotel_ids=["HTL-AUS-01"],
        hotel_nights=2,
        trip_budget_cap_usd=850.0,
        human_confirmed=True,
        approval_token="HITL-FAKE000000",
    )
    assert wrong["status"] == "error"
    assert wrong["error_code"] == "INVALID_HITL_APPROVAL_TOKEN"

    # Step 3: Valid human confirmation executes reservation cleanly.
    confirmed = commit_travel_reservation(
        traveler_id="traveler_alex",
        flight_ids=["SP-101", "SP-305"],
        hotel_ids=["HTL-AUS-01"],
        hotel_nights=2,
        trip_budget_cap_usd=850.0,
        human_confirmed=True,
        approval_token=token,
    )
    assert confirmed["status"] == "confirmed"
    assert confirmed["confirmation_code"].startswith("TP-")

    # Step 4: Replaying a consumed single-use token is rejected.
    replay = commit_travel_reservation(
        traveler_id="traveler_alex",
        flight_ids=["SP-101", "SP-305"],
        hotel_ids=["HTL-AUS-01"],
        hotel_nights=2,
        trip_budget_cap_usd=850.0,
        human_confirmed=True,
        approval_token=token,
    )
    assert replay["status"] == "error"
    assert replay["error_code"] == "INVALID_HITL_APPROVAL_TOKEN"


def test_rebook_disrupted_leg_enforces_budget_and_hitl() -> None:
    over_budget = rebook_disrupted_leg(
        traveler_id="traveler_alex",
        disrupted_flight_id="SP-402",
        replacement_flight_id="SP-999",
        max_rebooking_budget_usd=400.0,
        human_confirmed=False,
        approval_token="",
    )
    assert over_budget["status"] == "error"
    assert over_budget["error_code"] == "REBOOKING_BUDGET_EXCEEDED"
    assert len(over_budget["valid_alternatives"]) >= 2

    pending = rebook_disrupted_leg(
        traveler_id="traveler_alex",
        disrupted_flight_id="SP-402",
        replacement_flight_id="SP-101",
        max_rebooking_budget_usd=400.0,
        human_confirmed=False,
        approval_token="",
    )
    assert pending["status"] == "awaiting_human_confirmation"
    assert pending["policy_waiver_applied"] is True

    rebooked = rebook_disrupted_leg(
        traveler_id="traveler_alex",
        disrupted_flight_id="SP-402",
        replacement_flight_id="SP-101",
        max_rebooking_budget_usd=400.0,
        human_confirmed=True,
        approval_token=pending["approval_token"],
    )
    assert rebooked["status"] == "rebooked"
    assert rebooked["rebooking_reference"].startswith("RBK-")
