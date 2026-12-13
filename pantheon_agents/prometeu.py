"""PROMETEU — Agente de Simulação de Futuros & Análise What-If do Pantheon IO.

"Aquele que vê antes" (arquétipo Doutor Estranho): motor determinístico de
simulação *What-If* e planejamento de cenários antes da execução de decisões
críticas no Pantheon IO.

Principais capacidades:
1. Simula quatro futuros determinísticos por opção candidata (`optimistic`,
   `nominal`, `stress` e `degraded`), projetando latência, custo FinOps
   (via `zios.core.finops.estimate_cost_usd`), taxa de sucesso e risco.
2. Calcula `composite_risk_score` (0..100) e `utility_score` (0..100),
   penalizando opções irreversíveis, com `risk_level="high"`, acima de
   `budget_usd` ou acima de `latency_slo_ms` proporcionalmente a `risk_aversion`.
3. Bloqueia ameaças Zero-Trust (SQLi/NoSQLi/path traversal) via
   `HeimdallSanitizer.detect_threats` e redige PII/LGPD antes de retornar o
   relatório ou publicar no barramento.
4. Publica o evento `prometeu.foresight.evaluated` (`source="prometeu"`) no
   `MercurioEventBus` com propagação de `correlation_id` e mantém histórico
   circular de simulações (`recent_simulations()`).
"""

from __future__ import annotations

import math
import re
from collections import deque
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import (
    EventPriority,
    EventSecurityEnvelope,
    MercurioEventBus,
    PantheonEvent,
)
from zios.core.finops import estimate_cost_usd

RiskLevel = Literal["low", "medium", "high"]
ScenarioLabel = Literal["optimistic", "nominal", "stress", "degraded"]

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_STRICT_IDENTIFIER_CTL_RE = re.compile(r"[\x00-\x1f\x7f]")
_CORRELATION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")
_NOSQL_STR_RE = re.compile(
    r"""(?i)(?:["']?\$(?:where|ne|gte?|lte?|regex|expr|function)["']?\s*:|\$(?:where|ne|gte?|lte?|regex|expr|function)\b)"""
)
_BUDGET_WARNING_RATIO = 0.80


class SecurityBlockedError(ValueError):
    """Erro lançado quando uma entrada é bloqueada pelo gate Zero-Trust Heimdall."""


@dataclass(frozen=True, slots=True)
class _ScenarioProfile:
    label: ScenarioLabel
    weight: float
    latency_multiplier: float
    token_multiplier: float
    failure_multiplier: float
    risk_offset: float


_SCENARIO_PROFILES: tuple[_ScenarioProfile, ...] = (
    _ScenarioProfile(
        label="optimistic",
        weight=0.20,
        latency_multiplier=0.75,
        token_multiplier=0.85,
        failure_multiplier=0.55,
        risk_offset=-6.0,
    ),
    _ScenarioProfile(
        label="nominal",
        weight=0.45,
        latency_multiplier=1.00,
        token_multiplier=1.00,
        failure_multiplier=1.00,
        risk_offset=0.0,
    ),
    _ScenarioProfile(
        label="stress",
        weight=0.25,
        latency_multiplier=1.65,
        token_multiplier=1.35,
        failure_multiplier=1.60,
        risk_offset=10.0,
    ),
    _ScenarioProfile(
        label="degraded",
        weight=0.10,
        latency_multiplier=2.40,
        token_multiplier=1.60,
        failure_multiplier=2.25,
        risk_offset=18.0,
    ),
)

