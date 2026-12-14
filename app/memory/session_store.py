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

"""Persistent session service factory (Vertex AI Sessions / Cloud SQL / SQLite)."""

from __future__ import annotations

import os
from pathlib import Path

from google.adk.sessions import BaseSessionService, VertexAiSessionService
from google.adk.sessions.sqlite_session_service import SqliteSessionService

from app.config import TripPilotConfig


def build_persistent_session_service(
    config: TripPilotConfig | None = None,
) -> BaseSessionService:
    """Return a persistent ADK session service for the active runtime environment.

    Resolution order:
    1. Managed ``VertexAiSessionService`` when deployed on Vertex AI Agent Runtime
       (``GOOGLE_CLOUD_AGENT_ENGINE_ID`` is set).
    2. ``DatabaseSessionService`` when an external SQL database URL (e.g., Cloud SQL
       PostgreSQL) is configured via ``TRIPPILOT_EXTERNAL_DB_URL``.
    3. Local persistent ``SqliteSessionService`` backed by ``sessions.db`` so
       conversation state persists across restarts in local-first mode.
    """
    cfg = config or TripPilotConfig.from_env()

    if agent_engine_id := (cfg.agent_engine_id or os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID")):
        return VertexAiSessionService(
            project=cfg.gcp_project_id or os.environ.get("GOOGLE_CLOUD_PROJECT"),
            location=os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION")
            or cfg.gcp_region,
            agent_engine_id=agent_engine_id,
        )

    if external_db_url := os.environ.get("TRIPPILOT_EXTERNAL_DB_URL"):
        from google.adk.sessions import DatabaseSessionService

        return DatabaseSessionService(db_url=external_db_url)

    db_path = Path(cfg.data_dir) / "sessions.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return SqliteSessionService(db_path=str(db_path))
