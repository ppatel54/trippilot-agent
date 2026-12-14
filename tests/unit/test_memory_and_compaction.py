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

"""Unit tests for Pillar 2 (Compaction, Persistent Sessions/Knowledge, Async Memory)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import TripPilotConfig
from app.memory.async_memory import (
    AsyncMemoryConsolidator,
    LocalPersistentMemoryService,
)
from app.memory.compaction import (
    build_context_cache_config,
    build_events_compaction_config,
    compact_conversation_history,
)
from app.memory.knowledge_store import TravelPolicyKnowledgeStore
from app.memory.session_store import build_persistent_session_service


def test_history_compaction_reduces_tokens_and_redacts_pii() -> None:
    messages = [
        {
            "role": "user",
            "content": (
                f"Turn {i}: Plan trip SFO to AUS. Email alex{i}@example.test "
                f"passport P1234567{i} details " + ("x" * 180)
            ),
        }
        for i in range(10)
    ]
    result = compact_conversation_history(messages, max_tokens=250, keep_recent_turns=3)
    assert result.was_compacted is True
    assert result.summarized_count == 7
    assert len(result.compacted_messages) == 4  # 1 summary + 3 recent
    assert result.estimated_tokens_after < result.estimated_tokens_before
    summary_content = result.compacted_messages[0]["content"]
    assert "example.test" not in summary_content
    assert "[REDACTED_EMAIL]" in summary_content
    assert "[REDACTED_PASSPORT]" in summary_content


def test_adk_compaction_and_context_cache_configs() -> None:
    compaction_cfg = build_events_compaction_config()
    cache_cfg = build_context_cache_config()
    assert compaction_cfg.compaction_interval >= 1
    assert compaction_cfg.overlap_size >= 0
    assert compaction_cfg.summarizer is not None
    assert cache_cfg.min_tokens == 2048


@pytest.mark.asyncio
async def test_persistent_sqlite_session_service_persists_state(tmp_path: Path) -> None:
    cfg = TripPilotConfig(data_dir=tmp_path)
    service = build_persistent_session_service(cfg)
    created = await service.create_session(
        app_name="app",
        user_id="traveler_alex",
        state={"trip_budget_cap_usd": 850.0},
    )
    fetched = await service.get_session(
        app_name="app",
        user_id="traveler_alex",
        session_id=created.id,
    )
    assert fetched is not None
    assert fetched.state["trip_budget_cap_usd"] == 850.0
    assert (tmp_path / "sessions.db").exists()


def test_persistent_policy_knowledge_store_vector_retrieval(tmp_path: Path) -> None:
    store = TravelPolicyKnowledgeStore(db_path=tmp_path / "knowledge.db")
    backend, results = store.search("hotel check-in late arrival disruption", top_k=2)
    assert backend == "local_sqlite_vector"
    assert len(results) == 2
    assert results[0].policy_id == "POL-HOTEL-05"


@pytest.mark.asyncio
async def test_async_memory_consolidator_runs_non_blocking_and_scrubs_pii(
    tmp_path: Path,
) -> None:
    mem_service = LocalPersistentMemoryService(db_path=tmp_path / "memory.db")
    consolidator = AsyncMemoryConsolidator(memory_service=mem_service)

    redacted = consolidator.schedule_preference_write(
        app_name="app",
        user_id="traveler_alex",
        category="seat",
        preference_value="Aisle seat only; reach me at alex@example.test or 555-234-5678",
    )
    assert "[REDACTED_EMAIL]" in redacted
    assert "[REDACTED_PHONE]" in redacted
    assert "alex@example.test" not in redacted

    await consolidator.flush_pending_tasks()

    recalled = await mem_service.search_memory(
        app_name="app", user_id="traveler_alex", query="aisle seat"
    )
    assert len(recalled.memories) == 1
    stored_text = recalled.memories[0].content.parts[0].text
    assert "Aisle seat only" in stored_text
    assert "alex@example.test" not in stored_text
    assert "555-234-5678" not in stored_text
