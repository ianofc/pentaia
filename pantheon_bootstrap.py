"""PantheonMeshRuntime: bootstrap unificado conectando todos os 8 agentes + EvolutionMesh.

Permite subir o ecossistema **Pantheon IO** completo em memória (ou persistido em
diretório local) para execução integrada, scripts de automação, control planes
(`io_hub`), Command Deck (`:8080`) e testes E2E:

    IRIS (webhooks/scheduler) -> Heimdall (sanitizer/RBAC/rate-limit)
    -> Mercúrio (EventBus + RedisAdapter + Broadcaster) -> TAS (Thalamus/SARA/Accubens)
    -> ZIOS (EventConsumer + MNEMOS + CHRONOS FinOps + EvolutionMesh)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from heimdall import DistributedRateLimiter, HeimdallSanitizer, RedisAuditSink
from iris.collectors.webhooks import IrisWebhookIngestor
from mercurio.bus import MercurioEventBus, PantheonEvent
from mercurio.core.broadcaster import Broadcaster
from mercurio.redis_bus import RedisEventBusAdapter
from tas.app.services.event_triage import TasEventTriageService
from zios.core.event_consumer import ZiosEventConsumer
from zios.core.finops import ChronosFinOpsTracker
from zios.core.memory import ZiosMemory
from zios.core.self_evolution import EvolutionMesh, EvolutionOutcome
from zios.db.vectors import SemanticMemoryStore, consolidate_semantic_memory


class PantheonMeshRuntime:
    """Malha viva unificando os 5 pilares de runtime, a tríade transversal e a auto-evolução."""

    def __init__(
        self,
        *,
        data_dir: str | Path | None = None,
        webhook_secret: str | None = None,
        project_budgets_usd: dict[str, float] | None = None,
        auto_evolve_threshold: int = 2,
    ) -> None:
        self.data_dir = Path(data_dir).resolve() if data_dir is not None else None
        if self.data_dir is not None:
            self.data_dir.mkdir(parents=True, exist_ok=True)

        memory_db: str | Path = (self.data_dir / "mnemos.db") if self.data_dir else ":memory:"
        vectors_db: str | Path = (self.data_dir / "vectors.db") if self.data_dir else ":memory:"
        finops_db: str | Path = (self.data_dir / "finops.db") if self.data_dir else ":memory:"
        evo_root: str | Path = (
            (self.data_dir / "evolution") if self.data_dir else Path("sandbox/runtime/evolution")
        )

        # 1. Heimdall
        self.sanitizer = HeimdallSanitizer()
        self.rate_limiter = DistributedRateLimiter()
        self.audit_sink = RedisAuditSink()

        # 2. Mercúrio
        self.bus = MercurioEventBus(sanitizer=self.sanitizer, enforce_heimdall=True)
        self.redis_adapter = RedisEventBusAdapter(local_bus=self.bus)
        self.broadcaster = Broadcaster()

        # 3. IRIS
        self.webhooks = IrisWebhookIngestor(
            bus=self.bus,
            webhook_secret=webhook_secret,
            default_project_id="pantheon-io",
        )

        # 4. MNEMOS & CHRONOS
        self.memory = ZiosMemory(user_id="pantheon-mesh", db_path=memory_db)
        self.vectors = SemanticMemoryStore(db_path=vectors_db)
        self.finops = ChronosFinOpsTracker(
            db_path=finops_db,
            project_budgets_usd=project_budgets_usd,
        )

        # 5. TAS & ZIOS conectados ao barramento
        self.tas_triage = TasEventTriageService()
        self.zios_consumer = ZiosEventConsumer(memory=self.memory)

        # 6. Malha Universal de Auto-Aprendizagem e Auto-Implementação
        self.evolution_mesh = EvolutionMesh(
            sandbox_root=evo_root,
            bus=self.bus,
            auto_evolve_threshold=auto_evolve_threshold,
        )

        self._decisions: list[PantheonEvent] = []
        self._subscriptions: dict[str, str] = {}
        self._wire_pipeline()

    def _wire_pipeline(self) -> None:
        self._subscriptions["tas_triage"] = self.tas_triage.attach(self.bus, topic_pattern="iris.#")
        self._subscriptions["zios_consumer"] = self.zios_consumer.attach(
            self.bus,
            topic_pattern="tas.accubens.prioritized",
        )

        async def _capture_decision(event: PantheonEvent) -> None:
            self._decisions.append(event)
            await self.broadcaster.dispatch_event(
                event.model_dump(mode="json"),
                correlation_id=event.correlation_id,
            )

        self._subscriptions["mercurio_broadcaster"] = self.bus.subscribe(
            "zios.decision.*",
            _capture_decision,
        )
        self.evolution_mesh.attach_all(self.bus)

    async def ingest_signal(
        self,
        source: str,
        payload: dict[str, Any],
        *,
        project_id: str = "pantheon-io",
        correlation_id: str | None = None,
        signature: str | None = None,
    ) -> dict[str, Any]:
        """Executa o fluxo completo IRIS -> Heimdall -> Mercúrio -> TAS -> ZIOS -> Broadcaster."""
        before_count = len(self._decisions)
        event, pub_result = await self.webhooks.ingest(
            source,
            payload,
            project_id=project_id,
            correlation_id=correlation_id,
            signature=signature,
        )
        new_decisions = self._decisions[before_count:]
        return {
            "accepted": bool(pub_result.accepted if pub_result else True),
            "blocked": bool(pub_result.blocked if pub_result else False),
            "event": event,
            "decisions": new_decisions,
        }

    async def evolve_service(
        self,
        service_name: str,
        *,
        capability_name: str,
        goal: str,
        code: str,
        verification_snippet: str = "",
        project_id: str = "pantheon-io",
        correlation_id: str | None = None,
    ) -> EvolutionOutcome:
        """Dispara auto-implementação segura auditada pelo penta-spec-cli para qualquer serviço."""
        loop = self.evolution_mesh.for_service(service_name)
        return await loop.self_implement(
            capability_name=capability_name,
            goal=goal,
            code=code,
            verification_snippet=verification_snippet,
            project_id=project_id,
            correlation_id=correlation_id,
        )

    def consolidate_memory(self) -> dict[str, Any]:
        """Consolida memória episódica MNEMOS da malha em vetores semânticos."""
        return consolidate_semantic_memory(
            self.memory.user_id,
            memory=self.memory,
            vector_store=self.vectors,
        )

    def status(self) -> dict[str, Any]:
        """Retorna telemetria consolidada de todos os 8 agentes e do EvolutionMesh."""
        return {
            "platform": "Pantheon IO",
            "subscriptions": len(self._subscriptions),
            "events_processed": len(self.bus.history(limit=200)),
            "dead_letters": len(self.bus.dead_letters(limit=200)),
            "decisions_emitted": len(self._decisions),
            "broadcast_deliveries": len(self.broadcaster.recent_deliveries(limit=200)),
            "finops": self.finops.summary(),
            "evolution_mesh": self.evolution_mesh.mesh_status(),
        }


# Alias de retrocompatibilidade para clientes legados
PentaIAMeshRuntime = PantheonMeshRuntime
