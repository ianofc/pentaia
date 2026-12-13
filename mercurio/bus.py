"""Mercúrio Event Bus: barramento assíncrono Pub/Sub da PentaIA com gate Heimdall.

Implementa o contrato canônico `PentaEvent` definido em `PENTAIA_SPEC.md`:
- Validação estrita via Pydantic v2 + exportação de JSON Schema (`get_event_json_schema`).
- Blindagem Heimdall automática na publicação (sanitização PII/LGPD, redação de segredos
  e bloqueio de payloads com SQLi/NoSQLi/path traversal).
- Roteamento por tópicos hierárquicos com wildcards (`*` para um segmento, `#` para zero ou mais).
- Propagação de `correlation_id` (CHRONOS), histórico circular e fila `dead_letters`
  para isolamento de falhas de subscribers ou eventos bloqueados.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import re
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from heimdall.sanitizer import HeimdallSanitizer

PillarName = Literal[
    "iris",
    "heimdall",
    "mercurio",
    "tas",
    "zios",
    "atena",
    "mnemos",
    "chronos",
    "clio",
    "atlas",
    "temis",
    "orfeu",
    "demeter",
    "hipnos",
    "perseu",
    "argos",
    "thor",
    "prometeu",
    "loki",
    "odisseu",
    "ariadne",
    "apolo",
    "proteu",
    "delfos",
    "fenix",
    "penta-spec-cli",
    "external",
]
EventPriority = Literal["low", "normal", "high", "critical"]

_TOPIC_RE = re.compile(r"^[a-z0-9_]+(?:\.[a-z0-9_-]+)+$")
_PATTERN_SEGMENT_RE = re.compile(r"^(?:[a-z0-9_-]+|\*|#)$")

EventHandler = Callable[["PentaEvent"], Awaitable[None] | None]


class EventSecurityEnvelope(BaseModel):
    """Metadados de verificação Heimdall anexados a todo evento do barramento."""

    model_config = ConfigDict(extra="forbid")

    heimdall_verified: bool = False
    pii_redacted: bool = False
    sanitized_fields: list[str] = Field(default_factory=list)


class PentaEvent(BaseModel):
    """Envelope canônico de evento trafegado pelo barramento Mercúrio."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    correlation_id: str = Field(default_factory=lambda: str(uuid4()), min_length=8)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source: PillarName
    target: PillarName | None = None
    topic: str = Field(..., description="Tópico hierárquico separado por pontos (ex.: iris.trends.detected).")
    priority: EventPriority = "normal"
    project_id: str = Field(..., min_length=1, description="Identificador do projeto/tenant.")
    payload: dict[str, Any] = Field(default_factory=dict)
    security: EventSecurityEnvelope = Field(default_factory=EventSecurityEnvelope)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("topic")
    @classmethod
    def _validate_topic(cls, value: str) -> str:
        clean = value.strip().lower()
        if not _TOPIC_RE.match(clean):
            raise ValueError(
                "Tópico inválido: use segmentos hierárquicos minúsculos separados por '.' (ex.: iris.trends.detected)."
            )
        return clean

    def child_event(
        self,
        *,
        source: PillarName,
        topic: str,
        payload: dict[str, Any],
        target: PillarName | None = None,
        priority: EventPriority | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> PentaEvent:
        """Cria um evento derivado preservando `correlation_id`, `project_id` e `trace_budget`."""
        merged_metadata = dict(metadata or {})
        if "trace_budget" not in merged_metadata and "trace_budget" in self.metadata:
            merged_metadata["trace_budget"] = self.metadata["trace_budget"]
        return PentaEvent(
            correlation_id=self.correlation_id,
            source=source,
            target=target,
            topic=topic,
            priority=priority or self.priority,
            project_id=self.project_id,
            payload=payload,
            metadata=merged_metadata,
        )


# Alias canônico Pantheon IO mantendo 100% de retrocompatibilidade com PentaEvent
PantheonEvent = PentaEvent


def get_event_json_schema() -> dict[str, Any]:
    """Exporta o JSON Schema canônico do envelope `PantheonEvent` (alias `PentaEvent`)."""
    schema = PentaEvent.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = "https://iosantos.group/schemas/pantheon-io/pantheon-event.v1.json"
    return schema


def topic_matches(pattern: str, topic: str) -> bool:
    """Faz correspondência AMQP-style de tópicos (`*` = 1 segmento, `#` = 0+ segmentos)."""
    pat_parts = pattern.strip().lower().split(".")
    top_parts = topic.strip().lower().split(".")

    def _match(pi: int, ti: int) -> bool:
        if pi == len(pat_parts) and ti == len(top_parts):
            return True
        if pi == len(pat_parts):
            return False
        token = pat_parts[pi]
        if token == "#":
            if pi == len(pat_parts) - 1:
                return True
            return any(_match(pi + 1, k) for k in range(ti, len(top_parts) + 1))
        if ti == len(top_parts):
            return False
        if token == "*" or token == top_parts[ti]:
            return _match(pi + 1, ti + 1)
        return False

    return _match(0, 0)


@dataclass(slots=True)
class Subscription:
    subscription_id: str
    topic_pattern: str
    handler: EventHandler


@dataclass(slots=True)
class DeadLetterEntry:
    event_id: str
    correlation_id: str
    topic: str
    reason: str
    subscriber_id: str | None = None
    recorded_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True)
class PublishResult:
    accepted: bool
    event: PentaEvent
    delivered_count: int = 0
    failed_count: int = 0
    blocked: bool = False
    block_reasons: list[str] = field(default_factory=list)


