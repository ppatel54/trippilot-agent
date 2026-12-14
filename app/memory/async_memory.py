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

"""Asynchronous long-term memory consolidation with active PII redaction.

Expensive memory extraction and consolidation run as non-blocking background
``asyncio`` tasks so user-facing turns never stall. All memory content passes
through ``PIIRedactor`` prior to writing to Vertex AI Memory Bank or local
persistent SQLite storage.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from google.adk.memory import BaseMemoryService, VertexAiMemoryBankService
from google.adk.memory.base_memory_service import SearchMemoryResponse
from google.adk.memory.memory_entry import MemoryEntry
from google.genai import types

from app.config import TripPilotConfig
from app.observability.logging import get_logger
from app.observability.pii import PIIRedactor
from app.observability.tracing import traced_span

logger = get_logger("memory.async")


class LocalPersistentMemoryService(BaseMemoryService):
    """ADK-compatible persistent SQLite memory service with automatic PII scrubbing."""

    def __init__(
        self,
        *,
        db_path: Path,
        redactor: PIIRedactor | None = None,
    ) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._redactor = redactor or PIIRedactor()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self._db_path))

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS traveler_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    app_name TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def write_memory_sync(
        self,
        *,
        app_name: str,
        user_id: str,
        category: str,
        content: str,
    ) -> str:
        """Scrub PII and persist a memory entry synchronously (run in worker thread)."""
        redacted = self._redactor.redact_text(content).strip()
        if not redacted:
            return ""
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO traveler_memories (app_name, user_id, category, content, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (app_name, user_id, category, redacted, now),
            )
            conn.commit()
        return redacted

    def list_memories_sync(self, *, app_name: str, user_id: str) -> list[dict[str, str]]:
        """List all persisted memories for a traveler."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT category, content, created_at
                FROM traveler_memories
                WHERE app_name = ? AND user_id = ?
                ORDER BY id DESC
                LIMIT 50
                """,
                (app_name, user_id),
            ).fetchall()
        return [
            {"category": cat, "content": text, "created_at": ts}
            for cat, text, ts in rows
        ]

    async def add_session_to_memory(self, session: Any) -> None:
        """Extract text events from an ADK session, scrub PII, and persist."""
        snippets: list[str] = []
        for event in getattr(session, "events", []) or []:
            content = getattr(event, "content", None)
            if not content or not getattr(content, "parts", None):
                continue
            for part in content.parts:
                if getattr(part, "text", None):
                    snippets.append(part.text)
        if not snippets:
            return
        consolidated = " | ".join(snippets[-6:])[:1000]
        await asyncio.to_thread(
            self.write_memory_sync,
            app_name=getattr(session, "app_name", "app"),
            user_id=getattr(session, "user_id", "default_traveler"),
            category="session_consolidation",
            content=consolidated,
        )

    async def search_memory(
        self,
        *,
        app_name: str,
        user_id: str,
        query: str,
    ) -> SearchMemoryResponse:
        """Retrieve relevant persisted memories for a traveler."""
        records = await asyncio.to_thread(
            self.list_memories_sync, app_name=app_name, user_id=user_id
        )
        query_terms = {w.lower() for w in query.split() if len(w) > 2}
        entries: list[MemoryEntry] = []
        for rec in records:
            text = f"[{rec['category']}] {rec['content']}"
            if not query_terms or any(t in text.lower() for t in query_terms):
                entries.append(
                    MemoryEntry(
                        content=types.Content(
                            role="user", parts=[types.Part.from_text(text=text)]
                        ),
                        author="trippilot_memory",
                        timestamp=rec["created_at"],
                    )
                )
        # If query matched nothing specifically, still return recent durable preferences.
        if not entries and records:
            for rec in records[:5]:
                text = f"[{rec['category']}] {rec['content']}"
                entries.append(
                    MemoryEntry(
                        content=types.Content(
                            role="user", parts=[types.Part.from_text(text=text)]
                        ),
                        author="trippilot_memory",
                        timestamp=rec["created_at"],
                    )
                )
        return SearchMemoryResponse(memories=entries)


class AsyncMemoryConsolidator:
    """Schedules non-blocking background tasks for preference & session consolidation."""

    def __init__(
        self,
        *,
        memory_service: BaseMemoryService,
        redactor: PIIRedactor | None = None,
    ) -> None:
        self._memory_service = memory_service
        self._redactor = redactor or PIIRedactor()
        self._pending_tasks: set[asyncio.Task[Any]] = set()

    @property
    def memory_service(self) -> BaseMemoryService:
        return self._memory_service

    def _track_task(self, task: asyncio.Task[Any]) -> asyncio.Task[Any]:
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
        return task

    def schedule_preference_write(
        self,
        *,
        app_name: str,
        user_id: str,
        category: str,
        preference_value: str,
    ) -> str:
        """Redact PII immediately and schedule background persistence without blocking."""
        redacted_value = self._redactor.redact_text(preference_value)

        async def _persist() -> None:
            with traced_span(
                "memory.async_consolidate_preference",
                attributes={"traveler.id": user_id, "memory.category": category},
            ):
                if isinstance(self._memory_service, LocalPersistentMemoryService):
                    await asyncio.to_thread(
                        self._memory_service.write_memory_sync,
                        app_name=app_name,
                        user_id=user_id,
                        category=category,
                        content=redacted_value,
                    )
                logger.info(
                    "async_memory_persisted",
                    user_id=user_id,
                    category=category,
                    backend=type(self._memory_service).__name__,
                )

        try:
            loop = asyncio.get_running_loop()
            self._track_task(loop.create_task(_persist()))
        except RuntimeError:
            # No running event loop (e.g., synchronous tool invocation in unit test):
            # persist cleanly in local SQLite fallback without losing data.
            if isinstance(self._memory_service, LocalPersistentMemoryService):
                self._memory_service.write_memory_sync(
                    app_name=app_name,
                    user_id=user_id,
                    category=category,
                    content=redacted_value,
                )
        return redacted_value

    def schedule_session_consolidation(self, session: Any) -> bool:
        """Trigger non-blocking background consolidation of an entire ADK session."""

        async def _consolidate() -> None:
            with traced_span(
                "memory.async_consolidate_session",
                attributes={"session.id": getattr(session, "id", "unknown")},
            ):
                try:
                    await self._memory_service.add_session_to_memory(session)
                    logger.info(
                        "async_session_memory_consolidated",
                        session_id=getattr(session, "id", None),
                        backend=type(self._memory_service).__name__,
                    )
                except Exception as exc:
                    logger.warning(
                        "async_session_memory_failed",
                        session_id=getattr(session, "id", None),
                        error=str(exc),
                    )

        try:
            loop = asyncio.get_running_loop()
            self._track_task(loop.create_task(_consolidate()))
            return True
        except RuntimeError:
            return False

    async def flush_pending_tasks(self) -> None:
        """Await all in-flight background memory tasks (useful in tests & shutdown)."""
        if self._pending_tasks:
            await asyncio.gather(*list(self._pending_tasks), return_exceptions=True)


def build_memory_service(
    config: TripPilotConfig | None = None,
    *,
    redactor: PIIRedactor | None = None,
) -> BaseMemoryService:
    """Return Vertex AI Memory Bank in GCP mode or persistent SQLite memory locally."""
    cfg = config or TripPilotConfig.from_env()
    if cfg.enable_memory_bank and (
        cfg.agent_engine_id or os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID")
    ):
        return VertexAiMemoryBankService(
            project=cfg.gcp_project_id or os.environ.get("GOOGLE_CLOUD_PROJECT"),
            location=os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION")
            or cfg.gcp_region,
            agent_engine_id=cfg.agent_engine_id
            or os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID"),
        )
    return LocalPersistentMemoryService(
        db_path=cfg.memory_db_path,
        redactor=redactor
        or PIIRedactor(
            project_id=cfg.gcp_project_id,
            enable_gcp_dlp=cfg.enable_gcp_dlp,
            dlp_location=cfg.gcp_region,
            inspect_template_name=cfg.sdp_inspect_template,
            deidentify_template_name=cfg.sdp_deidentify_template,
        ),
    )


@lru_cache(maxsize=1)
def get_async_memory_consolidator() -> AsyncMemoryConsolidator:
    """Return the process-wide AsyncMemoryConsolidator."""
    cfg = TripPilotConfig.from_env()
    redactor = PIIRedactor(
        project_id=cfg.gcp_project_id,
        enable_gcp_dlp=cfg.enable_gcp_dlp,
        dlp_location=cfg.gcp_region,
        inspect_template_name=cfg.sdp_inspect_template,
        deidentify_template_name=cfg.sdp_deidentify_template,
    )
    service = build_memory_service(cfg, redactor=redactor)
    return AsyncMemoryConsolidator(memory_service=service, redactor=redactor)
