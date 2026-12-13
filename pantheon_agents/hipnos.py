"""HIPNOS — Agente de Sono & Sonho do Pantheon IO.

Executa ciclos de consolidação noturna (ou sob demanda) sobre a malha viva:
1. Consolida memórias episódicas do `ZiosMemory` (MNEMOS) em vetores semânticos
   no `SemanticMemoryStore` via `consolidate_semantic_memory`.
2. Identifica e contabiliza registros duplicados ou ruído de baixo sinal em
   memórias recentes.
3. Recalibra recomendações de autonomia do ZIOS a partir de `approval_stats`
   (`increase_autonomy`, `reduce_autonomy_to_confirmation` ou `maintain_autonomy`).
4. Analisa métricas do `ChronosFinOpsTracker` gerando recomendações acionáveis
   de otimização de custo e volume LLM (ex.: roteamento para `gemini-2.5-flash`
   e ativação de cache semântico local).
5. Sanitiza relatórios via `HeimdallSanitizer`, publica `PantheonEvent` no
   `MercurioEventBus` (`topic="hipnos.sleep.completed"`) e mantém histórico
   circular de ciclos (`recent_cycles()`).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import deque
from datetime import datetime, timezone
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import EventPriority, EventSecurityEnvelope, MercurioEventBus, PantheonEvent
from zios.core.finops import ChronosFinOpsTracker
from zios.core.memory import ZiosMemory
from zios.db.vectors import SemanticMemoryStore

AutonomyAction = Literal[
    "increase_autonomy",
    "reduce_autonomy_to_confirmation",
    "maintain_autonomy",
]

_TRIVIAL_NOISE_TOKENS: frozenset[str] = frozenset(
    {
        "",
        "ok",
        "ack",
        "ping",
        "pong",
        "noop",
        "heartbeat",
        "...",
        "-",
        ".",
    }
)
_WHITESPACE_RE = re.compile(r"\s+")
_ALNUM_RE = re.compile(r"[^\W_]", re.UNICODE)


def _coerce_non_negative_count(value: Any, field_name: str) -> int:
    """Converte contadores de estatísticas de aprovação rejeitando bool/NaN/Inf/lixo."""
    if value is None:
        return 0
    if isinstance(value, bool):
        raise ValueError(f"Campo '{field_name}' não aceita booleano.")
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"Campo '{field_name}' deve ser um número finito.")
        return max(0, int(value))
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, str) and value.strip().lstrip("+-").isdigit():
        return max(0, int(value.strip()))
    raise ValueError(f"Campo '{field_name}' inválido: esperado inteiro não-negativo.")


def _normalize_text(value: Any) -> str:
    """Normaliza texto removendo espaços redundantes para detecção determinística."""
    raw = "" if value is None else str(value)
    return _WHITESPACE_RE.sub(" ", raw.strip().lower())


def _is_low_signal_record(input_norm: str, output_norm: str, min_signal_length: int) -> bool:
    """Detecta registros episódicos vazios, de heartbeat ou de baixíssimo sinal."""
    if not input_norm and not output_norm:
        return True
    if input_norm in _TRIVIAL_NOISE_TOKENS and output_norm in _TRIVIAL_NOISE_TOKENS:
        return True
    combined = f"{input_norm} {output_norm}".strip()
    meaningful_chars = _ALNUM_RE.findall(combined)
    return len(meaningful_chars) < max(1, min_signal_length)


class SleepCycleReport(BaseModel):
    """Relatório estruturado produzido ao final de cada ciclo de sono do HIPNOS."""

    model_config = ConfigDict(extra="forbid")

    cycle_id: str = Field(..., min_length=1)
    started_at: str = Field(..., min_length=1)
    completed_at: str = Field(..., min_length=1)
    memories_consolidated: int = Field(default=0, ge=0)
    duplicates_pruned: int = Field(default=0, ge=0)
    autonomy_adjustments: dict[str, Any] = Field(default_factory=dict)
    finops_recommendations: list[str] = Field(default_factory=list)
    summary: str = Field(..., min_length=1)
    event_published: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serializa o relatório em dicionário JSON-safe."""
        return self.model_dump(mode="json")