@runtime_checkable
class MercurioBusProtocol(Protocol):
    """Interface formal do Pilar Mercúrio (barramento assíncrono Pub/Sub)."""

    def subscribe(self, topic_pattern: str, handler: EventHandler) -> str: ...

    def unsubscribe(self, subscription_id: str) -> bool: ...

    async def publish(self, event: PentaEvent) -> PublishResult: ...


class MercurioEventBus:
    """Barramento assíncrono Pub/Sub em memória com blindagem Heimdall integrada."""

    def __init__(
        self,
        *,
        sanitizer: HeimdallSanitizer | None = None,
        enforce_heimdall: bool = True,
        max_history: int = 200,
        max_dead_letters: int = 200,
        redis_url: str | None = None,
    ) -> None:
        self.sanitizer = sanitizer or HeimdallSanitizer()
        self.enforce_heimdall = enforce_heimdall
        self.redis_url = redis_url if redis_url is not None else os.getenv("MERCURIO_REDIS_URL")
        self._subscriptions: dict[str, Subscription] = {}
        self._history: deque[PentaEvent] = deque(maxlen=max(1, max_history))
        self._dead_letters: deque[DeadLetterEntry] = deque(maxlen=max(1, max_dead_letters))

    def subscribe(self, topic_pattern: str, handler: EventHandler) -> str:
        """Registra um handler síncrono ou assíncrono para um padrão de tópico."""
        clean_pattern = topic_pattern.strip().lower()
        segments = clean_pattern.split(".")
        if not segments or not all(_PATTERN_SEGMENT_RE.match(seg) for seg in segments):
            raise ValueError(
                f"Padrão de tópico inválido '{topic_pattern}'. Use segmentos [a-z0-9_-], '*' ou '#'."
            )
        sub_id = f"sub-{uuid4().hex[:12]}"
        self._subscriptions[sub_id] = Subscription(
            subscription_id=sub_id,
            topic_pattern=clean_pattern,
            handler=handler,
        )
        return sub_id

    def unsubscribe(self, subscription_id: str) -> bool:
        """Remove uma assinatura ativa do barramento."""
        return self._subscriptions.pop(subscription_id, None) is not None

    async def publish(self, event: PentaEvent) -> PublishResult:
        """Valida/sanitiza via Heimdall e despacha o evento para todos os subscribers compatíveis."""
        verified_event = event

        if self.enforce_heimdall:
            payload_report = self.sanitizer.sanitize_payload(event.payload)
            metadata_report = self.sanitizer.sanitize_payload(event.metadata)
            combined_blocks = payload_report.block_reasons + metadata_report.block_reasons

            if payload_report.blocked or metadata_report.blocked:
                self._dead_letters.append(
                    DeadLetterEntry(
                        event_id=event.event_id,
                        correlation_id=event.correlation_id,
                        topic=event.topic,
                        reason=f"heimdall_blocked:{','.join(combined_blocks)}",
                    )
                )
                return PublishResult(
                    accepted=False,
                    event=event,
                    delivered_count=0,
                    failed_count=0,
                    blocked=True,
                    block_reasons=combined_blocks,
                )

            sanitized_fields = sorted(
                set(event.security.sanitized_fields)
                | set(payload_report.redacted_fields)
                | {f"metadata.{item}" for item in metadata_report.redacted_fields}
            )
            pii_redacted = bool(
                event.security.pii_redacted
                or payload_report.pii_findings
                or metadata_report.pii_findings
                or sanitized_fields
            )
            verified_event = event.model_copy(
                update={
                    "payload": payload_report.sanitized_data,
                    "metadata": metadata_report.sanitized_data,
                    "security": EventSecurityEnvelope(
                        heimdall_verified=True,
                        pii_redacted=pii_redacted,
                        sanitized_fields=sanitized_fields,
                    ),
                }
            )

        self._history.append(verified_event)

        matched = [
            sub
            for sub in list(self._subscriptions.values())
            if topic_matches(sub.topic_pattern, verified_event.topic)
        ]
        if not matched:
            return PublishResult(
                accepted=True,
                event=verified_event,
                delivered_count=0,
                failed_count=0,
                blocked=False,
            )

        async def _invoke(sub: Subscription) -> tuple[Subscription, Exception | None]:
            try:
                outcome = sub.handler(verified_event)
                if inspect.isawaitable(outcome):
                    await outcome
                return sub, None
            except Exception as exc:
                return sub, exc

        results = await asyncio.gather(*(_invoke(sub) for sub in matched))
        delivered = 0
        failed = 0
        for sub, exc in results:
            if exc is None:
                delivered += 1
            else:
                failed += 1
                self._dead_letters.append(
                    DeadLetterEntry(
                        event_id=verified_event.event_id,
                        correlation_id=verified_event.correlation_id,
                        topic=verified_event.topic,
                        subscriber_id=sub.subscription_id,
                        reason=f"handler_error:{type(exc).__name__}:{exc}",
                    )
                )

        return PublishResult(
            accepted=True,
            event=verified_event,
            delivered_count=delivered,
            failed_count=failed,
            blocked=False,
        )

    def history(self, *, topic_pattern: str | None = None, limit: int = 50) -> list[PentaEvent]:
        """Retorna eventos recentes publicados no barramento (com filtro opcional por tópico)."""
        items = list(self._history)
        if topic_pattern:
            items = [ev for ev in items if topic_matches(topic_pattern, ev.topic)]
        return items[-max(1, limit) :]

    def dead_letters(self, *, limit: int = 50) -> list[DeadLetterEntry]:
        """Retorna falhas de entrega ou eventos bloqueados pelo Heimdall."""
        return list(self._dead_letters)[-max(1, limit) :]
