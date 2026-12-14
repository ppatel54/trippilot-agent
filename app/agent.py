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

"""TripPilot ADK entrypoint exporting ``root_agent`` and ``app``.

Wires all 5 AgentOps pillars:
1. Tool & Interface Design — Descriptive Pydantic-validated tools + guided errors.
2. Context & Memory — Global constitution, ADK EventsCompactionConfig +
   ContextCacheConfig, persistent sessions/policies, async memory consolidation.
3. Orchestration & Logic — Coordinator + Sequential/Loop sub-agents, strategic
   Flash/Pro model routing, guardrail plugin, and HITL confirmation hooks.
4. Observability & Tracing — Structured JSON logging (intent vs. outcome),
   OpenTelemetry tracing, and active PII redaction.
5. Infrastructure & Secrets — Agents CLI manifest, Terraform IaC, Secret Manager.
"""

from __future__ import annotations

from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.adk.apps import App
from google.adk.plugins.global_instruction_plugin import GlobalInstructionPlugin
from google.adk.tools.preload_memory_tool import PreloadMemoryTool

from app.agents.sub_agents import (
    build_reservation_executor_agent,
    build_trip_planning_pipeline,
)
from app.config import TripPilotConfig
from app.instructions import COORDINATOR_INSTRUCTION, GLOBAL_CONSTITUTION
from app.memory.async_memory import get_async_memory_consolidator
from app.memory.compaction import (
    build_context_cache_config,
    build_events_compaction_config,
)
from app.observability.logging import configure_structured_logging
from app.observability.pii import PIIRedactor
from app.observability.tracing import configure_tracing
from app.plugins.guardrails import TripPilotGuardrailPlugin
from app.plugins.observability_plugin import ObservabilityPlugin
from app.routing import TaskComplexity, build_gemini_model
from app.tools.travel_tools import lookup_travel_policy, save_traveler_preference

CONFIG = TripPilotConfig.from_env()
REDACTOR = PIIRedactor(
    project_id=CONFIG.gcp_project_id,
    enable_gcp_dlp=CONFIG.enable_gcp_dlp,
    dlp_location=CONFIG.gcp_region,
    inspect_template_name=CONFIG.sdp_inspect_template,
    deidentify_template_name=CONFIG.sdp_deidentify_template,
)

configure_tracing(
    service_name=CONFIG.service_name,
    enable_cloud_trace=CONFIG.enable_cloud_trace,
    project_id=CONFIG.gcp_project_id,
)
configure_structured_logging(redactor=REDACTOR)


async def schedule_async_memory_consolidation(
    callback_context: CallbackContext,
) -> None:
    """Non-blocking ``after_agent_callback`` scheduling background memory consolidation."""
    session = getattr(callback_context, "session", None)
    if session is not None:
        get_async_memory_consolidator().schedule_session_consolidation(session)
    return None


trip_planning_pipeline = build_trip_planning_pipeline(config=CONFIG)
reservation_executor_agent = build_reservation_executor_agent(config=CONFIG)

root_agent = Agent(
    # Kept strictly in sync with create_params.root_agent_name in agents-cli-manifest.yaml.
    name="trippilot_agent",
    model=build_gemini_model(TaskComplexity.COORDINATOR_TRIAGE, config=CONFIG),
    description=(
        "TripPilot synthetic multi-city travel planner and flight-disruption "
        "rebooking concierge coordinator."
    ),
    instruction=COORDINATOR_INSTRUCTION,
    tools=[
        PreloadMemoryTool(),
        lookup_travel_policy,
        save_traveler_preference,
    ],
    sub_agents=[
        trip_planning_pipeline,
        reservation_executor_agent,
    ],
    after_agent_callback=schedule_async_memory_consolidation,
)

app = App(
    root_agent=root_agent,
    name="app",
    plugins=[
        GlobalInstructionPlugin(global_instruction=GLOBAL_CONSTITUTION),
        TripPilotGuardrailPlugin(
            redactor=REDACTOR,
            enable_model_armor=CONFIG.enable_gcp_model_armor,
            model_armor_template=CONFIG.model_armor_template,
        ),
        ObservabilityPlugin(redactor=REDACTOR),
    ],
    events_compaction_config=build_events_compaction_config(CONFIG),
    context_cache_config=build_context_cache_config(),
)
