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

"""100% synthetic flight, hotel, and policy fixtures for TripPilot."""

from __future__ import annotations

SUPPORTED_AIRPORTS: dict[str, str] = {
    "SFO": "San Francisco Synthetic Intl",
    "AUS": "Austin Horizon Regional",
    "DEN": "Denver Peak Intl",
    "SEA": "Seattle Cascade Hub",
    "NYC": "New York Metro Synthetic",
    "CHI": "Chicago Lakefront Intl",
}

SYNTHETIC_FLIGHTS: list[dict] = [
    # SFO -> AUS
    {
        "flight_id": "SP-101",
        "carrier": "SkyPulse Air",
        "origin_airport": "SFO",
        "destination_airport": "AUS",
        "departure_date": "2026-05-10",
        "departure_time_local": "08:15",
        "arrival_time_local": "13:45",
        "stops": 0,
        "duration_minutes": 210,
        "fare_usd": 245.0,
        "cabin_class": "economy",
        "refundable": True,
        "seats_remaining": 7,
        "operational_status": "scheduled",
    },
    {
        "flight_id": "CL-204",
        "carrier": "CloudLine Express",
        "origin_airport": "SFO",
        "destination_airport": "AUS",
        "departure_date": "2026-05-10",
        "departure_time_local": "11:30",
        "arrival_time_local": "18:20",
        "stops": 1,
        "duration_minutes": 290,
        "fare_usd": 189.0,
        "cabin_class": "economy",
        "refundable": False,
        "seats_remaining": 14,
        "operational_status": "scheduled",
    },
    {
        "flight_id": "SP-402",
        "carrier": "SkyPulse Air",
        "origin_airport": "SFO",
        "destination_airport": "AUS",
        "departure_date": "2026-05-10",
        "departure_time_local": "07:00",
        "arrival_time_local": "12:30",
        "stops": 0,
        "duration_minutes": 210,
        "fare_usd": 260.0,
        "cabin_class": "economy",
        "refundable": True,
        "seats_remaining": 0,
        "operational_status": "canceled",
    },
    {
        "flight_id": "PJ-518",
        "carrier": "PacificJet Synthetic",
        "origin_airport": "SFO",
        "destination_airport": "AUS",
        "departure_date": "2026-05-10",
        "departure_time_local": "14:10",
        "arrival_time_local": "19:45",
        "stops": 0,
        "duration_minutes": 215,
        "fare_usd": 315.0,
        "cabin_class": "economy",
        "refundable": True,
        "seats_remaining": 4,
        "operational_status": "scheduled",
    },
    {
        "flight_id": "SP-999",
        "carrier": "SkyPulse Air",
        "origin_airport": "SFO",
        "destination_airport": "AUS",
        "departure_date": "2026-05-10",
        "departure_time_local": "16:00",
        "arrival_time_local": "21:30",
        "stops": 0,
        "duration_minutes": 210,
        "fare_usd": 980.0,
        "cabin_class": "business",
        "refundable": True,
        "seats_remaining": 2,
        "operational_status": "scheduled",
    },
    # AUS -> DEN
    {
        "flight_id": "SP-305",
        "carrier": "SkyPulse Air",
        "origin_airport": "AUS",
        "destination_airport": "DEN",
        "departure_date": "2026-05-13",
        "departure_time_local": "09:20",
        "arrival_time_local": "10:45",
        "stops": 0,
        "duration_minutes": 145,
        "fare_usd": 175.0,
        "cabin_class": "economy",
        "refundable": True,
        "seats_remaining": 9,
        "operational_status": "scheduled",
    },
    {
        "flight_id": "CL-312",
        "carrier": "CloudLine Express",
        "origin_airport": "AUS",
        "destination_airport": "DEN",
        "departure_date": "2026-05-13",
        "departure_time_local": "15:10",
        "arrival_time_local": "17:55",
        "stops": 1,
        "duration_minutes": 225,
        "fare_usd": 135.0,
        "cabin_class": "economy",
        "refundable": False,
        "seats_remaining": 11,
        "operational_status": "scheduled",
    },
    # DEN -> SFO
    {
        "flight_id": "PJ-710",
        "carrier": "PacificJet Synthetic",
        "origin_airport": "DEN",
        "destination_airport": "SFO",
        "departure_date": "2026-05-15",
        "departure_time_local": "13:00",
        "arrival_time_local": "14:40",
        "stops": 0,
        "duration_minutes": 160,
        "fare_usd": 195.0,
        "cabin_class": "economy",
        "refundable": True,
        "seats_remaining": 6,
        "operational_status": "scheduled",
    },
    # SFO -> SEA & SEA -> NYC
    {
        "flight_id": "CL-410",
        "carrier": "CloudLine Express",
        "origin_airport": "SFO",
        "destination_airport": "SEA",
        "departure_date": "2026-05-10",
        "departure_time_local": "10:00",
        "arrival_time_local": "12:15",
        "stops": 0,
        "duration_minutes": 135,
        "fare_usd": 160.0,
        "cabin_class": "economy",
        "refundable": True,
        "seats_remaining": 12,
        "operational_status": "scheduled",
    },
    {
        "flight_id": "SP-620",
        "carrier": "SkyPulse Air",
        "origin_airport": "SEA",
        "destination_airport": "NYC",
        "departure_date": "2026-05-12",
        "departure_time_local": "08:00",
        "arrival_time_local": "16:25",
        "stops": 0,
        "duration_minutes": 325,
        "fare_usd": 310.0,
        "cabin_class": "economy",
        "refundable": True,
        "seats_remaining": 5,
        "operational_status": "scheduled",
    },
]

