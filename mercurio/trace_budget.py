"""TraceBudget & HybridIntentRouter: controle de custo/latência por trace no barramento Mercúrio.

Resolve ~80% das intenções triviais/operacionais no portão determinístico (Python puro,
custo $0) antes de chamar `gemini-2.5-flash` ou `gemini-2.5-pro`. Quando um trace atinge
>= 70% do orçamento de tokens/USD ou do deadline (padrão 3000 ms), faz downgrade automático
`gemini-2.5-pro -> gemini-2.5-flash`; ao atingir 100%, força fallback determinístico.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictInt

ModelTier = Literal["deterministic", "gemini-2.5-flash", "gemini-2.5-pro"]

TRACE_BUDGET_META_KEY = "trace_budget"
DEFAULT_MAX_TOKENS = 8_000
DEFAULT_MAX_USD = 0.05
DEFAULT_DEADLINE_MS = 3_000.0
DEFAULT_DEGRADE_THRESHOLD = 0.70

_ESTIMATED_FLASH_CALL_USD = 0.00055
_ESTIMATED_PRO_CALL_USD = 0.00625

_DETERMINISTIC_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("health_or_status", re.compile(r"(?i)\b(?:health|status|ping|uptime|latencia|latency|alive)\b")),
    ("greeting_or_tutorial", re.compile(r"(?i)^\s*(?:oi|ol[aá]|bom dia|boa tarde|boa noite|ajuda|help|tutorial|como usar)\b")),
    ("structured_format", re.compile(r"(?i)\b(?:formatar json|validar schema|converter csv|normalizar slug|extrair cpf|hash sha256)\b")),
    ("alert_triage_routing", re.compile(r"(?i)\b(?:outage|alert|alerta|incidente|webhook|notifica[cç][aã]o|metric|m[eé]trica|cpu|ram|disco)\b")),
    ("crud_or_lookup", re.compile(r"(?i)\b(?:buscar|listar|consultar|historico|hist[oó]rico|saldo|nota|turma|agendar|lembrete)\b")),
)

_DEEP_REASONING_RE = re.compile(
    r"(?i)\b(?:arquitetura|refatorar|diagnosticar causa raiz|plano estrat[eé]gico|auditoria profunda|design doc|simula[cç][aã]o complexa|trade-?off)\b"
)


class TraceBudget(BaseModel):
    """Orçamento de tokens, custo USD e tempo (ms) propagado por `trace_id` no Mercúrio."""

    model_config = ConfigDict(extra="forbid")

    trace_id: str = Field(default_factory=lambda: f"trace-{uuid4().hex[:12]}", min_length=4, max_length=128)
    max_tokens: StrictInt = Field(default=DEFAULT_MAX_TOKENS, ge=0)
    used_tokens: StrictInt = Field(default=0, ge=0)
    max_usd: float = Field(default=DEFAULT_MAX_USD, ge=0.0, allow_inf_nan=False)
    used_usd: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    deadline_ms: float = Field(default=DEFAULT_DEADLINE_MS, gt=0.0, allow_inf_nan=False)
    elapsed_ms: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    degrade_threshold: float = Field(default=DEFAULT_DEGRADE_THRESHOLD, ge=0.1, le=1.0, allow_inf_nan=False)
    downgraded: bool = False
    downgrade_reason: str | None = None

    def token_ratio(self) -> float:
        if self.max_tokens == 0:
            return 1.0 if self.used_tokens > 0 else 0.0
        return self.used_tokens / self.max_tokens

    def usd_ratio(self) -> float:
        if self.max_usd == 0.0:
            return 1.0 if self.used_usd > 0.0 else 0.0
        return self.used_usd / self.max_usd

    def latency_ratio(self) -> float:
        return self.elapsed_ms / self.deadline_ms

    def pressure_ratio(self) -> float:
        return round(max(self.token_ratio(), self.usd_ratio(), self.latency_ratio()), 4)

    def is_under_pressure(self) -> bool:
        return self.pressure_ratio() >= self.degrade_threshold

    def is_exhausted(self) -> bool:
        return self.pressure_ratio() >= 1.0

    def consume(
        self,
        *,
        tokens: int = 0,
        cost_usd: float = 0.0,
        latency_ms: float = 0.0,
    ) -> TraceBudget:
        """Retorna novo `TraceBudget` atualizado com o consumo registrado neste salto."""
        if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0:
            raise ValueError("tokens deve ser um inteiro >= 0.")
        if not math.isfinite(cost_usd) or cost_usd < 0.0:
            raise ValueError("cost_usd deve ser um float finito >= 0.")
        if not math.isfinite(latency_ms) or latency_ms < 0.0:
            raise ValueError("latency_ms deve ser um float finito >= 0.")
        return self.model_copy(
            update={
                "used_tokens": self.used_tokens + tokens,
                "used_usd": round(self.used_usd + cost_usd, 6),
                "elapsed_ms": round(self.elapsed_ms + latency_ms, 3),
            }
        )

    def to_metadata(self) -> dict[str, Any]:
        """Serializa em dict JSON-safe pronto para `PantheonEvent.metadata['trace_budget']`."""
        return self.model_dump(mode="json")

    @classmethod
    def from_metadata(cls, metadata: Mapping[str, Any] | None) -> TraceBudget | None:
        """Extrai `TraceBudget` de `PantheonEvent.metadata`, retornando `None` se ausente/inválido."""
        if not isinstance(metadata, Mapping):
            return None
        raw = metadata.get(TRACE_BUDGET_META_KEY)
        if not isinstance(raw, Mapping):
            return None
        try:
            return cls.model_validate(dict(raw))
        except Exception:
            return None


class HybridRoutingDecision(BaseModel):
    """Decisão auditável do roteamento híbrido (Python puro vs. Flash vs. Pro)."""

    model_config = ConfigDict(extra="forbid")

    selected_tier: ModelTier
    requested_tier: ModelTier
    deterministic_hit: bool
    rule_matched: str | None = None
    degraded: bool = False
    degrade_reason: str | None = None
    budget_pressure_pct: float = Field(..., ge=0.0, allow_inf_nan=False)
    estimated_saved_usd: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    updated_budget: TraceBudget


class HybridIntentRouter:
    """Portão determinístico + corte por orçamento/latência para o TAS e PROMETEU."""

    def __init__(
        self,
        *,
        default_max_tokens: int = DEFAULT_MAX_TOKENS,
        default_max_usd: float = DEFAULT_MAX_USD,
        default_deadline_ms: float = DEFAULT_DEADLINE_MS,
        degrade_threshold: float = DEFAULT_DEGRADE_THRESHOLD,
    ) -> None:
        self.default_max_tokens = default_max_tokens
        self.default_max_usd = default_max_usd
        self.default_deadline_ms = default_deadline_ms
        self.degrade_threshold = degrade_threshold

    def new_budget(self, trace_id: str) -> TraceBudget:
        return TraceBudget(
            trace_id=trace_id,
            max_tokens=self.default_max_tokens,
            max_usd=self.default_max_usd,
            deadline_ms=self.default_deadline_ms,
            degrade_threshold=self.degrade_threshold,
        )

    def match_deterministic_rule(self, text: str) -> str | None:
        clean = (text or "").strip()
        if not clean:
            return "empty_signal_fallback"
        for rule_name, pattern in _DETERMINISTIC_RULES:
            if pattern.search(clean):
                return rule_name
        return None

    def route(
        self,
        text: str,
        *,
        budget: TraceBudget | None = None,
        trace_id: str | None = None,
        complexity_score: float | None = None,
        requires_deep_reasoning: bool = False,
        local_cosine_similarity: float = 0.0,
    ) -> HybridRoutingDecision:
        """Escolhe entre `deterministic`, `gemini-2.5-flash` e `gemini-2.5-pro` respeitando o TraceBudget."""
        active_budget = budget or self.new_budget(trace_id or f"trace-{uuid4().hex[:12]}")
        clean_text = (text or "").strip()

        # 1. Estima complexidade quando não informada
        deep_signal = requires_deep_reasoning or bool(_DEEP_REASONING_RE.search(clean_text))
        if complexity_score is None:
            word_count = len(clean_text.split())
            inferred = 0.85 if deep_signal else min(0.75, 0.20 + word_count * 0.015)
        else:
            inferred = max(0.0, min(1.0, float(complexity_score)))

        # 2. Portão Determinístico (Python puro / regex / cosseno local >= 0.82 -> $0)
        matched_rule = self.match_deterministic_rule(clean_text)
        if local_cosine_similarity >= 0.82 and not deep_signal:
            matched_rule = matched_rule or "local_pgvector_cosine_hit"

        if matched_rule is not None and not deep_signal and inferred < 0.75:
            pressure_pct = round(active_budget.pressure_ratio() * 100.0, 2)
            return HybridRoutingDecision(
                selected_tier="deterministic",
                requested_tier="deterministic",
                deterministic_hit=True,
                rule_matched=matched_rule,
                degraded=False,
                degrade_reason=None,
                budget_pressure_pct=pressure_pct,
                estimated_saved_usd=_ESTIMATED_FLASH_CALL_USD,
                updated_budget=active_budget,
            )

        # 3. Tier desejado por complexidade
        requested_tier: ModelTier = "gemini-2.5-pro" if (deep_signal or inferred >= 0.80) else "gemini-2.5-flash"
        selected_tier: ModelTier = requested_tier
        degraded = False
        degrade_reason: str | None = None
        saved_usd = 0.0

        # 4. Corte automático por orçamento de tokens/USD ou deadline (70% e 100%)
        if active_budget.is_exhausted():
            selected_tier = "deterministic"
            degraded = True
            if active_budget.latency_ratio() >= 1.0:
                degrade_reason = "deadline_exceeded_forced_deterministic"
            else:
                degrade_reason = "token_or_usd_budget_exhausted_forced_deterministic"
            saved_usd = _ESTIMATED_PRO_CALL_USD if requested_tier == "gemini-2.5-pro" else _ESTIMATED_FLASH_CALL_USD
        elif active_budget.is_under_pressure() and requested_tier == "gemini-2.5-pro":
            selected_tier = "gemini-2.5-flash"
            degraded = True
            if active_budget.latency_ratio() >= active_budget.degrade_threshold:
                degrade_reason = "latency_pressure_70pct_downgrade_pro_to_flash"
            else:
                degrade_reason = "budget_pressure_70pct_downgrade_pro_to_flash"
            saved_usd = round(_ESTIMATED_PRO_CALL_USD - _ESTIMATED_FLASH_CALL_USD, 6)

        updated_budget = active_budget.model_copy(
            update={
                "downgraded": active_budget.downgraded or degraded,
                "downgrade_reason": degrade_reason or active_budget.downgrade_reason,
            }
        )
        return HybridRoutingDecision(
            selected_tier=selected_tier,
            requested_tier=requested_tier,
            deterministic_hit=(selected_tier == "deterministic"),
            rule_matched=matched_rule,
            degraded=degraded,
            degrade_reason=degrade_reason,
            budget_pressure_pct=round(updated_budget.pressure_ratio() * 100.0, 2),
            estimated_saved_usd=saved_usd,
            updated_budget=updated_budget,
        )


__all__ = [
    "DEFAULT_DEADLINE_MS",
    "DEFAULT_DEGRADE_THRESHOLD",
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_MAX_USD",
    "HybridIntentRouter",
    "HybridRoutingDecision",
    "ModelTier",
    "TRACE_BUDGET_META_KEY",
    "TraceBudget",
]
