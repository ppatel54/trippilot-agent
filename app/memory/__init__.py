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

"""Context compaction, persistent session/knowledge stores, and async memory."""

from app.memory.async_memory import (
    AsyncMemoryConsolidator,
    LocalPersistentMemoryService,
    build_memory_service,
    get_async_memory_consolidator,
)
from app.memory.compaction import (
    CompactionResult,
    build_context_cache_config,
    build_events_compaction_config,
    compact_conversation_history,
)
from app.memory.knowledge_store import TravelPolicyKnowledgeStore, get_policy_store
from app.memory.session_store import build_persistent_session_service

__all__ = [
    "AsyncMemoryConsolidator",
    "CompactionResult",
    "LocalPersistentMemoryService",
    "TravelPolicyKnowledgeStore",
    "build_context_cache_config",
    "build_events_compaction_config",
    "build_memory_service",
    "build_persistent_session_service",
    "compact_conversation_history",
    "get_async_memory_consolidator",
    "get_policy_store",
]
