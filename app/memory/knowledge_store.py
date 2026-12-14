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

"""Persistent travel policy knowledge store (Vertex AI Search + SQLite vector store)."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.config import TripPilotConfig
from app.data.synthetic_catalog import SYNTHETIC_POLICIES
from app.schemas import PolicySnippet

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _term_vector(text: str) -> dict[str, float]:
    tokens = _tokenize(text)
    if not tokens:
        return {}
    counts = Counter(tokens)
    norm = math.sqrt(sum(v * v for v in counts.values())) or 1.0
    return {term: count / norm for term, count in counts.items()}


def _cosine_similarity(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    shared = set(vec_a) & set(vec_b)
    return sum(vec_a[k] * vec_b[k] for k in shared)


class TravelPolicyKnowledgeStore:
    """Persistent vector/document store for travel policies.

    Queries Vertex AI Search (Discovery Engine) when ``vertex_search_datastore_id``
    is configured; otherwise queries a persistent SQLite vector index seeded
    with TripPilot's synthetic policies.
    """

    def __init__(
        self,
        *,
        db_path: Path,
        vertex_search_datastore_id: str | None = None,
        search_client: Any = None,
    ) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._datastore_id = vertex_search_datastore_id
        self._search_client = search_client
        self._init_sqlite()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self._db_path))

    def _init_sqlite(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS policy_documents (
                    policy_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL,
                    content TEXT NOT NULL,
                    vector_json TEXT NOT NULL
                )
                """
            )
            existing = conn.execute("SELECT COUNT(*) FROM policy_documents").fetchone()[0]
            if existing == 0:
                for doc in SYNTHETIC_POLICIES:
                    combined = f"{doc['title']} {doc['category']} {doc['content']}"
                    vec = _term_vector(combined)
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO policy_documents
                        (policy_id, title, category, content, vector_json)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            doc["policy_id"],
                            doc["title"],
                            doc["category"],
                            doc["content"],
                            json.dumps(vec),
                        ),
                    )
            conn.commit()

    def _query_vertex_ai_search(self, query: str, top_k: int) -> list[PolicySnippet]:
        client = self._search_client
        if client is None:
            from google.cloud import discoveryengine_v1 as discoveryengine

            client = discoveryengine.SearchServiceClient()
            self._search_client = client

        serving_config = f"{self._datastore_id}/servingConfigs/default_config"
        response = client.search(
            request={
                "serving_config": serving_config,
                "query": query,
                "page_size": top_k,
            }
        )
        results: list[PolicySnippet] = []
        for idx, item in enumerate(response.results):
            doc = item.document
            derived = dict(doc.derived_struct_data) if doc.derived_struct_data else {}
            results.append(
                PolicySnippet(
                    policy_id=doc.id or f"VAS-{idx + 1}",
                    title=str(derived.get("title", "Travel Policy")),
                    category=str(derived.get("category", "policy")),
                    summary=str(derived.get("snippet", derived.get("content", "")))[:400],
                    relevance_score=max(0.1, round(1.0 - idx * 0.1, 3)),
                )
            )
        return results

    def search(self, query: str, *, top_k: int = 3) -> tuple[str, list[PolicySnippet]]:
        """Retrieve relevant travel policy snippets with backend attribution."""
        if self._datastore_id:
            try:
                vas_matches = self._query_vertex_ai_search(query, top_k)
                if vas_matches:
                    return ("vertex_ai_search", vas_matches)
            except Exception:
                # Fall back to persistent SQLite vector index if Vertex AI Search is unreachable.
                pass

        q_vec = _term_vector(query)
        scored: list[tuple[float, PolicySnippet]] = []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT policy_id, title, category, content, vector_json FROM policy_documents"
            ).fetchall()

        for policy_id, title, category, content, vector_json in rows:
            doc_vec = json.loads(vector_json)
            score = _cosine_similarity(q_vec, doc_vec)
            scored.append(
                (
                    score,
                    PolicySnippet(
                        policy_id=policy_id,
                        title=title,
                        category=category,
                        summary=content,
                        relevance_score=round(min(1.0, max(0.0, score)), 4),
                    ),
                )
            )

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return ("local_sqlite_vector", [snippet for _, snippet in scored[:top_k]])


@lru_cache(maxsize=1)
def get_policy_store() -> TravelPolicyKnowledgeStore:
    """Return the process-wide persistent travel policy knowledge store."""
    cfg = TripPilotConfig.from_env()
    return TravelPolicyKnowledgeStore(
        db_path=cfg.knowledge_db_path,
        vertex_search_datastore_id=cfg.vertex_search_datastore_id,
    )
