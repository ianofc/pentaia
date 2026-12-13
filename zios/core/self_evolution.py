"""Motor Universal de Auto-Aprendizagem e Auto-Implementação Segura (EvolutionMesh).

Permite que TODOS os agentes e microsserviços (`iris`, `heimdall`, `mercurio`,
`tas`, `zios`, `atena`, `mnemos`, `chronos` e futuros nós) executem o ciclo fechado:

    observe -> learn (MNEMOS SQLite + Vetores) -> detect_gap
    -> self_implement -> audit (penta-spec-cli Heimdall v2 + AST Sandbox)
    -> verify (ATENA sandbox com timeout) -> promote OU rollback cirúrgico

Fronteira de segurança (ver ECOSYSTEM_ARCHITECTURE.md):
- Nenhum código auto-implementado é executado sem passar pela auditoria Zero-Trust
  do `penta-spec-cli` (Heimdall v2) + AST sandbox local (`ZiosSelfCoder`).
- Toda atualização grava snapshot prévio em `backups/` para rollback automático ou manual.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from mercurio.bus import MercurioEventBus, PentaEvent
from zios.core.coding import DEFAULT_TIMEOUT_SECONDS, ZiosSelfCoder
from zios.core.memory import ZiosMemory
from zios.db.vectors import SemanticMemoryStore

ALL_ECOSYSTEM_SERVICES: tuple[str, ...] = (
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
)

ObservationStatus = Literal["success", "failure", "slow", "gap"]


def _safe_identifier(raw: str, fallback: str = "capability") -> str:
    clean = re.sub(r"[^a-zA-Z0-9_-]+", "_", (raw or "").strip().lower()).strip("_")
    return clean or fallback


@dataclass(slots=True)
class LearnedPattern:
    pattern_key: str
    service_name: str
    occurrences: int = 0
    failures: int = 0
    avg_latency_ms: float = 0.0
    last_signal: str = ""
    evolution_triggered: bool = False
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass(slots=True)
class ObservationResult:
    service_name: str
    pattern_key: str
    occurrences: int
    should_evolve: bool
    semantic_hits: int


@dataclass(slots=True)
class EvolutionOutcome:
    service_name: str
    capability_name: str
    version: int
    status: str
    promoted: bool
    rolled_back: bool
    sha256: str
    audit_passed: bool
    stdout: str = ""
    stderr: str = ""
    capability_file: str | None = None
    event: PentaEvent | None = None


class AutonomousAgentLoop:
    """Loop autônomo de aprendizagem + auto-implementação segura para um serviço/agente."""

    def __init__(
        self,
        service_name: str,
        *,
        sandbox_root: str | Path = "sandbox/runtime/evolution",
        memory: ZiosMemory | None = None,
        vector_store: SemanticMemoryStore | None = None,
        bus: MercurioEventBus | None = None,
        auto_evolve_threshold: int = 3,
        allow_execution: bool | None = None,
    ) -> None:
        self.service_name = _safe_identifier(service_name, fallback="agent")
        self.root = (Path(sandbox_root).resolve() / self.service_name)
        self.capabilities_dir = self.root / "capabilities"
        self.backups_dir = self.root / "backups"
        self.capabilities_dir.mkdir(parents=True, exist_ok=True)
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        self.catalog_path = self.root / "capabilities_catalog.json"

        self.memory = memory or ZiosMemory(
            user_id=f"agent:{self.service_name}",
            db_path=self.root / "mnemos_learning.db",
        )
        self.vector_store = vector_store or SemanticMemoryStore(
            db_path=self.root / "mnemos_vectors.db",
        )
        self.coder = ZiosSelfCoder(
            sandbox_path=str(self.root / "coder_sandbox"),
            allow_execution=allow_execution,
        )
        self.bus = bus
        self.auto_evolve_threshold = max(1, int(auto_evolve_threshold))
        self._patterns: dict[str, LearnedPattern] = {}
        self._versions: dict[str, int] = self._load_versions()

    def _load_catalog(self) -> dict[str, Any]:
        if not self.catalog_path.exists():
            return {}
        try:
            return json.loads(self.catalog_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}

    def _save_catalog(self, catalog: dict[str, Any]) -> None:
        self.catalog_path.write_text(
            json.dumps(catalog, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def _load_versions(self) -> dict[str, int]:
        catalog = self._load_catalog()
        return {
            name: int(meta.get("version", 0))
            for name, meta in catalog.items()
            if isinstance(meta, dict)
        }

    def observe(
        self,
        *,
        pattern_key: str,
        signal: str,
        outcome: ObservationStatus = "success",
        latency_ms: float = 0.0,
    ) -> ObservationResult:
        """Registra experiência em MNEMOS (SQLite + Vetores) e detecta gatilhos de evolução."""
        key = _safe_identifier(pattern_key, fallback="general")
        entry = self._patterns.get(key)
        if entry is None:
            entry = LearnedPattern(pattern_key=key, service_name=self.service_name)
            self._patterns[key] = entry

        prev_n = entry.occurrences
        entry.occurrences += 1
        if outcome in {"failure", "gap", "slow"}:
            entry.failures += 1
        entry.avg_latency_ms = round(
            ((entry.avg_latency_ms * prev_n) + max(0.0, float(latency_ms))) / entry.occurrences,
            3,
        )
        entry.last_signal = signal
        entry.updated_at = datetime.now(timezone.utc).isoformat()

        similar = self.vector_store.semantic_search(f"agent:{self.service_name}", signal, top_k=3)
        mem_id = self.memory.persist(
            input_data=f"[{self.service_name}:{key}] {signal}",
            output_data=f"outcome={outcome} latency_ms={latency_ms:.2f} occurrences={entry.occurrences}",
        )
        self.vector_store.upsert(
            user_id=f"agent:{self.service_name}",
            source_memory_id=int(mem_id or entry.occurrences),
            content=f"{key}: {signal} ({outcome})",
        )

        should_evolve = (
            entry.failures >= self.auto_evolve_threshold
            or (outcome == "gap" and entry.occurrences >= self.auto_evolve_threshold)
        )
        entry.evolution_triggered = should_evolve

        return ObservationResult(
            service_name=self.service_name,
            pattern_key=key,
            occurrences=entry.occurrences,
            should_evolve=should_evolve,
            semantic_hits=len(similar),
        )

    def list_learned_patterns(self) -> list[LearnedPattern]:
        return list(self._patterns.values())

    def list_capabilities(self) -> dict[str, Any]:
        return self._load_catalog()

    async def self_implement(
        self,
        *,
        capability_name: str,
        goal: str,
        code: str,
        verification_snippet: str = "",
        project_id: str = "pentaia",
        correlation_id: str | None = None,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    ) -> EvolutionOutcome:
        """Audita via penta-spec-cli (Heimdall v2) + AST, testa em sandbox e promove ou reverte."""
        cap_id = _safe_identifier(capability_name, fallback="capability")
        target_file = self.capabilities_dir / f"{cap_id}.py"
        prev_version = self._versions.get(cap_id, 0)
        next_version = prev_version + 1
        backup_file = self.backups_dir / f"{cap_id}.v{prev_version}.py"
        had_previous = target_file.exists()

        if had_previous:
            backup_file.write_text(target_file.read_text(encoding="utf-8"), encoding="utf-8")

        combined_source = code.rstrip() + "\n"
        if verification_snippet.strip():
            combined_source += "\n# ATENA sandbox verification\n" + verification_snippet.strip() + "\n"

        sha = hashlib.sha256(code.encode("utf-8")).hexdigest()
        run_res = self.coder.run_tool(
            code=combined_source,
            tool_name=f"{self.service_name}_{cap_id}_v{next_version}.py",
            goal=f"[{self.service_name}] {goal}",
            timeout_seconds=timeout_seconds,
        )

        audit_passed = bool(run_res.get("proposal", {}).get("audit", {}).get("passed", False))
        executed_ok = bool(run_res.get("executed")) and int(run_res.get("returncode", -1)) == 0

        if not audit_passed or run_res.get("blocked"):
            self.memory.persist(
                input_data=f"[{self.service_name}:evolution:{cap_id}] {goal}",
                output_data=f"lesson=blocked_by_heimdall stderr={run_res.get('stderr', '')}",
            )
            ev = await self._emit_event(
                topic="zios.evolution.blocked",
                priority="high",
                project_id=project_id,
                correlation_id=correlation_id,
                payload={
                    "service_name": self.service_name,
                    "capability_name": cap_id,
                    "goal": goal,
                    "status": "blocked_by_heimdall",
                    "stderr": str(run_res.get("stderr", "")),
                },
            )
            return EvolutionOutcome(
                service_name=self.service_name,
                capability_name=cap_id,
                version=prev_version,
                status="blocked_by_heimdall",
                promoted=False,
                rolled_back=False,
                sha256=sha,
                audit_passed=False,
                stdout=str(run_res.get("stdout", "")),
                stderr=str(run_res.get("stderr", "")),
                capability_file=str(target_file) if had_previous else None,
                event=ev,
            )

        if not executed_ok:
            if had_previous and backup_file.exists():
                target_file.write_text(backup_file.read_text(encoding="utf-8"), encoding="utf-8")
            self.memory.persist(
                input_data=f"[{self.service_name}:evolution:{cap_id}] {goal}",
                output_data=f"lesson=verification_failed_rolled_back stderr={run_res.get('stderr', '')}",
            )
            ev = await self._emit_event(
                topic="zios.evolution.rolled_back",
                priority="high",
                project_id=project_id,
                correlation_id=correlation_id,
                payload={
                    "service_name": self.service_name,
                    "capability_name": cap_id,
                    "goal": goal,
                    "status": "verification_failed_rolled_back",
                    "stderr": str(run_res.get("stderr", "")),
                },
            )
            return EvolutionOutcome(
                service_name=self.service_name,
                capability_name=cap_id,
                version=prev_version,
                status="verification_failed_rolled_back",
                promoted=False,
                rolled_back=True,
                sha256=sha,
                audit_passed=True,
                stdout=str(run_res.get("stdout", "")),
                stderr=str(run_res.get("stderr", "")),
                capability_file=str(target_file) if had_previous else None,
                event=ev,
            )

        # Aprovado no Heimdall v2 + AST + Verificação ATENA -> promove em sandbox/capabilities
        target_file.write_text(code, encoding="utf-8")
        self._versions[cap_id] = next_version

        catalog = self._load_catalog()
        catalog[cap_id] = {
            "service_name": self.service_name,
            "capability_name": cap_id,
            "version": next_version,
            "goal": goal,
            "sha256": sha,
            "file": str(target_file),
            "previous_backup": str(backup_file) if had_previous else None,
            "status": "promoted_in_sandbox",
            "promoted_at": datetime.now(timezone.utc).isoformat(),
        }
        self._save_catalog(catalog)

        self.memory.persist(
            input_data=f"[{self.service_name}:evolution:{cap_id}] {goal}",
            output_data=f"status=promoted_in_sandbox version={next_version} sha256={sha[:12]}",
        )
        ev = await self._emit_event(
            topic="zios.evolution.promoted",
            priority="normal",
            project_id=project_id,
            correlation_id=correlation_id,
            payload={
                "service_name": self.service_name,
                "capability_name": cap_id,
                "version": next_version,
                "goal": goal,
                "sha256": sha,
                "status": "promoted_in_sandbox",
            },
        )
        return EvolutionOutcome(
            service_name=self.service_name,
            capability_name=cap_id,
            version=next_version,
            status="promoted_in_sandbox",
            promoted=True,
            rolled_back=False,
            sha256=sha,
            audit_passed=True,
            stdout=str(run_res.get("stdout", "")),
            stderr=str(run_res.get("stderr", "")),
            capability_file=str(target_file),
            event=ev,
        )

    async def rollback_capability(
        self,
        capability_name: str,
        *,
        project_id: str = "pentaia",
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        """Reverte cirurgicamente uma capacidade para o snapshot anterior validado."""
        cap_id = _safe_identifier(capability_name, fallback="capability")
        catalog = self._load_catalog()
        meta = catalog.get(cap_id)
        if not meta:
            return {"rolled_back": False, "reason": "capability_not_found"}

        target_file = self.capabilities_dir / f"{cap_id}.py"
        prev_backup = meta.get("previous_backup")
        restored_version = max(0, int(meta.get("version", 1)) - 1)

        if prev_backup and Path(prev_backup).is_file():
            target_file.write_text(Path(prev_backup).read_text(encoding="utf-8"), encoding="utf-8")
            meta["version"] = restored_version
            meta["status"] = "rolled_back_to_previous"
            catalog[cap_id] = meta
        else:
            if target_file.exists():
                target_file.unlink()
            catalog.pop(cap_id, None)
            restored_version = 0

        self._versions[cap_id] = restored_version
        self._save_catalog(catalog)

        await self._emit_event(
            topic="zios.evolution.rolled_back",
            priority="high",
            project_id=project_id,
            correlation_id=correlation_id,
            payload={
                "service_name": self.service_name,
                "capability_name": cap_id,
                "restored_version": restored_version,
            },
        )
        return {
            "rolled_back": True,
            "capability_name": cap_id,
            "restored_version": restored_version,
        }

    def attach_to_bus(self, bus: MercurioEventBus, *, topic_pattern: str | None = None) -> str:
        """Inscreve o agente no barramento para aprender continuamente com seus próprios eventos."""
        self.bus = bus
        pattern = topic_pattern or f"{self.service_name}.#"

        def _observer(event: PentaEvent) -> None:
            summary = str(event.payload.get("summary") or event.topic)
            outcome: ObservationStatus = "failure" if "blocked" in event.topic or "error" in event.topic else "success"
            self.observe(pattern_key=event.topic, signal=summary, outcome=outcome)

        return bus.subscribe(pattern, _observer)

    async def _emit_event(
        self,
        *,
        topic: str,
        priority: Literal["low", "normal", "high", "critical"],
        project_id: str,
        correlation_id: str | None,
        payload: dict[str, Any],
    ) -> PentaEvent | None:
        if self.bus is None:
            return None
        kwargs: dict[str, Any] = {
            "source": "zios",
            "target": "mercurio",
            "topic": topic,
            "priority": priority,
            "project_id": project_id,
            "payload": payload,
        }
        if correlation_id and len(correlation_id.strip()) >= 8:
            kwargs["correlation_id"] = correlation_id.strip()
        event = PentaEvent(**kwargs)
        result = await self.bus.publish(event)
        return result.event


class EvolutionMesh:
    """Malha universal que dota TODOS os agentes/microsserviços de auto-aprendizagem e auto-implementação."""

    def __init__(
        self,
        *,
        sandbox_root: str | Path = "sandbox/runtime/evolution",
        bus: MercurioEventBus | None = None,
        services: tuple[str, ...] = ALL_ECOSYSTEM_SERVICES,
        auto_evolve_threshold: int = 3,
    ) -> None:
        self.sandbox_root = Path(sandbox_root).resolve()
        self.bus = bus
        self._loops: dict[str, AutonomousAgentLoop] = {
            svc: AutonomousAgentLoop(
                svc,
                sandbox_root=self.sandbox_root,
                bus=bus,
                auto_evolve_threshold=auto_evolve_threshold,
            )
            for svc in services
        }

    def for_service(self, service_name: str) -> AutonomousAgentLoop:
        key = _safe_identifier(service_name, fallback="agent")
        if key not in self._loops:
            self._loops[key] = AutonomousAgentLoop(
                key,
                sandbox_root=self.sandbox_root,
                bus=self.bus,
            )
        return self._loops[key]

    def attach_all(self, bus: MercurioEventBus) -> dict[str, str]:
        """Conecta todos os agentes da malha ao barramento para aprendizado contínuo."""
        self.bus = bus
        return {
            svc: loop.attach_to_bus(bus)
            for svc, loop in self._loops.items()
        }

    def mesh_status(self) -> dict[str, Any]:
        """Resumo de saúde evolutiva de todos os agentes e microsserviços."""
        return {
            "services_enabled": sorted(self._loops.keys()),
            "total_services": len(self._loops),
            "per_service": {
                svc: {
                    "learned_patterns": len(loop.list_learned_patterns()),
                    "promoted_capabilities": len(loop.list_capabilities()),
                }
                for svc, loop in self._loops.items()
            },
        }
