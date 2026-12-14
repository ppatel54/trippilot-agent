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

"""Context bloat management: ADK event compaction, context caching, and sliding window."""

from __future__ import annotations

from dataclasses import dataclass

from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.apps.app import EventsCompactionConfig
from google.adk.apps.llm_event_summarizer import LlmEventSummarizer

from app.config import TripPilotConfig
from app.observability.pii import PIIRedactor
from app.routing import TaskComplexity, build_gemini_model


@dataclass(frozen=True)
class CompactionResult:
    """Result of sliding-window token-budget conversation compaction."""

    compacted_messages: list[dict[str, str]]
    summarized_count: int
    estimated_tokens_before: int
    estimated_tokens_after: int
    was_compacted: bool


def estimate_tokens(text: str) -> int:
    """Fast heuristic token estimator (~4 chars per token)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def build_events_compaction_config(
    config: TripPilotConfig | None = None,
) -> EventsCompactionConfig:
    """Create ADK ``EventsCompactionConfig`` using Flash for sliding-window summarization."""
    cfg = config or TripPilotConfig.from_env()
    summarizer = LlmEventSummarizer(
        llm=build_gemini_model(TaskComplexity.HISTORY_COMPACTION, config=cfg),
    )
    return EventsCompactionConfig(
        compaction_interval=cfg.compaction_interval,
        overlap_size=cfg.compaction_overlap_size,
        summarizer=summarizer,
    )


def build_context_cache_config(
    *,
    min_tokens: int = 2048,
    ttl_seconds: int = 1800,
    cache_intervals: int = 10,
) -> ContextCacheConfig:
    """Create ADK ``ContextCacheConfig`` for caching static instructions & policy context."""
    return ContextCacheConfig(
        min_tokens=min_tokens,
        ttl_seconds=ttl_seconds,
        cache_intervals=cache_intervals,
    )


def compact_conversation_history(
    messages: list[dict[str, str]],
    *,
    max_tokens: int = 2000,
    keep_recent_turns: int = 4,
    redactor: PIIRedactor | None = None,
) -> CompactionResult:
    """Compact long conversation history via sliding window + extractive summary.

    Preserves the newest ``keep_recent_turns`` messages verbatim and compresses
    older messages into a single PII-scrubbed summary message whenever total
    estimated tokens exceed ``max_tokens``.
    """
    scrubber = redactor or PIIRedactor()
    tokens_before = sum(estimate_tokens(m.get("content", "")) for m in messages)

    if tokens_before <= max_tokens or len(messages) <= keep_recent_turns:
        return CompactionResult(
            compacted_messages=list(messages),
            summarized_count=0,
            estimated_tokens_before=tokens_before,
            estimated_tokens_after=tokens_before,
            was_compacted=False,
        )

    older = messages[:-keep_recent_turns]
    recent = messages[-keep_recent_turns:]

    bullet_lines: list[str] = []
    for msg in older:
        role = msg.get("role", "user")
        clean_text = scrubber.redact_text(msg.get("content", "")).strip()
        snippet = clean_text[:140] + ("..." if len(clean_text) > 140 else "")
        bullet_lines.append(f"- [{role}] {snippet}")

    summary_text = (
        f"Compacted summary of {len(older)} earlier turns:\n" + "\n".join(bullet_lines)
    )
    # Trim summary if still over remaining budget.
    recent_tokens = sum(estimate_tokens(m.get("content", "")) for m in recent)
    remaining_chars = max(200, (max_tokens - recent_tokens) * 4)
    if len(summary_text) > remaining_chars:
        summary_text = summary_text[: remaining_chars - 3] + "..."

    compacted = [{"role": "system", "content": summary_text}, *recent]
    tokens_after = sum(estimate_tokens(m.get("content", "")) for m in compacted)

    return CompactionResult(
        compacted_messages=compacted,
        summarized_count=len(older),
        estimated_tokens_before=tokens_before,
        estimated_tokens_after=tokens_after,
        was_compacted=True,
    )
