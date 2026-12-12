"""ZIOS Event Consumer: consome eventos priorizados pelo TAS e emite decisões.

Integra os módulos reais do ZIOS ao barramento Mercúrio:
- `evaluate_safety` (`zios.core.safety`): bloqueia prompt injection e comandos destrutivos.
- `ResonanceEngine` (`zios.core.resonance`): decide intervenção proativa (`urgency > 0.8`).
- `ZiosMemory` (`zios.core.memory`): fundação MNEMOS em SQLite para recall e persistência.
- Publica `zios.decision.created` (ou `zios.decision.blocked`) no `MercurioEventBus`
  preservando `correlation_id` (CHRONOS) e sob sanitização Heimdall.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mercurio.bus import MercurioEventBus, PentaEvent
from zios.core.memory import ZiosMemory
from zios.core.resonance import ResonanceEngine
from zios.core.safety import evaluate_safety


@dataclass(slots=True)
class ZiosDecisionOutcome:
    decision_type: str
    safe: bool
    proactive: bool
    memory_hits: int
    decision_event: PentaEvent


class ZiosEventConsumer:
    """Consumidor cognitivo do ZIOS plugável no `MercurioEventBus`."""

    def __init__(
        self,
        *,
        memory: ZiosMemory | None = None,
        memory_db_path: str | Path | None = ":memory:",
        resonance: ResonanceEngine | None = None,
    ) -> None:
        self.memory = memory or ZiosMemory(user_id="zios-event-consumer", db_path=memory_db_path)
        self.resonance = resonance or ResonanceEngine()

    async def handle(
        self,
        event: PentaEvent,
        *,
        bus: MercurioEventBus | None = None,
    ) -> ZiosDecisionOutcome:
        """Processa um evento `tas.accubens.prioritized` e gera a decisão cognitiva."""
        summary = str(
            event.payload.get("summary")
            or event.payload.get("text")
            or event.payload.get("origin_topic")
            or event.topic
        )
        urgency = float(event.payload.get("urgency", 0.5))
        impact_score = float(event.payload.get("impact_score", urgency))

        is_safe = evaluate_safety(summary)
        if not is_safe:
            blocked_event = event.child_event(
                source="zios",
                target="mercurio",
                topic="zios.decision.blocked",
                priority="high",
                payload={
                    "origin_event_id": event.event_id,
                    "decision_type": "blocked_by_zios_safety",
                    "action": "reject_and_audit",
                    "reason": "Conteudo bloqueado pelos guardrails de seguranca do ZIOS.",
                    "urgency": urgency,
                },
                metadata={"safety_passed": False},
            )
            if bus is not None:
                blocked_event = (await bus.publish(blocked_event)).event
            return ZiosDecisionOutcome(
                decision_type="blocked_by_zios_safety",
                safe=False,
                proactive=False,
                memory_hits=0,
                decision_event=blocked_event,
            )

        recalled = self.memory.recall(summary, limit=3)
        proactive = bool(self.resonance.should_intervene({"urgency": urgency, "impact": impact_score}))
        decision_type = "proactive_intervention" if proactive else "logged_observation"
        action = "dispatch_proactive_alert" if proactive else "record_context_only"

        self.memory.persist(
            input_data=f"[{event.project_id}:{event.topic}] {summary}",
            output_data=f"{decision_type}:{action}:urgency={urgency:.2f}",
        )

        decision_event = event.child_event(
            source="zios",
            target="mercurio",
            topic="zios.decision.created",
            priority="critical" if proactive and urgency >= 0.9 else event.priority,
            payload={
                "origin_event_id": event.event_id,
                "decision_type": decision_type,
                "action": action,
                "proactive": proactive,
                "urgency": urgency,
                "impact_score": impact_score,
                "memory_hits": len(recalled),
                "summary": summary,
            },
            metadata={
                "safety_passed": True,
                "mnemos_persisted": True,
            },
        )

        if bus is not None:
            decision_event = (await bus.publish(decision_event)).event

        return ZiosDecisionOutcome(
            decision_type=decision_type,
            safe=True,
            proactive=proactive,
            memory_hits=len(recalled),
            decision_event=decision_event,
        )

    def attach(
        self,
        bus: MercurioEventBus,
        *,
        topic_pattern: str = "tas.accubens.prioritized",
    ) -> str:
        """Inscreve o ZIOS no barramento Mercúrio para reagir a eventos priorizados."""

        async def _handler(event: PentaEvent) -> None:
            await self.handle(event, bus=bus)

        return bus.subscribe(topic_pattern, _handler)


async def handle_prioritized_event(
    event: PentaEvent,
    *,
    bus: MercurioEventBus | None = None,
    memory: ZiosMemory | None = None,
) -> PentaEvent:
    """Atalho assíncrono para processar um evento priorizado pelo TAS no ZIOS."""
    consumer = ZiosEventConsumer(memory=memory)
    outcome = await consumer.handle(event, bus=bus)
    return outcome.decision_event
