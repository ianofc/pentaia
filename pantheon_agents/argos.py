"""ARGOS — Pele & Sensores Táteis do Pantheon IO.

Telemetria ambiental, detecção somática de dor/pressão/temperatura do sistema
e disparo de reflexos imediatos integrados ao barramento `MercurioEventBus`
e à sanitização Zero-Trust do `HeimdallSanitizer`.

Opera 100% offline usando apenas a biblioteca padrão do Python para leitura
do ambiente local (`shutil.disk_usage`, `os.cpu_count` e leitores nativos com
fallback seguro, sem exigir `psutil`).
"""

from __future__ import annotations

import ctypes
import math
import os
import platform
import re
import shutil
import socket
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import EventPriority, MercurioEventBus, PantheonEvent, PillarName

SensoryStatus = Literal["calm", "warm", "pain", "critical_reflex"]
AnomalySeverity = Literal["warn", "critical"]
SensoryModality = Literal["temperature", "pressure", "storage", "latency", "pain"]

_SERVICE_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_MAX_TRACKED_SERVICES = 128


class SensorThresholds(BaseModel):
    """Limiares de temperatura, pressão, armazenamento, latência e dor do agente ARGOS."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)

    cpu_warn: float = Field(default=75.0, ge=0.0, le=100.0)
    cpu_critical: float = Field(default=90.0, ge=0.0, le=100.0)
    memory_warn: float = Field(default=80.0, ge=0.0, le=100.0)
    memory_critical: float = Field(default=92.0, ge=0.0, le=100.0)
    disk_warn: float = Field(default=85.0, ge=0.0, le=100.0)
    disk_critical: float = Field(default=95.0, ge=0.0, le=100.0)
    latency_warn_ms: float = Field(default=500.0, ge=0.0)
    latency_critical_ms: float = Field(default=1500.0, ge=0.0)
    queue_warn: int = Field(default=100, ge=0)
    queue_critical: int = Field(default=500, ge=0)
    error_rate_warn: float = Field(default=5.0, ge=0.0, le=100.0)
    error_rate_critical: float = Field(default=15.0, ge=0.0, le=100.0)

    @model_validator(mode="after")
    def _validate_order(self) -> SensorThresholds:
        pairs = (
            ("cpu_warn", "cpu_critical", self.cpu_warn, self.cpu_critical),
            ("memory_warn", "memory_critical", self.memory_warn, self.memory_critical),
            ("disk_warn", "disk_critical", self.disk_warn, self.disk_critical),
            (
                "latency_warn_ms",
                "latency_critical_ms",
                self.latency_warn_ms,
                self.latency_critical_ms,
            ),
            ("queue_warn", "queue_critical", self.queue_warn, self.queue_critical),
            (
                "error_rate_warn",
                "error_rate_critical",
                self.error_rate_warn,
                self.error_rate_critical,
            ),
        )
        for warn_name, crit_name, warn_val, crit_val in pairs:
            if warn_val > crit_val:
                raise ValueError(
                    f"Limiar inválido: '{warn_name}' ({warn_val}) não pode ser maior que '{crit_name}' ({crit_val})."
                )
        return self


class SensoryReading(BaseModel):
    """Leitura instantânea de sinais vitais ambientais coletados pelo ARGOS."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)

    cpu_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    memory_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    disk_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    avg_latency_ms: float = Field(default=0.0, ge=0.0)
    queue_depth: int = Field(default=0, ge=0)
    error_rate_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    source_node: str = Field(
        default_factory=lambda: socket.gethostname() or "local-node",
        min_length=1,
    )
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SensoryAssessment(BaseModel):
    """Diagnóstico somático e lista de reflexos disparados a partir de uma `SensoryReading`."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)

    status: SensoryStatus
    triggered_reflexes: list[str] = Field(default_factory=list)
    anomalies: list[dict[str, Any]] = Field(default_factory=list)
    reading: SensoryReading
    severity_score: float = Field(default=0.0, ge=0.0, le=100.0)
    assessed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    published_event_id: str | None = None
    event_blocked: bool = False
    block_reasons: list[str] = Field(default_factory=list)


@runtime_checkable
class ArgosAgentProtocol(Protocol):
    """Interface formal do agente ARGOS (Pele & Sensores Táteis do Pantheon IO)."""

    thresholds: SensorThresholds

    def read_local_environment(self, path: str | Path = ".") -> SensoryReading: ...

    async def sense(
        self,
        reading: SensoryReading,
        *,
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
    ) -> SensoryAssessment: ...

    def attach_latency_probe(self, service_name: str, latency_ms: float) -> None: ...

    def recent_readings(self, *, limit: int = 50) -> list[SensoryReading]: ...


class _WindowsMemoryStatusEx(ctypes.Structure):
    """Estrutura Win32 MEMORYSTATUSEX para leitura de memória sem dependências externas."""

    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _WindowsFileTime(ctypes.Structure):
    """Estrutura Win32 FILETIME para leitura de tempos globais de CPU."""

    _fields_ = [
        ("dwLowDateTime", ctypes.c_ulong),
        ("dwHighDateTime", ctypes.c_ulong),
    ]


def _filetime_to_int(ft: _WindowsFileTime) -> int:
    return (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)


def _clamp_percent(value: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return round(min(100.0, max(0.0, value)), 2)


def _resolve_existing_path(path: str | Path) -> Path:
    try:
        if path is None or (isinstance(path, str) and "\x00" in path):
            return Path.cwd()
        candidate = Path(path).expanduser()
        resolved = candidate.resolve()
        current = resolved
        while not current.exists() and current.parent != current:
            current = current.parent
        return current if current.exists() else Path.cwd()
    except (OSError, ValueError, RuntimeError, TypeError):
        return Path.cwd()


def _sanitize_node_label(raw: str, sanitizer: HeimdallSanitizer, fallback: str = "local-node") -> str:
    cleaned = _CONTROL_CHAR_RE.sub("", str(raw or "")).strip()
    cleaned, _ = sanitizer.sanitize_text(cleaned)
    if sanitizer.detect_threats(cleaned, path="source_node"):
        cleaned = re.sub(
            r"(?i)(drop|truncate|delete|union|select|script|\.\./|\.\.\\|\.\.|;|\$where|\$ne|\$)",
            "",
            cleaned,
        )
    cleaned = cleaned.replace("..", "").strip(" ./\\")
    return cleaned[:128] or fallback


class ArgosSensorAgent:
    """Agente ARGOS: pele sensorial do Pantheon IO para telemetria e reflexos imediatos."""

    def __init__(
        self,
        *,
        thresholds: SensorThresholds | None = None,
        bus: MercurioEventBus | None = None,
        sanitizer: HeimdallSanitizer | None = None,
        node_name: str | None = None,
        max_history: int = 200,
        max_probe_samples: int = 50,
        emit_calm_events: bool = False,
    ) -> None:
        self.thresholds: SensorThresholds = thresholds or SensorThresholds()
        self.bus: MercurioEventBus | None = bus
        self.sanitizer: HeimdallSanitizer = sanitizer or HeimdallSanitizer()
        raw_node = (node_name or socket.gethostname() or "local-node").strip()
        self.node_name: str = _sanitize_node_label(raw_node, self.sanitizer, fallback="local-node")
        self._max_history: int = max(1, int(max_history))
        self._max_probe_samples: int = max(1, int(max_probe_samples))
        self._emit_calm_events: bool = emit_calm_events

        self._readings: deque[SensoryReading] = deque(maxlen=self._max_history)
        self._assessments: deque[SensoryAssessment] = deque(maxlen=self._max_history)
        self._latency_probes: dict[str, deque[float]] = {}
        self._last_status: SensoryStatus = "calm"
        self._prev_win_cpu_times: tuple[int, int, int] | None = None

    def attach_latency_probe(self, service_name: str, latency_ms: float) -> None:
        """Registra uma amostra de latência observada para um serviço do ecossistema."""
        if not isinstance(service_name, str):
            raise ValueError("service_name deve ser uma string.")
        raw_name = service_name.strip()
        if not raw_name or ".." in raw_name or not _SERVICE_NAME_RE.match(raw_name):
            raise ValueError(
                f"service_name inválido '{service_name}': use 1-63 caracteres [a-zA-Z0-9_.-] sem path traversal ou operadores."
            )
        if (
            isinstance(latency_ms, bool)
            or not isinstance(latency_ms, (int, float))
            or not math.isfinite(float(latency_ms))
        ):
            raise ValueError("latency_ms deve ser um número finito.")
        if float(latency_ms) < 0.0:
            raise ValueError("latency_ms não pode ser negativo.")

        key = raw_name
        if key not in self._latency_probes:
            if len(self._latency_probes) >= _MAX_TRACKED_SERVICES:
                oldest_key = next(iter(self._latency_probes))
                del self._latency_probes[oldest_key]
            self._latency_probes[key] = deque(maxlen=self._max_probe_samples)
        self._latency_probes[key].append(round(float(latency_ms), 3))

    def average_probe_latency_ms(self, service_name: str | None = None) -> float:
        """Retorna a latência média (ms) registrada nas sondas anexadas."""
        if service_name is not None:
            if not isinstance(service_name, str):
                return 0.0
            samples = self._latency_probes.get(service_name.strip())
            if not samples:
                return 0.0
            return round(sum(samples) / len(samples), 2)

        all_samples = [val for bucket in self._latency_probes.values() for val in bucket]
        if not all_samples:
            return 0.0
        return round(sum(all_samples) / len(all_samples), 2)

    def latency_probe_summary(self) -> dict[str, dict[str, float | int]]:
        """Retorna estatísticas agregadas por serviço das sondas de latência."""
        summary: dict[str, dict[str, float | int]] = {}
        for service, samples in self._latency_probes.items():
            if not samples:
                continue
            summary[service] = {
                "count": len(samples),
                "avg_ms": round(sum(samples) / len(samples), 2),
                "max_ms": round(max(samples), 2),
                "last_ms": round(samples[-1], 2),
            }
        return summary

    def clear_latency_probes(self, service_name: str | None = None) -> None:
        """Limpa todas as sondas de latência ou apenas as de um serviço específico."""
        if service_name is None:
            self._latency_probes.clear()
            return
        if not isinstance(service_name, str):
            return
        self._latency_probes.pop(service_name.strip(), None)

    def _sample_disk_percent(self, path: str | Path) -> float:
        target = _resolve_existing_path(path)
        try:
            usage = shutil.disk_usage(target)
            if usage.total <= 0:
                return 0.0
            return _clamp_percent((usage.used / usage.total) * 100.0)
        except OSError:
            return 0.0

    def _sample_cpu_percent(self) -> float:
        cpu_cores = max(1, os.cpu_count() or 1)

        if hasattr(os, "getloadavg"):
            try:
                load_1m = os.getloadavg()[0]
                return _clamp_percent((load_1m / cpu_cores) * 100.0)
            except OSError:
                pass

        if platform.system() == "Windows":
            try:
                kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
                idle_ft = _WindowsFileTime()
                kernel_ft = _WindowsFileTime()
                user_ft = _WindowsFileTime()
                ok = kernel32.GetSystemTimes(
                    ctypes.byref(idle_ft),
                    ctypes.byref(kernel_ft),
                    ctypes.byref(user_ft),
                )
                if ok:
                    idle = _filetime_to_int(idle_ft)
                    kernel = _filetime_to_int(kernel_ft)
                    user = _filetime_to_int(user_ft)
                    prev = self._prev_win_cpu_times
                    self._prev_win_cpu_times = (idle, kernel, user)

                    if prev is not None:
                        d_idle = idle - prev[0]
                        d_total = (kernel - prev[1]) + (user - prev[2])
                        if d_total > 0:
                            busy = max(0, d_total - d_idle)
                            return _clamp_percent((busy / d_total) * 100.0)

                    total = kernel + user
                    if total > 0:
                        busy = max(0, total - idle)
                        return _clamp_percent((busy / total) * 100.0)
            except (AttributeError, OSError):
                pass

        return 0.0

    def _sample_memory_percent(self) -> float:
        if platform.system() == "Windows":
            try:
                kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
                status = _WindowsMemoryStatusEx()
                status.dwLength = ctypes.sizeof(_WindowsMemoryStatusEx)
                if kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                    return _clamp_percent(float(status.dwMemoryLoad))
            except (AttributeError, OSError):
                pass

        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            try:
                values: dict[str, int] = {}
                for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if ":" not in line:
                        continue
                    key, rest = line.split(":", 1)
                    parts = rest.strip().split()
                    if parts and parts[0].isdigit():
                        values[key.strip()] = int(parts[0])
                total_kb = values.get("MemTotal", 0)
                if total_kb > 0:
                    avail_kb = values.get("MemAvailable")
                    if avail_kb is None:
                        avail_kb = (
                            values.get("MemFree", 0)
                            + values.get("Buffers", 0)
                            + values.get("Cached", 0)
                        )
                    used_kb = max(0, total_kb - avail_kb)
                    return _clamp_percent((used_kb / total_kb) * 100.0)
            except OSError:
                pass

        return 0.0

    def read_local_environment(self, path: str | Path = ".") -> SensoryReading:
        """Coleta métricas ambientais reais locais via stdlib sem exigir `psutil`."""
        return SensoryReading(
            cpu_percent=self._sample_cpu_percent(),
            memory_percent=self._sample_memory_percent(),
            disk_percent=self._sample_disk_percent(path),
            avg_latency_ms=self.average_probe_latency_ms(),
            queue_depth=0,
            error_rate_percent=0.0,
            source_node=self.node_name,
            recorded_at=datetime.now(timezone.utc),
        )

    def _evaluate_reading(
        self, reading: SensoryReading
    ) -> tuple[SensoryStatus, list[str], list[dict[str, Any]], float]:
        t = self.thresholds
        anomalies: list[dict[str, Any]] = []
        reflexes: list[str] = []

        def _add_reflex(name: str) -> None:
            if name not in reflexes:
                reflexes.append(name)

        def _record_anomaly(
            *,
            metric: str,
            modality: SensoryModality,
            severity: AnomalySeverity,
            value: float | int,
            threshold: float | int,
            unit: str,
        ) -> None:
            anomalies.append(
                {
                    "metric": metric,
                    "modality": modality,
                    "severity": severity,
                    "value": value,
                    "threshold": threshold,
                    "unit": unit,
                    "message": f"{metric} em estado {severity}: {value}{unit} >= {threshold}{unit}",
                }
            )

        # 1. Temperatura computacional (CPU)
        if reading.cpu_percent >= t.cpu_critical:
            _record_anomaly(
                metric="cpu_percent",
                modality="temperature",
                severity="critical",
                value=reading.cpu_percent,
                threshold=t.cpu_critical,
                unit="%",
            )
            _add_reflex("throttle_non_critical")
            _add_reflex("shed_load")
            _add_reflex("alert_atlas_self_heal")
        elif reading.cpu_percent >= t.cpu_warn:
            _record_anomaly(
                metric="cpu_percent",
                modality="temperature",
                severity="warn",
                value=reading.cpu_percent,
                threshold=t.cpu_warn,
                unit="%",
            )
            _add_reflex("throttle_non_critical")

        # 2. Pressão de memória (RAM)
        if reading.memory_percent >= t.memory_critical:
            _record_anomaly(
                metric="memory_percent",
                modality="pressure",
                severity="critical",
                value=reading.memory_percent,
                threshold=t.memory_critical,
                unit="%",
            )
            _add_reflex("trigger_hipnos_cleanup")
            _add_reflex("shed_load")
            _add_reflex("alert_atlas_self_heal")
        elif reading.memory_percent >= t.memory_warn:
            _record_anomaly(
                metric="memory_percent",
                modality="pressure",
                severity="warn",
                value=reading.memory_percent,
                threshold=t.memory_warn,
                unit="%",
            )
            _add_reflex("trigger_hipnos_cleanup")

        # 3. Pressão de armazenamento (Disco)
        if reading.disk_percent >= t.disk_critical:
            _record_anomaly(
                metric="disk_percent",
                modality="storage",
                severity="critical",
                value=reading.disk_percent,
                threshold=t.disk_critical,
                unit="%",
            )
            _add_reflex("trigger_hipnos_cleanup")
            _add_reflex("alert_atlas_self_heal")
        elif reading.disk_percent >= t.disk_warn:
            _record_anomaly(
                metric="disk_percent",
                modality="storage",
                severity="warn",
                value=reading.disk_percent,
                threshold=t.disk_warn,
                unit="%",
            )
            _add_reflex("trigger_hipnos_cleanup")

        # 4. Latência observada
        if reading.avg_latency_ms >= t.latency_critical_ms:
            _record_anomaly(
                metric="avg_latency_ms",
                modality="latency",
                severity="critical",
                value=reading.avg_latency_ms,
                threshold=t.latency_critical_ms,
                unit="ms",
            )
            _add_reflex("throttle_non_critical")
            _add_reflex("shed_load")
            _add_reflex("alert_atlas_self_heal")
        elif reading.avg_latency_ms >= t.latency_warn_ms:
            _record_anomaly(
                metric="avg_latency_ms",
                modality="latency",
                severity="warn",
                value=reading.avg_latency_ms,
                threshold=t.latency_warn_ms,
                unit="ms",
            )
            _add_reflex("throttle_non_critical")

        # 5. Contrapressão de fila
        if reading.queue_depth >= t.queue_critical:
            _record_anomaly(
                metric="queue_depth",
                modality="pressure",
                severity="critical",
                value=reading.queue_depth,
                threshold=t.queue_critical,
                unit=" items",
            )
            _add_reflex("throttle_non_critical")
            _add_reflex("shed_load")
        elif reading.queue_depth >= t.queue_warn:
            _record_anomaly(
                metric="queue_depth",
                modality="pressure",
                severity="warn",
                value=reading.queue_depth,
                threshold=t.queue_warn,
                unit=" items",
            )
            _add_reflex("throttle_non_critical")

        # 6. Dor operacional (taxa de erros)
        if reading.error_rate_percent >= t.error_rate_critical:
            _record_anomaly(
                metric="error_rate_percent",
                modality="pain",
                severity="critical",
                value=reading.error_rate_percent,
                threshold=t.error_rate_critical,
                unit="%",
            )
            _add_reflex("shed_load")
            _add_reflex("alert_atlas_self_heal")
        elif reading.error_rate_percent >= t.error_rate_warn:
            _record_anomaly(
                metric="error_rate_percent",
                modality="pain",
                severity="warn",
                value=reading.error_rate_percent,
                threshold=t.error_rate_warn,
                unit="%",
            )
            _add_reflex("throttle_non_critical")
            _add_reflex("alert_atlas_self_heal")

        critical_count = sum(1 for item in anomalies if item["severity"] == "critical")
        warn_count = sum(1 for item in anomalies if item["severity"] == "warn")
        has_pain_modality = any(item["modality"] == "pain" for item in anomalies)

        if critical_count > 0:
            status: SensoryStatus = "critical_reflex"
        elif warn_count >= 2 or (warn_count >= 1 and has_pain_modality):
            status = "pain"
        elif warn_count == 1:
            status = "warm"
        else:
            status = "calm"

        severity_score = _clamp_percent((critical_count * 40.0) + (warn_count * 20.0))
        return status, reflexes, anomalies, severity_score

    @staticmethod
    def _resolve_event_priority(status: SensoryStatus) -> EventPriority:
        if status == "critical_reflex":
            return "critical"
        if status == "pain":
            return "high"
        if status == "warm":
            return "normal"
        return "low"

    @staticmethod
    def _resolve_event_target(reflexes: list[str]) -> PillarName | None:
        if "alert_atlas_self_heal" in reflexes:
            return "atlas"
        if "trigger_hipnos_cleanup" in reflexes:
            return "hipnos"
        return None

    async def sense(
        self,
        reading: SensoryReading,
        *,
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
        correlation_id: str | None = None,
    ) -> SensoryAssessment:
        """Avalia sinais vitais, publica reflexos no Mercúrio e registra histórico de forma atômica."""
        clean_project = (project_id or "").strip() if isinstance(project_id, str) else ""
        if not clean_project:
            raise ValueError("project_id não pode ser vazio.")
        if self.sanitizer.detect_threats(clean_project, path="project_id"):
            raise ValueError("project_id contém padrão bloqueado pelo Heimdall.")
        clean_project, _ = self.sanitizer.sanitize_text(clean_project)

        clean_corr: str | None = None
        if correlation_id is not None:
            if not isinstance(correlation_id, str) or len(correlation_id.strip()) < 8:
                raise ValueError("correlation_id deve ser uma string com pelo menos 8 caracteres.")
            clean_corr = correlation_id.strip()

        safe_node = _sanitize_node_label(
            reading.source_node,
            self.sanitizer,
            fallback=self.node_name,
        )
        sanitized_reading = reading.model_copy(update={"source_node": safe_node})

        status, reflexes, anomalies, severity_score = self._evaluate_reading(sanitized_reading)
        previous_status = self._last_status

        active_bus = bus if bus is not None else self.bus
        published_event_id: str | None = None
        event_blocked = False
        block_reasons: list[str] = []

        has_anomaly_or_reflex = bool(anomalies or reflexes)
        recovered_to_calm = status == "calm" and previous_status != "calm"
        should_publish = active_bus is not None and (
            has_anomaly_or_reflex or recovered_to_calm or self._emit_calm_events
        )

        if should_publish and active_bus is not None:
            topic = "argos.sensor.reflex" if has_anomaly_or_reflex else "argos.sensor.calm"
            priority = self._resolve_event_priority(status)
            target = self._resolve_event_target(reflexes) if has_anomaly_or_reflex else None

            event_kwargs: dict[str, Any] = {
                "source": "argos",
                "target": target,
                "topic": topic,
                "priority": priority,
                "project_id": clean_project,
                "payload": {
                    "status": status,
                    "previous_status": previous_status,
                    "severity_score": severity_score,
                    "triggered_reflexes": list(reflexes),
                    "anomalies": list(anomalies),
                    "reading": sanitized_reading.model_dump(mode="json"),
                    "latency_probes": self.latency_probe_summary(),
                },
                "metadata": {
                    "node": sanitized_reading.source_node,
                    "agent": "argos",
                    "recovered": recovered_to_calm,
                },
            }
            if clean_corr is not None:
                event_kwargs["correlation_id"] = clean_corr

            event = PantheonEvent(**event_kwargs)
            result = await active_bus.publish(event)
            if result.accepted and not result.blocked:
                published_event_id = result.event.event_id
            elif result.blocked:
                event_blocked = True
                block_reasons = list(result.block_reasons)

        assessment = SensoryAssessment(
            status=status,
            triggered_reflexes=reflexes,
            anomalies=anomalies,
            reading=sanitized_reading,
            severity_score=severity_score,
            published_event_id=published_event_id,
            event_blocked=event_blocked,
            block_reasons=block_reasons,
        )
        self._last_status = status
        self._readings.append(sanitized_reading)
        self._assessments.append(assessment)
        return assessment

    async def sense_local(
        self,
        path: str | Path = ".",
        *,
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
    ) -> SensoryAssessment:
        """Lê o ambiente local e executa imediatamente `sense(...)`."""
        reading = self.read_local_environment(path=path)
        return await self.sense(reading, project_id=project_id, bus=bus)

    def recent_readings(self, *, limit: int = 50) -> list[SensoryReading]:
        """Retorna as leituras recentes armazenadas no buffer circular."""
        if limit <= 0:
            return []
        return list(self._readings)[-limit:]

    def recent_assessments(self, *, limit: int = 50) -> list[SensoryAssessment]:
        """Retorna os diagnósticos recentes armazenados no buffer circular."""
        if limit <= 0:
            return []
        return list(self._assessments)[-limit:]

    def health_snapshot(self) -> dict[str, Any]:
        """Retorna fotografia consolidada do estado sensorial atual do nó."""
        latest = self._readings[-1].model_dump(mode="json") if self._readings else None
        return {
            "agent": "argos",
            "node_name": self.node_name,
            "last_status": self._last_status,
            "readings_stored": len(self._readings),
            "max_history": self._max_history,
            "thresholds": self.thresholds.model_dump(mode="json"),
            "latency_probes": self.latency_probe_summary(),
            "latest_reading": latest,
        }


__all__ = [
    "AnomalySeverity",
    "ArgosAgentProtocol",
    "ArgosSensorAgent",
    "SensorThresholds",
    "SensoryAssessment",
    "SensoryModality",
    "SensoryReading",
    "SensoryStatus",
]
