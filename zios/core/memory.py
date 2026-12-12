"""Fundacao MNEMOS: memoria persistente local em SQLite para o ZIOS."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union

DEFAULT_MEMORY_DB_PATH = ".zios_memory.db"
MAX_RECALL_LIMIT = 100
MAX_QUERY_TOKENS = 10


def _escape_like(value: str) -> str:
    """Escapa curingas LIKE do SQLite para uso seguro com ESCAPE '\\'."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _extract_tokens(query: str) -> list[str]:
    """Extrai tokens lexicais unicos da consulta preservando a ordem."""
    normalized = query.strip().lower()
    if not normalized:
        return []
    raw_tokens = re.findall(r"[0-9a-zA-Z\u00C0-\u00FF_]{2,}", normalized)
    if not raw_tokens:
        raw_tokens = [normalized]
    unique_tokens: list[str] = []
    for token in raw_tokens:
        if token not in unique_tokens:
            unique_tokens.append(token)
        if len(unique_tokens) >= MAX_QUERY_TOKENS:
            break
    return unique_tokens


class ZiosMemory:
    """Persistencia local em SQLite (Fundacao MNEMOS) com busca lexical segura."""

    def __init__(
        self,
        user_id: str = "anonymous",
        db_path: Optional[Union[str, Path]] = None,
    ) -> None:
        self.user_id = (user_id or "anonymous").strip() or "anonymous"
        resolved_path = db_path if db_path is not None else os.getenv("ZIOS_MEMORY_DB_PATH")
        raw_path = str(resolved_path).strip() if resolved_path is not None else ""
        if not raw_path:
            raw_path = DEFAULT_MEMORY_DB_PATH

        self._is_in_memory = raw_path == ":memory:"
        if self._is_in_memory:
            self.db_path = ":memory:"
            self._shared_conn: Optional[sqlite3.Connection] = sqlite3.connect(":memory:")
            self._shared_conn.row_factory = sqlite3.Row
        else:
            path_obj = Path(raw_path).expanduser()
            if path_obj.parent and str(path_obj.parent) not in {"", "."}:
                path_obj.parent.mkdir(parents=True, exist_ok=True)
            self.db_path = str(path_obj)
            self._shared_conn = None

        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        if self._shared_conn is not None:
            return self._shared_conn
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        schema_sql = """
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            input_data TEXT NOT NULL,
            output_data TEXT NOT NULL,
            metadata TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_memories_user_created
            ON memories (user_id, created_at DESC, id DESC);
        """
        if self._shared_conn is not None:
            self._shared_conn.executescript(schema_sql)
            self._shared_conn.commit()
            return

        with closing(self._connect()) as conn:
            conn.executescript(schema_sql)
            conn.commit()

    def persist(
        self,
        input_data: Any,
        output_data: Any,
        user_id: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> int:
        """Persiste uma interacao (entrada e saida) no banco SQLite local."""
        target_user = (user_id or self.user_id).strip() or "anonymous"
        input_text = "" if input_data is None else str(input_data)
        output_text = "" if output_data is None else str(output_data)
        metadata_json = (
            json.dumps(metadata, ensure_ascii=False) if metadata is not None else None
        )
        created_at = datetime.now(timezone.utc).isoformat()

        insert_sql = (
            "INSERT INTO memories (user_id, input_data, output_data, metadata, created_at) "
            "VALUES (?, ?, ?, ?, ?)"
        )
        params = (target_user, input_text, output_text, metadata_json, created_at)

        if self._shared_conn is not None:
            cursor = self._shared_conn.execute(insert_sql, params)
            self._shared_conn.commit()
            return int(cursor.lastrowid or 0)

        with closing(self._connect()) as conn:
            cursor = conn.execute(insert_sql, params)
            conn.commit()
            return int(cursor.lastrowid or 0)

    def recall(
        self,
        query: str = "",
        limit: int = 5,
        user_id: Optional[str] = None,
    ) -> list[str]:
        """Recupera memorias relevantes para o usuario via busca lexical parametrizada."""
        try:
            safe_limit = int(limit)
        except (TypeError, ValueError):
            safe_limit = 5

        if safe_limit <= 0:
            return []
        safe_limit = min(safe_limit, MAX_RECALL_LIMIT)

        target_user = (user_id or self.user_id).strip() or "anonymous"
        query_text = "" if query is None else str(query)
        tokens = _extract_tokens(query_text)

        if not tokens:
            select_sql = (
                "SELECT id, input_data, output_data "
                "FROM memories "
                "WHERE user_id = ? "
                "ORDER BY id DESC "
                "LIMIT ?"
            )
            params: list[Any] = [target_user, safe_limit]
            rows = self._fetch_rows(select_sql, params)
            return [self._format_row(row) for row in rows]

        like_clauses: list[str] = []
        params = [target_user]
        for token in tokens:
            escaped = f"%{_escape_like(token)}%"
            like_clauses.append(
                "(LOWER(input_data) LIKE ? ESCAPE '\\' OR LOWER(output_data) LIKE ? ESCAPE '\\')"
            )
            params.extend([escaped, escaped])

        candidate_limit = max(safe_limit * 5, 50)
        select_sql = (
            "SELECT id, input_data, output_data "
            "FROM memories "
            f"WHERE user_id = ? AND ({' OR '.join(like_clauses)}) "
            "ORDER BY id DESC "
            "LIMIT ?"
        )
        params.append(candidate_limit)
        rows = self._fetch_rows(select_sql, params)

        normalized_query = query_text.strip().lower()

        def _score(row: sqlite3.Row) -> tuple[int, int, int]:
            combined = f"{row['input_data']} {row['output_data']}".lower()
            token_hits = sum(1 for tok in tokens if tok in combined)
            exact_hit = 1 if normalized_query and normalized_query in combined else 0
            return (token_hits, exact_hit, int(row["id"]))

        ranked = sorted(rows, key=_score, reverse=True)[:safe_limit]
        return [self._format_row(row) for row in ranked]

    def list_recent(
        self,
        limit: int = 10,
        user_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Lista as memorias mais recentes do usuario em formato estruturado."""
        safe_limit = max(1, min(int(limit), MAX_RECALL_LIMIT))
        target_user = (user_id or self.user_id).strip() or "anonymous"
        rows = self._fetch_rows(
            "SELECT id, user_id, input_data, output_data, metadata, created_at "
            "FROM memories WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            [target_user, safe_limit],
        )
        items: list[dict[str, Any]] = []
        for row in rows:
            meta = None
            if row["metadata"]:
                try:
                    meta = json.loads(row["metadata"])
                except json.JSONDecodeError:
                    meta = None
            items.append(
                {
                    "id": int(row["id"]),
                    "user_id": row["user_id"],
                    "input_data": row["input_data"],
                    "output_data": row["output_data"],
                    "metadata": meta,
                    "created_at": row["created_at"],
                }
            )
        return items

    def clear(self, user_id: Optional[str] = None) -> int:
        """Remove memorias persistidas de um usuario especifico."""
        target_user = (user_id or self.user_id).strip() or "anonymous"
        delete_sql = "DELETE FROM memories WHERE user_id = ?"
        if self._shared_conn is not None:
            cursor = self._shared_conn.execute(delete_sql, (target_user,))
            self._shared_conn.commit()
            return int(cursor.rowcount or 0)

        with closing(self._connect()) as conn:
            cursor = conn.execute(delete_sql, (target_user,))
            conn.commit()
            return int(cursor.rowcount or 0)

    def _fetch_rows(self, sql: str, params: list[Any]) -> list[sqlite3.Row]:
        if self._shared_conn is not None:
            return list(self._shared_conn.execute(sql, params).fetchall())
        with closing(self._connect()) as conn:
            return list(conn.execute(sql, params).fetchall())

    @staticmethod
    def _format_row(row: sqlite3.Row) -> str:
        return f"Usuario: {row['input_data']} | ZIOS: {row['output_data']}"