_RISK_LEVEL_BASE_SCORE: dict[RiskLevel, float] = {
    "low": 5.0,
    "medium": 15.0,
    "high": 30.0,
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _reject_bool_number(value: Any, field_name: str) -> Any:
    if isinstance(value, bool):
        raise ValueError(f"Campo '{field_name}' não aceita valores booleanos.")
    return value


def _validate_clean_text(
    value: Any,
    field_name: str,
    *,
    allow_empty: bool = False,
    max_length: int = 2000,
    forbid_newlines: bool = False,
) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Campo '{field_name}' deve ser uma string.")
    ctl_pattern = _STRICT_IDENTIFIER_CTL_RE if forbid_newlines else _CONTROL_CHAR_RE
    if ctl_pattern.search(value):
        raise ValueError(f"Campo '{field_name}' contém caracteres de controle não permitidos.")
    cleaned = value.strip()
    if not allow_empty and not cleaned:
        raise ValueError(f"Campo '{field_name}' não pode ser vazio.")
    if len(cleaned) > max_length:
        raise ValueError(f"Campo '{field_name}' excede o limite de {max_length} caracteres.")
    return cleaned


def _validate_finite_float(
    value: Any,
    field_name: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
    strictly_positive: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Campo '{field_name}' deve ser um número finito.")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"Campo '{field_name}' deve ser um número finito (sem NaN ou Inf).")
    if strictly_positive and num <= 0.0:
        raise ValueError(f"Campo '{field_name}' deve ser estritamente maior que zero.")
    if min_value is not None and num < min_value:
        raise ValueError(f"Campo '{field_name}' deve ser >= {min_value}.")
    if max_value is not None and num > max_value:
        raise ValueError(f"Campo '{field_name}' deve ser <= {max_value}.")
    return num


class ScenarioOption(BaseModel):
    """Opção candidata de decisão submetida à simulação *What-If* do PROMETEU."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    option_id: str = Field(..., min_length=1, max_length=128)
    name: str = Field(..., min_length=1, max_length=256)
    description: str = Field(..., max_length=2000)
    estimated_latency_ms: float = Field(..., ge=0.0, le=86_400_000.0)
    failure_probability: float = Field(..., ge=0.0, le=1.0)
    impact_score: float = Field(..., ge=0.0, le=100.0)
    llm_model: str = Field(default="gemini-2.5-flash", min_length=1, max_length=128)
    estimated_tokens_in: int = Field(default=0, ge=0, le=1_000_000_000)
    estimated_tokens_out: int = Field(default=0, ge=0, le=1_000_000_000)
    risk_level: RiskLevel = "medium"
    reversible: bool = True

    @field_validator("option_id", "llm_model", mode="before")
    @classmethod
    def _validate_identifier_strings(cls, value: Any, info: Any) -> str:
        return _validate_clean_text(
            value,
            str(info.field_name),
            allow_empty=False,
            max_length=128,
            forbid_newlines=True,
        )

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name_string(cls, value: Any) -> str:
        return _validate_clean_text(value, "name", allow_empty=False, max_length=256)

    @field_validator("description", mode="before")
    @classmethod
    def _validate_description(cls, value: Any) -> str:
        return _validate_clean_text(value, "description", allow_empty=True, max_length=2000)

    @field_validator(
        "estimated_latency_ms",
        "failure_probability",
        "impact_score",
        "estimated_tokens_in",
        "estimated_tokens_out",
        mode="before",
    )
    @classmethod
    def _validate_non_bool_numbers(cls, value: Any, info: Any) -> Any:
        return _reject_bool_number(value, str(info.field_name))


class SimulatedOutcome(BaseModel):
    """Projeção determinística de uma opção em um futuro específico."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    scenario_label: ScenarioLabel
    projected_latency_ms: float = Field(..., ge=0.0)
    projected_cost_usd: float = Field(..., ge=0.0)
    success_probability: float = Field(..., ge=0.0, le=1.0)
    risk_score: float = Field(..., ge=0.0, le=100.0)


class OptionEvaluation(BaseModel):
    """Avaliação consolidada de uma opção através de todos os futuros simulados."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    option_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    expected_cost_usd: float = Field(..., ge=0.0)
    expected_latency_ms: float = Field(..., ge=0.0)
    composite_risk_score: float = Field(..., ge=0.0, le=100.0)
    utility_score: float = Field(..., ge=0.0, le=100.0)
    recommended: bool
    outcomes: list[SimulatedOutcome] = Field(default_factory=list)
    rationale: str = Field(..., min_length=1)


class ForesightReport(BaseModel):
    """Relatório completo de previsão estratégica emitido pelo agente PROMETEU."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    simulation_id: str = Field(..., min_length=1)
    goal: str = Field(..., min_length=1)
    project_id: str = Field(..., min_length=1)
    correlation_id: str = Field(..., min_length=8)
    best_option_id: str = Field(..., min_length=1)
    best_option_name: str = Field(..., min_length=1)
    evaluations: list[OptionEvaluation] = Field(default_factory=list)
    summary: str = Field(..., min_length=1)
    budget_usd: float | None = None
    budget_warning: bool = False
    event_published: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serializa o relatório em dicionário JSON-safe."""
        return self.model_dump(mode="json")


@runtime_checkable
class PrometeuAgentProtocol(Protocol):
    """Contrato formal do agente PROMETEU (Simulação de Futuros & Análise What-If)."""

    async def simulate(
        self,
        goal: str,
        options: list[ScenarioOption],
        *,
        budget_usd: float | None = None,
        latency_slo_ms: float | None = None,
        risk_aversion: float = 0.5,
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
        correlation_id: str | None = None,
    ) -> ForesightReport: ...

    def recent_simulations(self, limit: int = 20) -> list[ForesightReport]: ...


class PrometeuForesightAgent:
    """Implementação determinística do agente PROMETEU para análise What-If no Pantheon IO."""

    def __init__(
        self,
        *,
        sanitizer: HeimdallSanitizer | None = None,
        max_history: int = 100,
    ) -> None:
        if isinstance(max_history, bool) or not isinstance(max_history, int) or max_history < 1:
            raise ValueError("Parâmetro 'max_history' deve ser um inteiro >= 1.")
        self.sanitizer = sanitizer or HeimdallSanitizer()
        self.max_history = max_history
        self._history: deque[ForesightReport] = deque(maxlen=self.max_history)

    def _detect_string_threats(self, value: str, *, path: str) -> list[str]:
        threats = list(self.sanitizer.detect_threats(value, path=path))
        if _NOSQL_STR_RE.search(value):
            threats.append(f"nosql_injection:{path}")
        return threats

    def _check_threats_and_sanitize(
        self,
        *,
        goal: str,
        options: list[ScenarioOption],
        project_id: str,
        correlation_id: str,
    ) -> tuple[str, str, str, list[tuple[ScenarioOption, str, str, str, str]], list[str]]:
        """Bloqueia ameaças Heimdall (SQLi/NoSQLi/traversal) e redige PII/LGPD de todos os campos."""
        threats: list[str] = []
        threats.extend(self._detect_string_threats(goal, path="goal"))
        threats.extend(self._detect_string_threats(project_id, path="project_id"))
        threats.extend(self._detect_string_threats(correlation_id, path="correlation_id"))

        for idx, opt in enumerate(options):
            threats.extend(self._detect_string_threats(opt.option_id, path=f"options[{idx}].option_id"))
            threats.extend(self._detect_string_threats(opt.name, path=f"options[{idx}].name"))
            threats.extend(
                self._detect_string_threats(opt.description, path=f"options[{idx}].description")
            )
            threats.extend(self._detect_string_threats(opt.llm_model, path=f"options[{idx}].llm_model"))

        if threats:
            raise SecurityBlockedError(
                f"Entrada bloqueada pelo Heimdall: {', '.join(threats)}"
            )

        sanitized_fields: list[str] = []

        clean_goal, goal_pii = self.sanitizer.sanitize_text(goal)
        if goal_pii:
            sanitized_fields.append("goal")
        clean_goal = clean_goal.strip() or "[REDACTED_GOAL]"

        clean_project_id, project_pii = self.sanitizer.sanitize_text(project_id)
        if project_pii:
            sanitized_fields.append("project_id")
        clean_project_id = clean_project_id.strip() or "pantheon-io"

        clean_corr, corr_pii = self.sanitizer.sanitize_text(correlation_id)
        if corr_pii:
            sanitized_fields.append("correlation_id")
        clean_corr = clean_corr.strip()
        if corr_pii or not _CORRELATION_ID_RE.match(clean_corr):
            clean_corr = f"prometeu-{uuid4().hex[:12]}"

        sanitized_options: list[tuple[ScenarioOption, str, str, str, str]] = []
        for idx, opt in enumerate(options):
            clean_opt_id, id_pii = self.sanitizer.sanitize_text(opt.option_id)
            if id_pii:
                sanitized_fields.append(f"options[{idx}].option_id")
            clean_opt_id = clean_opt_id.strip() or f"option-{idx + 1}"

            clean_name, name_pii = self.sanitizer.sanitize_text(opt.name)
            if name_pii:
                sanitized_fields.append(f"options[{idx}].name")
            clean_name = clean_name.strip() or f"Opção {idx + 1}"

            clean_desc, desc_pii = self.sanitizer.sanitize_text(opt.description)
            if desc_pii:
                sanitized_fields.append(f"options[{idx}].description")

            clean_model, model_pii = self.sanitizer.sanitize_text(opt.llm_model)
            if model_pii:
                sanitized_fields.append(f"options[{idx}].llm_model")
            clean_model = clean_model.strip() or "gemini-2.5-flash"

            sanitized_options.append((opt, clean_opt_id, clean_name, clean_desc.strip(), clean_model))

        return clean_goal, clean_project_id, clean_corr, sanitized_options, sorted(set(sanitized_fields))

    def _evaluate_option(
        self,
        option: ScenarioOption,
        *,
        clean_option_id: str,
        clean_name: str,
        clean_model: str,
        budget_usd: float | None,
        latency_slo_ms: float | None,
        risk_aversion: float,
    ) -> tuple[OptionEvaluation, float]:
        """Simula os 4 cenários de uma opção e computa risco composto, utilidade e justificativa."""
        outcomes: list[SimulatedOutcome] = []
        expected_cost = 0.0
        expected_latency = 0.0
        expected_success = 0.0
        weighted_risk = 0.0

        base_risk_level_score = _RISK_LEVEL_BASE_SCORE[option.risk_level]
        irreversible_outcome_risk = 0.0 if option.reversible else 18.0

        for profile in _SCENARIO_PROFILES:
            proj_latency = round(option.estimated_latency_ms * profile.latency_multiplier, 2)
            proj_tokens_in = int(round(option.estimated_tokens_in * profile.token_multiplier))
            proj_tokens_out = int(round(option.estimated_tokens_out * profile.token_multiplier))
            proj_cost = estimate_cost_usd(clean_model, proj_tokens_in, proj_tokens_out)

            if option.failure_probability >= 1.0:
                eff_failure = 1.0
            else:
                eff_failure = _clamp(option.failure_probability * profile.failure_multiplier, 0.0, 1.0)
            success_prob = round(_clamp(1.0 - eff_failure, 0.0, 1.0), 4)

            budget_outcome_risk = 0.0
            if budget_usd is not None and proj_cost > budget_usd:
                overrun_ratio = (proj_cost - budget_usd) / budget_usd
                budget_outcome_risk = min(45.0, 8.0 + 6.0 * math.log1p(overrun_ratio))

            latency_outcome_risk = 0.0
            if latency_slo_ms is not None and proj_latency > latency_slo_ms:
                slo_overrun_ratio = (proj_latency - latency_slo_ms) / latency_slo_ms
                latency_outcome_risk = min(35.0, 6.0 + 6.0 * math.log1p(slo_overrun_ratio))

            raw_risk = (
                eff_failure * 55.0
                + base_risk_level_score
                + irreversible_outcome_risk
                + budget_outcome_risk
                + latency_outcome_risk
                + profile.risk_offset
            )
            outcome_risk = round(_clamp(raw_risk, 0.0, 100.0), 2)

            outcome = SimulatedOutcome(
                scenario_label=profile.label,
                projected_latency_ms=proj_latency,
                projected_cost_usd=proj_cost,
                success_probability=success_prob,
                risk_score=outcome_risk,
            )
            outcomes.append(outcome)

            expected_cost += profile.weight * proj_cost
            expected_latency += profile.weight * proj_latency
            expected_success += profile.weight * success_prob
            weighted_risk += profile.weight * outcome_risk

        expected_cost_usd = round(expected_cost, 8)
        expected_latency_ms = round(expected_latency, 2)
        degraded_risk = outcomes[-1].risk_score
        composite_risk_score = round(_clamp(0.80 * weighted_risk + 0.20 * degraded_risk, 0.0, 100.0), 2)

        # Valor esperado ponderado pela taxa média de sucesso nos 4 futuros
        expected_value = option.impact_score * expected_success

        # Penalidades proporcionais a `risk_aversion`
        risk_weight = 0.10 + 0.90 * risk_aversion
        irreversible_penalty = 0.0 if option.reversible else (10.0 * risk_aversion)
        high_risk_penalty = 10.0 * risk_aversion if option.risk_level == "high" else 0.0

        budget_penalty = 0.0
        exceeds_budget = False
        if budget_usd is not None and expected_cost_usd > budget_usd:
            exceeds_budget = True
            overrun_ratio = (expected_cost_usd - budget_usd) / budget_usd
            budget_penalty = min(
                55.0,
                (6.0 + 10.0 * risk_aversion) * (0.6 + 0.55 * math.log1p(overrun_ratio)),
            )

        latency_penalty = 0.0
        exceeds_slo = False
        if latency_slo_ms is not None and expected_latency_ms > latency_slo_ms:
            exceeds_slo = True
            slo_overrun_ratio = (expected_latency_ms - latency_slo_ms) / latency_slo_ms
            latency_penalty = min(
                40.0,
                (5.0 + 9.0 * risk_aversion) * (0.6 + 0.55 * math.log1p(slo_overrun_ratio)),
            )

        # Arrasto suave absoluto para diferenciar custo/latência mesmo sem SLO/orçamento explícito
        cost_drag = min(10.0, math.log1p(expected_cost_usd * 100.0) * 2.0)
        latency_drag = min(8.0, math.log1p(expected_latency_ms / 1000.0) * 2.2)

        raw_utility = (
            expected_value
            - (risk_weight * composite_risk_score)
            - irreversible_penalty
            - high_risk_penalty
            - budget_penalty
            - latency_penalty
            - cost_drag
            - latency_drag
        )
        utility_score = round(_clamp(raw_utility, 0.0, 100.0), 2)

        flags: list[str] = []
        if not option.reversible:
            flags.append("ação irreversível")
        if option.risk_level == "high":
            flags.append("nível de risco elevado")
        if exceeds_budget and budget_usd is not None:
            flags.append(f"acima do orçamento de ${budget_usd:.6f} USD")
        if exceeds_slo and latency_slo_ms is not None:
            flags.append(f"acima do SLO de {latency_slo_ms:.1f}ms")

        flags_text = (
            f" Penalidades aplicadas: {', '.join(flags)}."
            if flags
            else " Dentro das restrições operacionais definidas."
        )
        rationale_raw = (
            f"Opção «{clean_name}» ({clean_model}): utilidade {utility_score:.2f}/100, "
            f"risco composto {composite_risk_score:.2f}/100, sucesso esperado {expected_success:.1%}, "
            f"custo esperado ${expected_cost_usd:.6f} USD e latência média {expected_latency_ms:.1f}ms."
            f"{flags_text}"
        )
        rationale, _ = self.sanitizer.sanitize_text(rationale_raw)

        evaluation = OptionEvaluation(
            option_id=clean_option_id,
            name=clean_name,
            expected_cost_usd=expected_cost_usd,
            expected_latency_ms=expected_latency_ms,
            composite_risk_score=composite_risk_score,
            utility_score=utility_score,
            recommended=False,
            outcomes=outcomes,
            rationale=rationale,
        )
        return evaluation, round(raw_utility, 4)

    async def simulate(
        self,
        goal: str,
        options: list[ScenarioOption],
        *,
        budget_usd: float | None = None,
        latency_slo_ms: float | None = None,
        risk_aversion: float = 0.5,
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
        correlation_id: str | None = None,
    ) -> ForesightReport:
        """Executa simulação *What-If* determinística, recomenda o melhor cenário e publica evento."""
        validated_goal = _validate_clean_text(goal, "goal", allow_empty=False, max_length=1000)
        validated_project_id = _validate_clean_text(
            project_id,
            "project_id",
            allow_empty=False,
            max_length=128,
            forbid_newlines=True,
        )
        validated_risk_aversion = _validate_finite_float(
            risk_aversion, "risk_aversion", min_value=0.0, max_value=1.0
        )

        validated_budget: float | None = None
        if budget_usd is not None:
            validated_budget = _validate_finite_float(
                budget_usd, "budget_usd", strictly_positive=True
            )

        validated_slo: float | None = None
        if latency_slo_ms is not None:
            validated_slo = _validate_finite_float(
                latency_slo_ms, "latency_slo_ms", strictly_positive=True
            )

        if correlation_id is None:
            validated_correlation_id = f"prometeu-{uuid4().hex[:12]}"
        else:
            validated_correlation_id = _validate_clean_text(
                correlation_id, "correlation_id", allow_empty=False, max_length=128
            )
            corr_threats = self.sanitizer.detect_threats(
                validated_correlation_id, path="correlation_id"
            )
            if corr_threats:
                raise SecurityBlockedError(
                    f"Entrada bloqueada pelo Heimdall: {', '.join(corr_threats)}"
                )
            if not _CORRELATION_ID_RE.match(validated_correlation_id):
                raise ValueError(
                    "Campo 'correlation_id' inválido: use entre 8 e 128 caracteres [A-Za-z0-9._:-]."
                )

        if not isinstance(options, list) or len(options) == 0:
            raise ValueError("Lista 'options' deve conter ao menos uma ScenarioOption válida.")

        seen_ids: set[str] = set()
        for idx, opt in enumerate(options):
            if not isinstance(opt, ScenarioOption):
                raise ValueError(f"Item options[{idx}] deve ser uma instância de ScenarioOption.")
            if opt.option_id in seen_ids:
                raise ValueError(f"option_id duplicado detectado: '{opt.option_id}'.")
            seen_ids.add(opt.option_id)

        (
            clean_goal,
            clean_project_id,
            clean_correlation_id,
            sanitized_options,
            sanitized_fields,
        ) = self._check_threats_and_sanitize(
            goal=validated_goal,
            options=options,
            project_id=validated_project_id,
            correlation_id=validated_correlation_id,
        )

        # Verifica unicidade também após sanitização de PII (caso algum ID contivesse PII)
        seen_clean_ids: set[str] = set()
        for _, clean_opt_id, _, _, _ in sanitized_options:
            if clean_opt_id in seen_clean_ids:
                raise ValueError(f"option_id duplicado após sanitização: '{clean_opt_id}'.")
            seen_clean_ids.add(clean_opt_id)

        evaluated: list[tuple[OptionEvaluation, float]] = []
        for opt, clean_opt_id, clean_name, _, clean_model in sanitized_options:
            ev, raw_utility = self._evaluate_option(
                opt,
                clean_option_id=clean_opt_id,
                clean_name=clean_name,
                clean_model=clean_model,
                budget_usd=validated_budget,
                latency_slo_ms=validated_slo,
                risk_aversion=validated_risk_aversion,
            )
            evaluated.append((ev, raw_utility))

        evaluated.sort(
            key=lambda pair: (
                -pair[1],
                pair[0].composite_risk_score,
                pair[0].expected_cost_usd,
                pair[0].expected_latency_ms,
                pair[0].option_id,
            )
        )

        ranked_evaluations: list[OptionEvaluation] = []
        for idx, (item, _) in enumerate(evaluated):
            is_best = idx == 0
            prefix = "Recomendada: " if is_best else "Alternativa: "
            ranked_evaluations.append(
                item.model_copy(
                    update={
                        "recommended": is_best,
                        "rationale": f"{prefix}{item.rationale}",
                    }
                )
            )

        best_eval = ranked_evaluations[0]

        budget_warning = False
        if validated_budget is not None:
            budget_warning = best_eval.expected_cost_usd + 1e-12 >= round(
                validated_budget * _BUDGET_WARNING_RATIO, 8
            )

        simulation_id = f"prometeu-{uuid4().hex[:12]}"
        budget_note = ""
        if validated_budget is not None:
            if best_eval.expected_cost_usd > validated_budget:
                budget_note = (
                    f" Alerta FinOps: custo esperado (${best_eval.expected_cost_usd:.6f} USD) "
                    f"excede o orçamento de ${validated_budget:.6f} USD."
                )
            elif budget_warning:
                budget_note = (
                    f" Alerta FinOps: custo esperado (${best_eval.expected_cost_usd:.6f} USD) "
                    f"atingiu >= 80% do orçamento de ${validated_budget:.6f} USD."
                )
            else:
                budget_note = (
                    f" Custo esperado (${best_eval.expected_cost_usd:.6f} USD) "
                    f"dentro do orçamento de ${validated_budget:.6f} USD."
                )

        # Delimitadores neutros «...» evitam falsos positivos SQLi com aspas simples no Mercúrio
        raw_summary = (
            f"Simulação {simulation_id} para «{clean_goal}»: {len(ranked_evaluations)} opção(ões) "
            f"avaliada(s) em {len(_SCENARIO_PROFILES)} futuros (aversão a risco={validated_risk_aversion:.2f}). "
            f"Melhor caminho: «{best_eval.name}» ({best_eval.option_id}) com utilidade "
            f"{best_eval.utility_score:.2f}/100, risco composto {best_eval.composite_risk_score:.2f}/100 "
            f"e latência esperada de {best_eval.expected_latency_ms:.1f}ms.{budget_note}"
        )
        sanitized_summary, summary_pii = self.sanitizer.sanitize_text(raw_summary)
        if summary_pii:
            sanitized_fields = sorted(set(sanitized_fields) | {"summary"})

        event_published = False
        if bus is not None:
            priority: EventPriority = (
                "high"
                if budget_warning or best_eval.composite_risk_score >= 60.0
                else "normal"
            )
            event = PantheonEvent(
                correlation_id=clean_correlation_id,
                source="prometeu",
                target="mercurio",
                topic="prometeu.foresight.evaluated",
                priority=priority,
                project_id=clean_project_id,
                payload={
                    "simulation_id": simulation_id,
                    "goal": clean_goal,
                    "best_option_id": best_eval.option_id,
                    "best_option_name": best_eval.name,
                    "options_evaluated": len(ranked_evaluations),
                    "risk_aversion": validated_risk_aversion,
                    "budget_usd": validated_budget,
                    "budget_warning": budget_warning,
                    "latency_slo_ms": validated_slo,
                    "best_expected_cost_usd": best_eval.expected_cost_usd,
                    "best_expected_latency_ms": best_eval.expected_latency_ms,
                    "best_composite_risk_score": best_eval.composite_risk_score,
                    "best_utility_score": best_eval.utility_score,
                    "summary": sanitized_summary,
                },
                metadata={
                    "agent": "prometeu",
                    "archetype": "doctor_strange",
                    "scenarios_per_option": len(_SCENARIO_PROFILES),
                },
                security=EventSecurityEnvelope(
                    pii_redacted=bool(sanitized_fields),
                    sanitized_fields=sanitized_fields,
                ),
            )
            publish_result = await bus.publish(event)
            event_published = bool(publish_result.accepted and not publish_result.blocked)

        report = ForesightReport(
            simulation_id=simulation_id,
            goal=clean_goal,
            project_id=clean_project_id,
            correlation_id=clean_correlation_id,
            best_option_id=best_eval.option_id,
            best_option_name=best_eval.name,
            evaluations=ranked_evaluations,
            summary=sanitized_summary,
            budget_usd=validated_budget,
            budget_warning=budget_warning,
            event_published=event_published,
        )
        self._history.append(report)
        return report

    def recent_simulations(self, limit: int = 20) -> list[ForesightReport]:
        """Retorna cópias defensivas das simulações mais recentes preservadas no histórico circular."""
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            return []
        return [item.model_copy(deep=True) for item in list(self._history)[-limit:]]


__all__ = [
    "ForesightReport",
    "OptionEvaluation",
    "PrometeuAgentProtocol",
    "PrometeuForesightAgent",
    "RiskLevel",
    "ScenarioLabel",
    "ScenarioOption",
    "SecurityBlockedError",
    "SimulatedOutcome",
]