SYNTHETIC_HOTELS: list[dict] = [
    {
        "hotel_id": "HTL-AUS-01",
        "hotel_name": "MesaStay Downtown Austin",
        "city_code": "AUS",
        "nightly_rate_usd": 125.0,
        "free_cancellation": True,
        "loyalty_program": "MesaRewards",
        "amenities": ["wifi", "breakfast", "late_checkout", "gym"],
        "rooms_available": 5,
    },
    {
        "hotel_id": "HTL-AUS-02",
        "hotel_name": "HarborView Suites Austin",
        "city_code": "AUS",
        "nightly_rate_usd": 215.0,
        "free_cancellation": True,
        "loyalty_program": "HarborClub",
        "amenities": ["wifi", "pool", "airport_shuttle", "workspace"],
        "rooms_available": 3,
    },
    {
        "hotel_id": "HTL-DEN-01",
        "hotel_name": "PineCrest Lodge Denver",
        "city_code": "DEN",
        "nightly_rate_usd": 140.0,
        "free_cancellation": True,
        "loyalty_program": "PinePerks",
        "amenities": ["wifi", "breakfast", "rail_access"],
        "rooms_available": 8,
    },
    {
        "hotel_id": "HTL-SEA-01",
        "hotel_name": "HarborView Suites Seattle",
        "city_code": "SEA",
        "nightly_rate_usd": 165.0,
        "free_cancellation": True,
        "loyalty_program": "HarborClub",
        "amenities": ["wifi", "waterfront_view", "workspace"],
        "rooms_available": 6,
    },
    {
        "hotel_id": "HTL-NYC-01",
        "hotel_name": "MetroLoft Synthetic Midtown",
        "city_code": "NYC",
        "nightly_rate_usd": 240.0,
        "free_cancellation": False,
        "loyalty_program": "MetroClub",
        "amenities": ["wifi", "gym"],
        "rooms_available": 4,
    },
]

SYNTHETIC_POLICIES: list[dict] = [
    {
        "policy_id": "POL-DISRUPTION-01",
        "title": "Canceled Flight Disruption Rebooking & Waiver Policy",
        "category": "disruption",
        "content": (
            "When a scheduled flight is canceled or delayed by more than 3 hours, "
            "travelers qualify for a fee waiver on same-day partner rebooking up to "
            "$400 USD per leg without requiring manager pre-approval. Human traveler "
            "confirmation via HITL approval token is still mandatory before committing "
            "the replacement ticket."
        ),
    },
    {
        "policy_id": "POL-BUDGET-02",
        "title": "Standard Multi-City Trip Budget & Cabin Policy",
        "category": "budget",
        "content": (
            "Standard domestic multi-city itineraries default to an economy or "
            "premium_economy cap of $1,200 USD total unless the traveler specifies "
            "a lower cap. Business class requires explicit budget override and "
            "human confirmation. Hotel nightly rates should target $220 USD or less."
        ),
    },
    {
        "policy_id": "POL-HITL-03",
        "title": "Human-in-the-Loop Financial Commitment Gate",
        "category": "governance",
        "content": (
            "All synthetic flight bookings, hotel reservations, and disruption "
            "rebookings require an explicit human confirmation stop. The agent must "
            "present itemized costs, total USD impact, and an approval token before "
            "committing any reservation."
        ),
    },
    {
        "policy_id": "POL-PRIVACY-04",
        "title": "Traveler PII Redaction & Cross-Session Memory Policy",
        "category": "privacy",
        "content": (
            "Only non-sensitive travel preferences (seat preference, dietary needs, "
            "layover limits, hotel cancellation rules) may be persisted across "
            "sessions. Passport numbers, emails, phone numbers, payment cards, and "
            "loyalty account IDs must be scrubbed before logging or memory storage."
        ),
    },
    {
        "policy_id": "POL-HOTEL-05",
        "title": "Disruption Hotel Check-In Protection Rule",
        "category": "lodging",
        "content": (
            "During flight disruption rebooking, prioritize replacement flights "
            "arriving before 21:00 local time so existing hotel check-in reservations "
            "remain intact without incurring late-arrival penalties."
        ),
    },
]
