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

"""Specialized ADK sub-agents forming TripPilot's multi-agent workflow.

Architecture:
1. ``preference_extractor_agent`` (Flash) — Recalls cross-session memories via
   ``PreloadMemoryTool``, extracts trip constraints, looks up policies.
2. ``itinerary_refinement_loop`` (``LoopAgent``, max_iterations=2):
   - ``itinerary_strategist_agent`` (Pro) — Multi-city routing & disruption rebooking.
   - ``budget_feasibility_critic_agent`` (Flash + Pydantic ``output_schema``) — Self-eval critic.
   - ``itinerary_escalation_checker`` (``BaseAgent``) — Stops the loop once grade == 'pass' or 'block'.
3. ``reservation_executor_agent`` (Flash + HITL-gated tools) — Executes bookings
   only after explicit human confirmation.
"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator

from google.adk.agents import Agent, BaseAgent, LoopAgent, SequentialAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions
from google.adk.tools.preload_memory_tool import PreloadMemoryTool

from app.config import TripPilotConfig
from app.instructions import (
    BUDGET_CRITIC_INSTRUCTION,
    ITINERARY_PRESENTER_INSTRUCTION,
    ITINERARY_STRATEGIST_INSTRUCTION,
    PREFERENCE_EXTRACTOR_INSTRUCTION,
    RESERVATION_EXECUTOR_INSTRUCTION,
)
from app.routing import TaskComplexity, build_gemini_model
from app.schemas import BudgetCriticVerdict
from app.tools.travel_tools import (
    check_hotel_inventory,
    commit_travel_reservation_tool,
    lookup_travel_policy,
    rebook_disrupted_leg_tool,
    save_traveler_preference,
    search_available_flights,
)


class ItineraryEscalationChecker(BaseAgent):
    """Custom ADK ``BaseAgent`` that exits ``LoopAgent`` once the critic passes or blocks."""

    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:
        raw_verdict = ctx.session.state.get("critic_verdict")
        grade: str | None = None
        if isinstance(raw_verdict, dict):
            grade = raw_verdict.get("grade")
        elif isinstance(raw_verdict, BudgetCriticVerdict):
            grade = raw_verdict.grade
        elif isinstance(raw_verdict, str):
            try:
                grade = json.loads(raw_verdict).get("grade")
            except json.JSONDecodeError:
                grade = None

        if grade in {"pass", "block"}:
            yield Event(author=self.name, actions=EventActions(escalate=True))
        else:
            yield Event(author=self.name)


def build_preference_extractor_agent(
    config: TripPilotConfig | None = None,
) -> Agent:
    """Build Stage 1 agent (Flash) for constraint extraction and memory/policy lookup."""
    return Agent(
        name="preference_extractor_agent",
        model=build_gemini_model(TaskComplexity.PREFERENCE_EXTRACTION, config=config),
        description=(
            "Extracts travel constraints, recalls persistent preferences, and "
            "retrieves applicable synthetic travel policies."
        ),
        instruction=PREFERENCE_EXTRACTOR_INSTRUCTION,
        tools=[
            PreloadMemoryTool(),
            lookup_travel_policy,
            save_traveler_preference,
        ],
        output_key="traveler_brief",
    )


def build_itinerary_strategist_agent(
    config: TripPilotConfig | None = None,
) -> Agent:
    """Build Stage 2 planning specialist (Pro) for multi-city & disruption optimization."""
    return Agent(
        name="itinerary_strategist_agent",
        model=build_gemini_model(TaskComplexity.MULTI_CITY_PLANNING, config=config),
        description=(
            "Complex multi-city itinerary optimizer and flight-disruption "
            "rebooking strategist powered by Gemini Pro."
        ),
        instruction=ITINERARY_STRATEGIST_INSTRUCTION,
        tools=[
            search_available_flights,
            check_hotel_inventory,
            lookup_travel_policy,
        ],
        output_key="proposed_itinerary",
    )


def build_budget_critic_agent(
    config: TripPilotConfig | None = None,
) -> Agent:
    """Build Stage 3 self-eval critic (Flash) enforcing strict ``BudgetCriticVerdict``."""
    return Agent(
        name="budget_feasibility_critic_agent",
        model=build_gemini_model(TaskComplexity.BUDGET_SELF_EVAL, config=config),
        description=(
            "Self-evaluation critic validating budget caps, policy compliance, "
            "and HITL requirements using a strict JSON output schema."
        ),
        instruction=BUDGET_CRITIC_INSTRUCTION,
        output_schema=BudgetCriticVerdict,
        output_key="critic_verdict",
    )


def build_trip_planning_pipeline(
    config: TripPilotConfig | None = None,
) -> SequentialAgent:
    """Build the Sequential + Loop multi-agent planning and disruption pipeline."""
    preference_extractor = build_preference_extractor_agent(config=config)
    strategist = build_itinerary_strategist_agent(config=config)
    critic = build_budget_critic_agent(config=config)
    escalation_checker = ItineraryEscalationChecker(
        name="itinerary_escalation_checker",
        description="Halts the itinerary refinement loop once critic grade is pass or block.",
    )

    refinement_loop = LoopAgent(
        name="itinerary_refinement_loop",
        description=(
            "Iteratively optimizes multi-city itineraries and disruption rebooking "
            "until the budget/policy self-eval critic approves."
        ),
        sub_agents=[strategist, critic, escalation_checker],
        max_iterations=2,
    )

    presenter = Agent(
        name="itinerary_presenter_agent",
        model=build_gemini_model(TaskComplexity.COORDINATOR_TRIAGE, config=config),
        description=(
            "Formats the critic-verified itinerary and HITL confirmation prompt "
            "into a clear concierge response for the traveler."
        ),
        instruction=ITINERARY_PRESENTER_INSTRUCTION,
        output_key="final_itinerary_summary",
    )

    return SequentialAgent(
        name="trip_planning_pipeline",
        description=(
            "End-to-end trip planning and flight-disruption rebooking pipeline: "
            "Preference Extraction -> Pro Strategy & Critic Refinement Loop -> Concierge Presentation."
        ),
        sub_agents=[preference_extractor, refinement_loop, presenter],
    )


def build_reservation_executor_agent(
    config: TripPilotConfig | None = None,
) -> Agent:
    """Build the HITL-gated reservation & disruption rebooking executor (Flash)."""
    return Agent(
        name="reservation_executor_agent",
        model=build_gemini_model(TaskComplexity.RESERVATION_EXECUTION, config=config),
        description=(
            "Executes synthetic flight/hotel bookings and disruption rebookings "
            "strictly behind TripPilot's Human-in-the-Loop approval gate."
        ),
        instruction=RESERVATION_EXECUTOR_INSTRUCTION,
        tools=[
            commit_travel_reservation_tool,
            rebook_disrupted_leg_tool,
        ],
        output_key="reservation_result",
    )