@runtime_checkable
class HipnosAgentProtocol(Protocol):
    """Contrato formal do agente HIPNOS (Sono, Memória, Autonomia e FinOps)."""

    async def run_sleep_cycle(
        self,
        *,
        user_id: str = "pantheon-mesh",
        memory: ZiosMemory | None = None,
        vector_store: SemanticMemoryStore | None = None,
        finops: ChronosFinOpsTracker | None = None,
        approval_stats: dict[str, int] | None = None,
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
    ) -> SleepCycleReport: ...

    def recent_cycles(self, limit: int = 20) -> list[SleepCycleReport]: ...


class HipnosSleepAgent:
    """Implementação concreta do agente HIPNOS para consolidação noturna do Pantheon IO."""

    def __init__(
        self,
        *,
        sanitizer: HeimdallSanitizer | None = None,
        max_cycle_history: int = 50,
        high_approval_threshold: float = 0.80,
        high_rejection_threshold: float = 0.30,
        min_decisions_for_recalibration: int = 1,
        finops_cost_threshold_usd: float = 0.01,
        finops_calls_threshold: int = 10,
        finops_tokens_threshold: int = 10_000,
        min_signal_length: int = 4,
    ) -> None:
        self.sanitizer = sanitizer or HeimdallSanitizer()
        self.max_cycle_history = max(1, int(max_cycle_history))
        self.high_approval_threshold = max(0.5, min(1.0, float(high_approval_threshold)))
        self.high_rejection_threshold = max(0.05, min(1.0, float(high_rejection_threshold)))
        self.min_decisions_for_recalibration = max(1, int(min_decisions_for_recalibration))
        self.finops_cost_threshold_usd = max(0.0001, float(finops_cost_threshold_usd))
        self.finops_calls_threshold = max(1, int(finops_calls_threshold))
        self.finops_tokens_threshold = max(100, int(finops_tokens_threshold))
        self.min_signal_length = max(1, int(min_signal_length))
        self._cycles: deque[SleepCycleReport] = deque(maxlen=self.max_cycle_history)

    def detect_memory_redundancy(
        self,
        records: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Analisa memórias recentes identificando duplicatas normalizadas e ruído."""
        seen_hashes: set[str] = set()
        duplicate_ids: list[int] = []
        noise_ids: list[int] = []
        retained_records: list[dict[str, Any]] = []

        for idx, record in enumerate(records):
            raw_id = record.get("id", idx)
            record_id = int(raw_id) if isinstance(raw_id, int) and not isinstance(raw_id, bool) else idx
            input_norm = _normalize_text(record.get("input_data", ""))
            output_norm = _normalize_text(record.get("output_data", ""))

            if _is_low_signal_record(input_norm, output_norm, self.min_signal_length):
                noise_ids.append(record_id)
                continue

            canonical_pair = json.dumps([input_norm, output_norm], ensure_ascii=False)
            fingerprint = hashlib.sha256(canonical_pair.encode("utf-8")).hexdigest()
            if fingerprint in seen_hashes:
                duplicate_ids.append(record_id)
            else:
                seen_hashes.add(fingerprint)
                retained_records.append(record)

        return {
            "total_scanned": len(records),
            "unique_retained": len(retained_records),
            "duplicate_ids": duplicate_ids,
            "noise_ids": noise_ids,
            "duplicates_pruned": len(duplicate_ids) + len(noise_ids),
            "retained_records": retained_records,
        }

    def recalibrate_autonomy(
        self,
        approval_stats: dict[str, int] | None,
    ) -> dict[str, Any]:
        """Recalibra recomendação de autonomia a partir de estatísticas de aprovação/rejeição."""
        stats = approval_stats or {}
        raw_approved = stats.get("approved") if "approved" in stats else stats.get("approvals")
        raw_rejected = stats.get("rejected") if "rejected" in stats else stats.get("rejections")
        approved = _coerce_non_negative_count(raw_approved, "approved")
        rejected = _coerce_non_negative_count(raw_rejected, "rejected")
        total = approved + rejected

        if total < self.min_decisions_for_recalibration or total == 0:
            approval_rate = round(approved / total, 4) if total > 0 else 0.0
            rejection_rate = round(rejected / total, 4) if total > 0 else 0.0
            return {
                "action": "maintain_autonomy",
                "recommendation": "maintain_autonomy",
                "target_mode": "guided_confirmation",
                "approved": approved,
                "rejected": rejected,
                "total_decisions": total,
                "approval_rate": approval_rate,
                "rejection_rate": rejection_rate,
                "autonomy_delta": 0.0,
                "reason": (
                    "Amostra insuficiente de decisões avaliadas; manter política atual "
                    "de confirmação guiada."
                ),
            }

        approval_rate = round(approved / total, 4)
        rejection_rate = round(rejected / total, 4)

        action: AutonomyAction
        if rejection_rate >= self.high_rejection_threshold:
            action = "reduce_autonomy_to_confirmation"
            target_mode = "explicit_confirmation"
            autonomy_delta = -round(min(0.35, rejection_rate * 0.5), 4)
            reason = (
                f"Taxa de rejeição elevada ({rejection_rate:.0%}, {rejected}/{total}); "
                "reduzir autonomia para confirmação explícita antes de executar ações."
            )
        elif approval_rate >= self.high_approval_threshold:
            action = "increase_autonomy"
            target_mode = "proactive_autonomous"
            autonomy_delta = round(min(0.25, max(0.05, (approval_rate - 0.5) * 0.5)), 4)
            reason = (
                f"Taxa de aprovação consistente ({approval_rate:.0%}, {approved}/{total}); "
                "recomendado ampliar autonomia observável do ZIOS."
            )
        else:
            action = "maintain_autonomy"
            target_mode = "balanced_confirmation"
            autonomy_delta = 0.0
            reason = (
                f"Sinais mistos ({approval_rate:.0%} aprovações, {rejection_rate:.0%} rejeições); "
                "manter nível atual de autonomia com supervisão."
            )

        return {
            "action": action,
            "recommendation": action,
            "target_mode": target_mode,
            "approved": approved,
            "rejected": rejected,
            "total_decisions": total,
            "approval_rate": approval_rate,
            "rejection_rate": rejection_rate,
            "autonomy_delta": autonomy_delta,
            "reason": reason,
        }

    def analyze_finops(
        self,
        finops: ChronosFinOpsTracker | None,
        *,
        project_id: str = "pantheon-io",
    ) -> list[str]:
        """Analisa telemetria do `ChronosFinOpsTracker` e gera recomendações acionáveis."""
        if finops is None:
            return [
                "Nenhum tracker CHRONOS FinOps conectado neste ciclo; mantenha roteamento "
                "padrão em gemini-2.5-flash e habilite contabilidade de tokens por projeto."
            ]

        summary = finops.summary(project_id=project_id)

        calls = int(summary.get("calls", 0))
        tokens_in = int(summary.get("tokens_in", 0))
        tokens_out = int(summary.get("tokens_out", 0))
        total_tokens = tokens_in + tokens_out
        total_cost = float(summary.get("total_cost_usd", 0.0))
        avg_cost_per_call = (total_cost / calls) if calls > 0 else 0.0
        budget_limit = finops.project_budgets_usd.get(project_id)

        recommendations: list[str] = []

        if budget_limit is not None and budget_limit > 0:
            usage_ratio = total_cost / budget_limit
            if usage_ratio >= 1.0:
                recommendations.append(
                    f"Orçamento FinOps excedido ({total_cost:.6f}/{budget_limit:.6f} USD): "
                    "force downgrade imediato de tarefas rotineiras para gemini-2.5-flash e "
                    "bloqueie chamadas redundantes via cache local."
                )
            elif usage_ratio >= finops.warning_ratio:
                recommendations.append(
                    f"Consumo FinOps próximo do teto ({usage_ratio:.0%} do orçamento): "
                    "priorize roteamento de consultas simples para gemini-2.5-flash."
                )

        if total_cost >= self.finops_cost_threshold_usd or avg_cost_per_call >= 0.002:
            recommendations.append(
                f"Custo acumulado elevado (${total_cost:.6f} USD em {calls} chamadas): "
                "roteie consultas simples e classificações para gemini-2.5-flash em vez "
                "de modelos premium."
            )

        if calls >= self.finops_calls_threshold:
            recommendations.append(
                f"Alto volume de chamadas LLM ({calls} requisições): ative cache local "
                "semântico (MNEMOS) para responder consultas recorrentes sem custo extra."
            )

        if total_tokens >= self.finops_tokens_threshold:
            recommendations.append(
                f"Volume alto de tokens ({total_tokens} tokens totais): aplique compactação "
                "de contexto com busca vetorial top_k=3 antes de invocar o LLM."
            )

        if calls > 0 and tokens_out > max(2000, tokens_in * 2):
            recommendations.append(
                "Proporção elevada de tokens de saída: defina limite de max_output_tokens "
                "para respostas de triagem e resumo."
            )

        if not recommendations:
            if calls == 0:
                recommendations.append(
                    "Sem chamadas LLM registradas no período; mantenha roteamento econômico "
                    "em gemini-2.5-flash."
                )
            else:
                recommendations.append(
                    f"Consumo FinOps saudável ({calls} chamadas, ${total_cost:.6f} USD); "
                    "mantenha roteamento padrão em gemini-2.5-flash."
                )

        return recommendations

    async def run_sleep_cycle(
        self,
        *,
        user_id: str = "pantheon-mesh",
        memory: ZiosMemory | None = None,
        vector_store: SemanticMemoryStore | None = None,
        finops: ChronosFinOpsTracker | None = None,
        approval_stats: dict[str, int] | None = None,
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
    ) -> SleepCycleReport:
        """Executa um ciclo completo de sono com isolamento multi-tenant, poda pré-vetorização e FinOps."""
        raw_user_id = (user_id or "pantheon-mesh").strip() if isinstance(user_id, str) else "pantheon-mesh"
        raw_project_id = (project_id or "pantheon-io").strip() if isinstance(project_id, str) else "pantheon-io"
        if self.sanitizer.detect_threats(raw_user_id, path="user_id"):
            raise ValueError("user_id contém padrão bloqueado pelo Heimdall.")
        if self.sanitizer.detect_threats(raw_project_id, path="project_id"):
            raise ValueError("project_id contém padrão bloqueado pelo Heimdall.")

        clean_user_id, user_pii_findings = self.sanitizer.sanitize_text(raw_user_id or "pantheon-mesh")
        clean_project_id, project_pii_findings = self.sanitizer.sanitize_text(raw_project_id or "pantheon-io")
        clean_user_id = clean_user_id.strip() or "pantheon-mesh"
        clean_project_id = clean_project_id.strip() or "pantheon-io"
        pre_sanitized_fields: list[str] = []
        if user_pii_findings:
            pre_sanitized_fields.append("user_id")
        if project_pii_findings:
            pre_sanitized_fields.append("project_id")

        cycle_id = f"hipnos-{uuid4().hex[:12]}"
        started_at = datetime.now(timezone.utc).isoformat()

        owns_memory = memory is None
        owns_vector_store = vector_store is None
        active_memory = memory if memory is not None else ZiosMemory(user_id=clean_user_id, db_path=":memory:")
        active_vector_store = vector_store if vector_store is not None else SemanticMemoryStore(db_path=":memory:")

        try:
            # 1. Busca estritamente isolada por `clean_user_id` (sem vazamento cross-tenant)
            recent_records = active_memory.list_recent(limit=200, user_id=clean_user_id)

            # 2. Detecção de redundância e ruído ANTES de vetorizar no SemanticMemoryStore
            redundancy = self.detect_memory_redundancy(recent_records)
            duplicates_pruned = int(redundancy["duplicates_pruned"])
            retained_records: list[dict[str, Any]] = redundancy["retained_records"]

            # 3. Consolidação semântica apenas dos registros retidos (sem poluir vetores com ruído/duplicatas)
            memories_consolidated = 0
            for row in retained_records:
                mem_id = int(row.get("id", 0))
                combined = f"{row.get('input_data', '')} | {row.get('output_data', '')}".strip(" |")
                if active_vector_store.upsert(
                    user_id=clean_user_id,
                    source_memory_id=mem_id,
                    content=combined,
                ):
                    memories_consolidated += 1

            # 4. Recalibração de autonomia com base em aprovações/rejeições
            autonomy_adjustments = self.recalibrate_autonomy(approval_stats)

            # 5. Otimização FinOps estritamente isolada por `clean_project_id`
            finops_recommendations = self.analyze_finops(finops, project_id=clean_project_id)

            raw_summary = (
                f"Ciclo {cycle_id} concluído para {clean_user_id} ({clean_project_id}): "
                f"{memories_consolidated} memórias consolidadas, "
                f"{duplicates_pruned} duplicatas/ruídos detectados, "
                f"autonomia={autonomy_adjustments['action']}, "
                f"{len(finops_recommendations)} recomendação(ões) FinOps."
            )
            sanitized_summary, _ = self.sanitizer.sanitize_text(raw_summary)
            completed_at = datetime.now(timezone.utc).isoformat()

            report = SleepCycleReport(
                cycle_id=cycle_id,
                started_at=started_at,
                completed_at=completed_at,
                memories_consolidated=memories_consolidated,
                duplicates_pruned=duplicates_pruned,
                autonomy_adjustments=autonomy_adjustments,
                finops_recommendations=finops_recommendations,
                summary=sanitized_summary,
                event_published=False,
            )

            # 6. Publicação do evento no barramento Mercúrio sob gate Heimdall
            if bus is not None:
                priority: EventPriority = (
                    "high"
                    if autonomy_adjustments["action"] == "reduce_autonomy_to_confirmation"
                    else "normal"
                )
                event = PantheonEvent(
                    source="hipnos",
                    target="mercurio",
                    topic="hipnos.sleep.completed",
                    priority=priority,
                    project_id=clean_project_id,
                    payload={
                        "cycle_id": report.cycle_id,
                        "user_id": clean_user_id,
                        "started_at": report.started_at,
                        "completed_at": report.completed_at,
                        "memories_consolidated": report.memories_consolidated,
                        "duplicates_pruned": report.duplicates_pruned,
                        "autonomy_adjustments": report.autonomy_adjustments,
                        "finops_recommendations": report.finops_recommendations,
                        "summary": report.summary,
                    },
                    metadata={
                        "agent": "hipnos",
                        "phase": "sleep_consolidation",
                        "records_scanned": redundancy["total_scanned"],
                        "unique_retained": redundancy["unique_retained"],
                    },
                    security=EventSecurityEnvelope(
                        pii_redacted=bool(pre_sanitized_fields),
                        sanitized_fields=pre_sanitized_fields,
                    ),
                )
                publish_result = await bus.publish(event)
                report.event_published = bool(
                    publish_result.accepted and not publish_result.blocked
                )

            self._cycles.append(report)
            return report
        finally:
            if owns_vector_store:
                active_vector_store.close()
            if owns_memory and hasattr(active_memory, "_shared_conn") and active_memory._shared_conn is not None:
                active_memory._shared_conn.close()
                active_memory._shared_conn = None

    def recent_cycles(self, limit: int = 20) -> list[SleepCycleReport]:
        """Retorna os ciclos de sono mais recentes mantidos no histórico circular."""
        if limit is None or isinstance(limit, bool):
            return []
        safe_limit = int(limit)
        if safe_limit <= 0:
            return []
        return list(self._cycles)[-safe_limit:]


__all__ = [
    "AutonomyAction",
    "HipnosAgentProtocol",
    "HipnosSleepAgent",
    "SleepCycleReport",
]
