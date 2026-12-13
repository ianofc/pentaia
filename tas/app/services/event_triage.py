"""TAS Event Triage: conecta Thalamus, SARA e Accubens ao barramento Mercúrio.

Consome eventos `iris.#` (ou qualquer `PentaEvent` de percepção), executa:
1. Thalamus (`ThalamusFilter`): aplica regras soberanas de bloqueio e contexto.
2. SARA (ativação/atenção): calcula urgência contextual a partir de prioridade,
   tópico e sinais de risco/incidente.
3. Accubens (priorização/recompensa): calcula `impact_score` e define a prioridade
   final do evento `tas.accubens.prioritized` encaminhado ao ZIOS.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from mercurio.bus import EventPriority, MercurioEventBus, PentaEvent
from mercurio.trace_budget import (
    TRACE_BUDGET_META_KEY,
    HybridIntentRouter,
    HybridRoutingDecision,
    TraceBudget,
)
from tas.app.engines.thalamus.filters import ThalamusFilter

_PRIORITY_BASE_URGENCY: dict[str, float] = {
    "low": 0.25,
    "normal": 0.50,
    "high": 0.78,
    "critical": 0.96,
}

_URGENCY_KEYWORDS: tuple[str, ...] = (
    "critical",
    "critico",
    "outage",
    "erro",
    "error",
    "incident",
    "incidente",
    "security",
    "breach",
    "alert",
    "falha",
    "down",
)


@dataclass(slots=True)
class TriageDecision:
    accepted: bool
    reason: str
    urgency: float
    impact_score: float
    priority: EventPriority
    prioritized_event: PentaEvent | None = None
    routing: HybridRoutingDecision | None = None


def _compute_sara_urgency(event: PentaEvent) -> float:
    base = _PRIORITY_BASE_URGENCY.get(event.priority, 0.50)
    searchable = f"{event.topic} {event.payload}".lower()
    hits = sum(1 for kw in _URGENCY_KEYWORDS if kw in searchable)
    boost = min(0.35, hits * 0.12)
    return round(min(1.0, base + boost), 3)


def _compute_accubens_impact(event: PentaEvent, urgency: float) -> tuple[float, EventPriority]:
    weight_bonus = 0.08 if event.payload.get("weight", 0) else 0.0
    user_facing_bonus = 0.06 if event.project_id in {"hemera-os", "lyv", "pentaia"} else 0.03
    impact = round(min(1.0, urgency * 0.85 + weight_bonus + user_facing_bonus), 3)

    if impact >= 0.85:
        priority: EventPriority = "critical"
    elif impact >= 0.68:
        priority = "high"
    elif impact >= 0.40:
        priority = "normal"
    else:
        priority = "low"
    return impact, priority


class TasEventTriageService:
    """Serviço de triagem do TAS plugável diretamente no `MercurioEventBus`."""

    def __init__(
        self,
        *,
        thalamus: ThalamusFilter | None = None,
        default_context: str = "GENERAL",
        user_profile: dict[str, Any] | None = None,
        router: HybridIntentRouter | None = None,
    ) -> None:
        self.thalamus = thalamus or ThalamusFilter()
        self.default_context = default_context
        self.user_profile = user_profile or {}
        self.router = router or HybridIntentRouter()
        self.filtered_events: list[str] = []

    async def triage(
        self,
        event: PentaEvent,
        *,
        bus: MercurioEventBus | None = None,
        context: str | None = None,
        user_profile: dict[str, Any] | None = None,
    ) -> TriageDecision:
        """Executa Thalamus -> SARA -> Accubens sobre um `PentaEvent`."""
        effective_context = context or str(event.metadata.get("context", self.default_context))
        effective_profile = user_profile if user_profile is not None else self.user_profile

        candidate = {
            "id": event.event_id,
            "author_id": event.payload.get("author_id", event.source),
            "tags": list(event.payload.get("tags", [])),
            "safety": event.payload.get("safety", "safe"),
        }
        request_stub = SimpleNamespace(context=effective_context)
        passed = await self.thalamus.apply(request_stub, [candidate], user_profile=effective_profile)

        if not passed:
            self.filtered_events.append(event.event_id)
            return TriageDecision(
                accepted=False,
                reason="filtered_by_thalamus",
                urgency=0.0,
                impact_score=0.0,
                priority="low",
                prioritized_event=None,
            )

        urgency = _compute_sara_urgency(event)
        impact_score, priority = _compute_accubens_impact(event, urgency)
        summary_text = str(
            event.payload.get("summary")
            or event.payload.get("text")
            or event.payload.get("title")
            or event.topic
        )
        incoming_budget = TraceBudget.from_metadata(event.metadata) or self.router.new_budget(
            event.correlation_id
        )
        routing = self.router.route(
            summary_text,
            budget=incoming_budget,
            requires_deep_reasoning=bool(event.payload.get("requires_deep_reasoning", False)),
            local_cosine_similarity=float(event.payload.get("local_cosine_similarity", 0.0)),
        )

        prioritized = event.child_event(
            source="tas",
            target="zios",
            topic="tas.accubens.prioritized",
            priority=priority,
            payload={
                "origin_event_id": event.event_id,
                "origin_topic": event.topic,
                "origin_source": event.source,
                "urgency": urgency,
                "impact_score": impact_score,
                "context": effective_context,
                "summary": summary_text,
                "routing_tier": routing.selected_tier,
                "deterministic_hit": routing.deterministic_hit,
                "budget_degraded": routing.degraded,
                "data": event.payload,
            },
            metadata={
                "triage_stages": ["thalamus", "sara", "accubens", "hybrid_router"],
                "context": effective_context,
                TRACE_BUDGET_META_KEY: routing.updated_budget.to_metadata(),
            },
        )

        if bus is not None:
            publish_result = await bus.publish(prioritized)
            prioritized = publish_result.event

        return TriageDecision(
            accepted=True,
            reason="prioritized_for_zios",
            urgency=urgency,
            impact_score=impact_score,
            priority=priority,
            prioritized_event=prioritized,
            routing=routing,
        )

    def attach(self, bus: MercurioEventBus, *, topic_pattern: str = "iris.#") -> str:
        """Inscreve o TAS no barramento Mercúrio para triar eventos automaticamente."""

        async def _handler(event: PentaEvent) -> None:
            await self.triage(event, bus=bus)

        return bus.subscribe(topic_pattern, _handler)


async def triage_penta_event(
    event: PentaEvent,
    *,
    bus: MercurioEventBus | None = None,
    context: str = "GENERAL",
    user_profile: dict[str, Any] | None = None,
) -> PentaEvent | None:
    """Atalho assíncrono para triar um `PentaEvent` pelo pipeline Thalamus/SARA/Accubens."""
    service = TasEventTriageService(default_context=context, user_profile=user_profile)
    decision = await service.triage(event, bus=bus, context=context, user_profile=user_profile)
    return decision.prioritized_event
