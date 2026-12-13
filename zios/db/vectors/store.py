"""MNEMOS Semantic Vectors: consolidação vetorial de longo prazo integrada ao SARA.

Consolida memórias episódicas do `ZiosMemory` (SQLite) em embeddings determinísticos
offline (via `SaraEncoder` lazy ou vetorização lexical normalizada), persistindo os
vetores em SQLite e permitindo busca semântica por similaridade de cosseno.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from zios.core.memory import ZiosMemory

DEFAULT_VECTOR_DIM = 64


def _normalize_vector(values: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in values))
    if norm <= 1e-12:
        return [0.0 for _ in values]
    return [round(v / norm, 6) for v in values]


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    length = min(len(vec_a), len(vec_b))
    if length == 0:
        return 0.0
    dot = sum(vec_a[i] * vec_b[i] for i in range(length))
    norm_a = math.sqrt(sum(vec_a[i] * vec_a[i] for i in range(length)))
    norm_b = math.sqrt(sum(vec_b[i] * vec_b[i] for i in range(length)))
    if norm_a <= 1e-12 or norm_b <= 1e-12:
        return 0.0
    return round(dot / (norm_a * norm_b), 6)


def _encode_text_offline(text: str, dim: int = DEFAULT_VECTOR_DIM) -> list[float]:
    """Gera embedding determinístico local combinando tokens lexicais (zero rede externa)."""
    tokens = re.findall(r"[0-9a-zA-Z\u00C0-\u00FF_]{2,}", (text or "").lower())
    if not tokens:
        tokens = [(text or "empty").strip().lower() or "empty"]

    bucket = [0.0] * dim
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if (digest[4] % 2 == 0) else -1.0
        bucket[idx] += sign
        # Bigram-like secondary projection for better lexical overlap sensitivity
        idx2 = int.from_bytes(digest[5:9], "big") % dim
        bucket[idx2] += 0.5 * sign
    return _normalize_vector(bucket)


@dataclass(frozen=True, slots=True)
class SemanticHit:
    memory_id: int
    user_id: str
    content: str
    similarity: float
    created_at: str


class SemanticMemoryStore:
    """Armazena e consulta vetores consolidados da memória MNEMOS em SQLite."""

    def __init__(self, db_path: str | Path = ":memory:", *, dim: int = DEFAULT_VECTOR_DIM) -> None:
        self.dim = max(8, int(dim))
        raw_path = str(db_path).strip() or ":memory:"
        self._is_in_memory = raw_path == ":memory:"
        if self._is_in_memory:
            self.db_path = ":memory:"
            self._shared_conn: sqlite3.Connection | None = sqlite3.connect(":memory:")
            self._shared_conn.row_factory = sqlite3.Row
        else:
            path_obj = Path(raw_path).expanduser()
            if path_obj.parent and str(path_obj.parent) not in {"", "."}:
                path_obj.parent.mkdir(parents=True, exist_ok=True)
            self.db_path = str(path_obj)
            self._shared_conn = None
        self._init_db()

    def close(self) -> None:
        """Fecha a conexão compartilhada em memória, quando ativa."""
        if self._shared_conn is not None:
            self._shared_conn.close()
            self._shared_conn = None

    def _connect(self) -> sqlite3.Connection:
        if self._shared_conn is not None:
            return self._shared_conn
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        ddl = """
        CREATE TABLE IF NOT EXISTS semantic_vectors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_memory_id INTEGER NOT NULL,
            user_id TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            content TEXT NOT NULL,
            vector_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(user_id, content_hash)
        );
        CREATE INDEX IF NOT EXISTS idx_semantic_vectors_user
            ON semantic_vectors(user_id);
        """
        if self._shared_conn is not None:
            self._shared_conn.executescript(ddl)
            self._shared_conn.commit()
        else:
            with closing(self._connect()) as conn:
                conn.executescript(ddl)
                conn.commit()

    def upsert(self, *, user_id: str, source_memory_id: int, content: str) -> bool:
        """Vetoriza e grava um registro evitando duplicação pelo hash do conteúdo."""
        clean = (content or "").strip()
        if not clean:
            return False
        content_hash = hashlib.sha256(clean.encode("utf-8")).hexdigest()
        vector = _encode_text_offline(clean, dim=self.dim)
        now = datetime.now(timezone.utc).isoformat()

        sql = """
        INSERT OR IGNORE INTO semantic_vectors
            (source_memory_id, user_id, content_hash, content, vector_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """
        params = (source_memory_id, user_id, content_hash, clean, json.dumps(vector), now)

        if self._shared_conn is not None:
            cur = self._shared_conn.execute(sql, params)
            self._shared_conn.commit()
            return cur.rowcount > 0

        with closing(self._connect()) as conn:
            cur = conn.execute(sql, params)
            conn.commit()
            return cur.rowcount > 0

    def consolidate_from_memory(
        self,
        memory: ZiosMemory,
        *,
        limit: int = 200,
        user_id: str | None = None,
    ) -> int:
        """Consolida registros episódicos de um `ZiosMemory` respeitando isolamento por `user_id`."""
        target_user = (user_id or memory.user_id).strip() or memory.user_id
        recent_rows = memory.list_recent(limit=limit, user_id=target_user)
        inserted = 0
        for row in recent_rows:
            mem_id = int(row.get("id", 0))
            row_user_id = str(row.get("user_id") or target_user)
            combined = f"{row.get('input_data', '')} | {row.get('output_data', '')}".strip(" |")
            if self.upsert(user_id=row_user_id, source_memory_id=mem_id, content=combined):
                inserted += 1
        return inserted

    def semantic_search(self, user_id: str, query: str, *, top_k: int = 5) -> list[SemanticHit]:
        """Busca memórias consolidadas ordenadas por similaridade de cosseno."""
        query_vec = _encode_text_offline(query, dim=self.dim)
        sql = """
        SELECT source_memory_id, user_id, content, vector_json, created_at
        FROM semantic_vectors
        WHERE user_id = ?
        """
        if self._shared_conn is not None:
            rows = self._shared_conn.execute(sql, (user_id,)).fetchall()
        else:
            with closing(self._connect()) as conn:
                rows = conn.execute(sql, (user_id,)).fetchall()

        scored: list[SemanticHit] = []
        for row in rows:
            stored_vec = json.loads(row["vector_json"])
            sim = _cosine_similarity(query_vec, stored_vec)
            scored.append(
                SemanticHit(
                    memory_id=int(row["source_memory_id"]),
                    user_id=str(row["user_id"]),
                    content=str(row["content"]),
                    similarity=sim,
                    created_at=str(row["created_at"]),
                )
            )
        scored.sort(key=lambda item: item.similarity, reverse=True)
        return scored[: max(1, int(top_k))]


def consolidate_semantic_memory(
    user_id: str,
    *,
    memory: ZiosMemory | None = None,
    vector_store: SemanticMemoryStore | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Consolida a memória episódica de `user_id` em vetores semânticos MNEMOS."""
    mem = memory or ZiosMemory(user_id=user_id, db_path=db_path)
    store = vector_store or SemanticMemoryStore(db_path=db_path or ":memory:")
    consolidated_count = store.consolidate_from_memory(mem, user_id=user_id)
    return {
        "user_id": user_id,
        "consolidated_count": consolidated_count,
        "vector_dim": store.dim,
    }
