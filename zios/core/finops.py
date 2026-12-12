"""CHRONOS FinOps: contabilidade de tokens, custos LLM e alertas de orçamento por tenant."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mercurio.bus import MercurioEventBus, PentaEvent

# Preço de referência em USD por 1 milhão de tokens (input, output)
MODEL_PRICING_PER_1M_USD: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.0-flash": (0.10, 0.40),
}
DEFAULT_PRICING_PER_1M_USD: tuple[float, float] = (0.30, 1.20)


def estimate_cost_usd(model: str, tokens_in: int, tokens_out: int) -> float:
    """Calcula custo estimado em USD para um par de tokens de entrada/saída."""
    in_price, out_price = MODEL_PRICING_PER_1M_USD.get(
        (model or "").strip().lower(),
        DEFAULT_PRICING_PER_1M_USD,
    )
    cost = (max(0, tokens_in) / 1_000_000.0) * in_price + (max(0, tokens_out) / 1_000_000.0) * out_price
    return round(cost, 8)


@dataclass(frozen=True, slots=True)
class FinOpsUsageResult:
    project_id: str
    service_name: str
    model: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    total_project_cost_usd: float
    budget_limit_usd: float | None
    budget_status: str
    alert_event: PentaEvent | None = None


class ChronosFinOpsTracker:
    """Ledger persistente SQLite de consumo LLM com alertas automáticos de orçamento."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        *,
        project_budgets_usd: dict[str, float] | None = None,
        warning_ratio: float = 0.80,
    ) -> None:
        self.project_budgets_usd: dict[str, float] = dict(project_budgets_usd or {})
        self.warning_ratio = max(0.1, min(1.0, float(warning_ratio)))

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

    def _connect(self) -> sqlite3.Connection:
        if self._shared_conn is not None:
            return self._shared_conn
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        ddl = """
        CREATE TABLE IF NOT EXISTS finops_usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id TEXT NOT NULL,
            service_name TEXT NOT NULL,
            model TEXT NOT NULL,
            tokens_in INTEGER NOT NULL,
            tokens_out INTEGER NOT NULL,
            cost_usd REAL NOT NULL,
            latency_ms REAL NOT NULL,
            correlation_id TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_finops_project ON finops_usage(project_id);
        """
        if self._shared_conn is not None:
            self._shared_conn.executescript(ddl)
            self._shared_conn.commit()
        else:
            with closing(self._connect()) as conn:
                conn.executescript(ddl)
                conn.commit()

    def set_budget(self, project_id: str, limit_usd: float) -> None:
        self.project_budgets_usd[project_id] = max(0.000001, float(limit_usd))

    def _project_total(self, project_id: str) -> float:
        sql = "SELECT COALESCE(SUM(cost_usd), 0.0) AS total FROM finops_usage WHERE project_id = ?"
        if self._shared_conn is not None:
            row = self._shared_conn.execute(sql, (project_id,)).fetchone()
        else:
            with closing(self._connect()) as conn:
                row = conn.execute(sql, (project_id,)).fetchone()
        return round(float(row["total"] if row else 0.0), 8)

    async def record(
        self,
        *,
        model: str,
        tokens_in: int,
        tokens_out: int,
        project_id: str = "pentaia",
        service_name: str = "zios",
        latency_ms: float = 0.0,
        correlation_id: str = "chronos-finops",
        bus: MercurioEventBus | None = None,
    ) -> FinOpsUsageResult:
        """Grava o uso LLM, recalcula o acumulado do projeto e emite alerta se ultrapassar o limiar."""
        cost = estimate_cost_usd(model, tokens_in, tokens_out)
        now = datetime.now(timezone.utc).isoformat()
        sql = """
        INSERT INTO finops_usage
            (project_id, service_name, model, tokens_in, tokens_out, cost_usd, latency_ms, correlation_id, recorded_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            project_id,
            service_name,
            model,
            max(0, int(tokens_in)),
            max(0, int(tokens_out)),
            cost,
            max(0.0, float(latency_ms)),
            correlation_id,
            now,
        )
        if self._shared_conn is not None:
            self._shared_conn.execute(sql, params)
            self._shared_conn.commit()
        else:
            with closing(self._connect()) as conn:
                conn.execute(sql, params)
                conn.commit()

        total_cost = self._project_total(project_id)
        budget = self.project_budgets_usd.get(project_id)
        status = "ok"
        alert_event: PentaEvent | None = None

        if budget is not None and budget > 0:
            ratio = total_cost / budget
            if ratio >= 1.0:
                status = "exceeded"
            elif ratio >= self.warning_ratio:
                status = "warning"

            if status in {"warning", "exceeded"}:
                corr = correlation_id if len(correlation_id.strip()) >= 8 else "chronos-finops"
                alert_event = PentaEvent(
                    correlation_id=corr,
                    source="zios",
                    target="mercurio",
                    topic="chronos.finops.budget_alert",
                    priority="critical" if status == "exceeded" else "high",
                    project_id=project_id,
                    payload={
                        "service_name": service_name,
                        "model": model,
                        "budget_status": status,
                        "total_cost_usd": total_cost,
                        "budget_limit_usd": budget,
                        "usage_ratio": round(ratio, 4),
                        "summary": f"FinOps budget {status} for {project_id}: {total_cost:.6f}/{budget:.6f} USD",
                    },
                )
                if bus is not None:
                    alert_event = (await bus.publish(alert_event)).event

        return FinOpsUsageResult(
            project_id=project_id,
            service_name=service_name,
            model=model,
            tokens_in=max(0, int(tokens_in)),
            tokens_out=max(0, int(tokens_out)),
            cost_usd=cost,
            total_project_cost_usd=total_cost,
            budget_limit_usd=budget,
            budget_status=status,
            alert_event=alert_event,
        )

    def summary(self, project_id: str | None = None) -> dict[str, Any]:
        """Consolida chamadas, tokens e custo total (global ou por projeto)."""
        if project_id:
            sql = """
            SELECT COUNT(*) AS calls, COALESCE(SUM(tokens_in), 0) AS t_in,
                   COALESCE(SUM(tokens_out), 0) AS t_out, COALESCE(SUM(cost_usd), 0.0) AS cost
            FROM finops_usage WHERE project_id = ?
            """
            params: tuple[Any, ...] = (project_id,)
        else:
            sql = """
            SELECT COUNT(*) AS calls, COALESCE(SUM(tokens_in), 0) AS t_in,
                   COALESCE(SUM(tokens_out), 0) AS t_out, COALESCE(SUM(cost_usd), 0.0) AS cost
            FROM finops_usage
            """
            params = ()

        if self._shared_conn is not None:
            row = self._shared_conn.execute(sql, params).fetchone()
        else:
            with closing(self._connect()) as conn:
                row = conn.execute(sql, params).fetchone()

        return {
            "project_id": project_id or "all",
            "calls": int(row["calls"]),
            "tokens_in": int(row["t_in"]),
            "tokens_out": int(row["t_out"]),
            "total_cost_usd": round(float(row["cost"]), 8),
        }


async def track_llm_finops(
    model: str,
    tokens_in: int,
    tokens_out: int,
    *,
    project_id: str = "pentaia",
    service_name: str = "zios",
    tracker: ChronosFinOpsTracker | None = None,
    bus: MercurioEventBus | None = None,
) -> dict[str, Any]:
    """Atalho assíncrono para contabilizar tokens/custo LLM pelo agente CHRONOS."""
    active_tracker = tracker or ChronosFinOpsTracker(db_path=":memory:")
    res = await active_tracker.record(
        model=model,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        project_id=project_id,
        service_name=service_name,
        bus=bus,
    )
    return {
        "project_id": res.project_id,
        "model": res.model,
        "cost_usd": res.cost_usd,
        "total_project_cost_usd": res.total_project_cost_usd,
        "budget_status": res.budget_status,
    }
