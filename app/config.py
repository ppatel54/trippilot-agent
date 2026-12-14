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

"""Typed runtime configuration for TripPilot (local-first + Google Cloud)."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

_DEFAULT_DATA_DIR = Path(os.environ.get("TRIPPILOT_DATA_DIR", ".trippilot_data"))


@dataclass(frozen=True)
class TripPilotConfig:
    """Centralized configuration loaded from environment variables."""

    app_name: str = "app"
    root_agent_name: str = "trippilot_agent"
    service_name: str = "trippilot-agent"

    # Google Cloud settings (optional in local-first mode)
    gcp_project_id: str | None = None
    gcp_region: str = "us-central1"
    vertex_search_datastore_id: str | None = None
    agent_engine_id: str | None = None
    model_armor_template: str | None = None
    sdp_inspect_template: str | None = None
    sdp_deidentify_template: str | None = None

    # Feature toggles for GCP integrations (gracefully fall back locally)
    enable_gcp_secret_manager: bool = False
    enable_gcp_dlp: bool = False
    enable_cloud_trace: bool = False
    enable_gcp_model_armor: bool = False
    enable_memory_bank: bool = False

    # Model routing defaults (public Gemini models)
    fast_model: str = "gemini-3-flash-preview"
    reasoning_model: str = "gemini-3.1-pro-preview"

    # Local persistent storage paths
    data_dir: Path = _DEFAULT_DATA_DIR
    session_db_url: str = ""
    knowledge_db_path: Path = _DEFAULT_DATA_DIR / "knowledge.db"
    memory_db_path: Path = _DEFAULT_DATA_DIR / "memory.db"

    # Context compaction & policy thresholds
    compaction_interval: int = 12
    compaction_overlap_size: int = 3
    max_history_tokens: int = 6000
    hitl_budget_threshold_usd: float = 250.0
    default_trip_budget_cap_usd: float = 1200.0

    @classmethod
    def from_env(cls) -> TripPilotConfig:
        """Build a TripPilotConfig instance from environment variables."""
        requested_dir = Path(os.environ.get("TRIPPILOT_DATA_DIR", ".trippilot_data"))
        try:
            requested_dir.mkdir(parents=True, exist_ok=True)
            data_dir = requested_dir
        except OSError:
            # Read-only container filesystems (e.g., Vertex AI Agent Runtime) fall back to /tmp.
            data_dir = Path(tempfile.gettempdir()) / "trippilot_data"
            data_dir.mkdir(parents=True, exist_ok=True)
        default_session_url = f"sqlite+aiosqlite:///{(data_dir / 'sessions.db').resolve()}"

        def _bool(key: str, default: bool = False) -> bool:
            raw = os.environ.get(key)
            if raw is None:
                return default
            return raw.strip().lower() in {"1", "true", "yes", "on"}

        return cls(
            gcp_project_id=os.environ.get("GOOGLE_CLOUD_PROJECT") or None,
            gcp_region=os.environ.get("GOOGLE_CLOUD_REGION", "us-central1"),
            vertex_search_datastore_id=os.environ.get("VERTEX_SEARCH_DATASTORE_ID") or None,
            agent_engine_id=os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID") or None,
            model_armor_template=os.environ.get("MODEL_ARMOR_TEMPLATE") or None,
            sdp_inspect_template=os.environ.get("SDP_INSPECT_TEMPLATE") or None,
            sdp_deidentify_template=os.environ.get("SDP_DEIDENTIFY_TEMPLATE") or None,
            enable_gcp_secret_manager=_bool("ENABLE_GCP_SECRET_MANAGER", False),
            enable_gcp_dlp=_bool("ENABLE_GCP_DLP", False),
            enable_cloud_trace=_bool(
                "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY",
                _bool("ENABLE_CLOUD_TRACE", False),
            ),
            enable_gcp_model_armor=_bool("ENABLE_GCP_MODEL_ARMOR", False),
            enable_memory_bank=_bool("ENABLE_MEMORY_BANK", False),
            fast_model=os.environ.get("TRIPPILOT_FAST_MODEL", "gemini-3-flash-preview"),
            reasoning_model=os.environ.get(
                "TRIPPILOT_REASONING_MODEL", "gemini-3.1-pro-preview"
            ),
            data_dir=data_dir,
            session_db_url=os.environ.get("TRIPPILOT_SESSION_DB_URL", default_session_url),
            knowledge_db_path=data_dir / "knowledge.db",
            memory_db_path=data_dir / "memory.db",
            compaction_interval=int(os.environ.get("TRIPPILOT_COMPACTION_INTERVAL", "12")),
            compaction_overlap_size=int(os.environ.get("TRIPPILOT_COMPACTION_OVERLAP", "3")),
            max_history_tokens=int(os.environ.get("TRIPPILOT_MAX_HISTORY_TOKENS", "6000")),
            hitl_budget_threshold_usd=float(
                os.environ.get("TRIPPILOT_HITL_THRESHOLD_USD", "250.0")
            ),
            default_trip_budget_cap_usd=float(
                os.environ.get("TRIPPILOT_DEFAULT_BUDGET_CAP_USD", "1200.0")
            ),
        )
