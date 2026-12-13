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
from pantheon_agents import (
    ApoloVisionAgent,
    ArgosSensorAgent,
    AriadneLineageAgent,
    AtlasInfraAgent,
    DelfosOracleAgent,
    DemeterDigestAgent,
    FenixRecoveryAgent,
    HipnosSleepAgent,
    LokiChaosAgent,
    OdisseuStrategistAgent,
    OrfeuAudioAgent,
    PerseuActionAgent,
    PrometeuForesightAgent,
    ProteuAdapterAgent,
    TemisGovernanceAgent,
    ThorStormOrchestrator,
)
from tas.app.services.event_triage import TasEventTriageService
from zios.core.event_consumer import ZiosEventConsumer
from zios.core.finops import ChronosFinOpsTracker
from zios.core.memory import ZiosMemory
from zios.core.self_evolution import EvolutionMesh, EvolutionOutcome
from zios.db.vectors import SemanticMemoryStore, consolidate_semantic_memory


class PantheonMeshRuntime:
    """Malha viva unificando os 5 pilares de runtime, os 11 órgãos transversais/anatômicos e a auto-evolução."""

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
        temis_db: str | Path = (self.data_dir / "temis.db") if self.data_dir else ":memory:"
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

        # 6. Os 7 órgãos anatômicos do Pantheon IO (ATLAS, TÊMIS, ORFEU, DEMÉTER, HIPNOS, PERSEU, ARGOS)
        self.atlas = AtlasInfraAgent(bus=self.bus, sanitizer=self.sanitizer)
        self.temis = TemisGovernanceAgent(
            db_path=temis_db,
            sanitizer=self.sanitizer,
            default_bus=self.bus,
        )
        self.orfeu = OrfeuAudioAgent(sanitizer=self.sanitizer, default_bus=self.bus)
        self.demeter = DemeterDigestAgent(sanitizer=self.sanitizer)
        self.hipnos = HipnosSleepAgent(sanitizer=self.sanitizer)
        self.perseu = PerseuActionAgent(sanitizer=self.sanitizer, bus=self.bus)
        self.argos = ArgosSensorAgent(bus=self.bus, sanitizer=self.sanitizer)

        # 7. Os 9 agentes Vingadores & Multiverso (THOR, PROMETEU, LOKI, ODISSEU, ARIADNE, APOLO, PROTEU, DELFOS, FÊNIX)
        self.thor = ThorStormOrchestrator(bus=self.bus, sanitizer=self.sanitizer)
        self.prometeu = PrometeuForesightAgent(sanitizer=self.sanitizer)
        self.loki = LokiChaosAgent(
            sanitizer=self.sanitizer,
            bus=self.bus,
            perseu=self.perseu,
            atlas=self.atlas,
        )
        self.odisseu = OdisseuStrategistAgent(sanitizer=self.sanitizer, bus=self.bus)
        self.ariadne = AriadneLineageAgent(sanitizer=self.sanitizer)
        self.apolo = ApoloVisionAgent(sanitizer=self.sanitizer)
        self.proteu = ProteuAdapterAgent(sanitizer=self.sanitizer)
        self.delfos = DelfosOracleAgent(sanitizer=self.sanitizer, vector_store=self.vectors)
        fenix_vault = (self.data_dir / "fenix_vault") if self.data_dir else Path("sandbox/runtime/fenix_vault")
        self.fenix = FenixRecoveryAgent(
            vault_dir=fenix_vault,
            allowed_root=(self.data_dir if self.data_dir else Path("sandbox/runtime").resolve()),
            sanitizer=self.sanitizer,
        )

        # 8. Malha Universal de Auto-Aprendizagem e Auto-Implementação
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
        """Retorna telemetria consolidada de todos os 16 agentes de runtime/transversais e do EvolutionMesh."""
        return {
            "platform": "Pantheon IO",
            "subscriptions": len(self._subscriptions),
            "events_processed": len(self.bus.history(limit=200)),
            "dead_letters": len(self.bus.dead_letters(limit=200)),
            "decisions_emitted": len(self._decisions),
            "broadcast_deliveries": len(self.broadcaster.recent_deliveries(limit=200)),
            "finops": self.finops.summary(),
            "anatomical_organs": {
                "atlas": self.atlas.topology_snapshot(),
                "temis": {"pending_decisions": len(self.temis.list_pending())},
                "orfeu": {"default_sample_rate": self.orfeu.default_sample_rate},
                "demeter": {"default_chunk_size": self.demeter.default_chunk_size},
                "hipnos": {"cycles_recorded": len(self.hipnos.recent_cycles())},
                "perseu": {"registered_handlers": self.perseu.registered_handlers()},
                "argos": self.argos.health_snapshot(),
            },
            "multiverse_agents": {
                "thor": self.thor.health_snapshot(),
                "prometeu": {"simulations_recorded": len(self.prometeu.recent_simulations())},
                "loki": {"safe_mode": self.loki.safe_mode, "drills_recorded": len(self.loki.recent_drills())},
                "odisseu": {"registered_agents": self.odisseu.registered_agents()},
                "ariadne": self.ariadne.health_snapshot(),
                "apolo": {"inspections_recorded": len(self.apolo.recent_inspections())},
                "proteu": {"adapters_registered": len(self.proteu.list_adapters())},
                "delfos": {"queries_recorded": len(self.delfos.recent_queries())},
                "fenix": {"snapshots_available": len(self.fenix.list_snapshots())},
            },
            "evolution_mesh": self.evolution_mesh.mesh_status(),
        }


# Alias de retrocompatibilidade para clientes legados
PentaIAMeshRuntime = PantheonMeshRuntime
