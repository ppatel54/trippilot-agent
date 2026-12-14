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

"""Strategic model routing for TripPilot.

Routes latency-sensitive / structured tasks (triage, preference extraction,
policy critic self-eval, reservation execution, history summarization) to
Gemini Flash, while routing complex multi-city itinerary optimization and
disruption rebooking to Gemini Pro.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from google.adk.models import Gemini
from google.genai import types

from app.config import TripPilotConfig


class TaskComplexity(StrEnum):
    """Logical agent task classes mapped to appropriate Gemini model tiers."""

    COORDINATOR_TRIAGE = "coordinator_triage"
    PREFERENCE_EXTRACTION = "preference_extraction"
    MULTI_CITY_PLANNING = "multi_city_planning"
    DISRUPTION_REBOOKING = "disruption_rebooking"
    BUDGET_SELF_EVAL = "budget_self_eval"
    RESERVATION_EXECUTION = "reservation_execution"
    HISTORY_COMPACTION = "history_compaction"


@dataclass(frozen=True)
class ModelRouteDecision:
    """Auditable model routing decision returned by ``select_model_for_task``."""

    task: TaskComplexity
    model_name: str
    tier: str
    rationale: str


_PRO_TASKS: frozenset[TaskComplexity] = frozenset(
    {
        TaskComplexity.MULTI_CITY_PLANNING,
        TaskComplexity.DISRUPTION_REBOOKING,
    }
)


def select_model_for_task(
    task: TaskComplexity,
    *,
    config: TripPilotConfig | None = None,
) -> ModelRouteDecision:
    """Return the optimal Gemini model tier and rationale for a given task."""
    cfg = config or TripPilotConfig.from_env()
    if task in _PRO_TASKS:
        return ModelRouteDecision(
            task=task,
            model_name=cfg.reasoning_model,
            tier="pro",
            rationale=(
                "High-complexity multi-leg optimization, fare trade-offs, and "
                "disruption rebooking require deep reasoning."
            ),
        )
    return ModelRouteDecision(
        task=task,
        model_name=cfg.fast_model,
        tier="flash",
        rationale=(
            "Low-latency extraction, routing, structured self-evaluation, or "
            "deterministic tool dispatch is optimally served by Flash."
        ),
    )


def build_gemini_model(
    task: TaskComplexity,
    *,
    config: TripPilotConfig | None = None,
    retry_attempts: int = 3,
) -> Gemini:
    """Instantiate an ADK ``Gemini`` model configured via strategic routing."""
    decision = select_model_for_task(task, config=config)
    return Gemini(
        model=decision.model_name,
        retry_options=types.HttpRetryOptions(attempts=retry_attempts),
    )
