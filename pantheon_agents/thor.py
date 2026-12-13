"""THOR — Poder de Fogo & Orquestração Paralela Massiva (Fan-Out / Fan-In) do Pantheon IO.

Motor assíncrono de execução paralela de alto impacto para o ecossistema Pantheon IO:
- Disparo massivo (*fan-out / fan-in*) de tarefas assíncronas e síncronas com controle
  estrito de concorrência via `asyncio.Semaphore`.
- Priorização determinística de despacho (`priority` decrescente preservando ordem de
  submissão em empates) mantendo a ordenação original dos resultados no relatório.
- Política de retry com backoff exponencial e jitter determinístico opcional.
- Timeout por tarefa (`StormTask.timeout_s` / `default_task_timeout_s`) e deadline
  global da rajada (`global_timeout_s`), além de modo `fail_fast=True` com cancelamento
  limpo de tarefas pendentes ou em andamento.
- Workers síncronos executados via `asyncio.to_thread` + `asyncio.wait_for` para nunca
  bloquear o event loop; workers assíncronos executados via `asyncio.wait_for`.
- Blindagem Zero-Trust via `HeimdallSanitizer`: bloqueio preventivo de payloads com
  SQLi/NoSQLi/path traversal antes da execução, redação de PII/segredos em entradas,
  saídas e mensagens de erro, e publicação canônica do evento `thor.storm.completed`
  no `MercurioEventBus` (`source="thor"`).
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import math
import re
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import EventPriority, MercurioEventBus, PantheonEvent

WorkerFn = Callable[..., Any]

_WORKER_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,62}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_PATH_TRAVERSAL_RE = re.compile(r"(?:\.\./|\.\.\\)")
_THREAT_NEUTRALIZE_RE = re.compile(
    r"""(?i)(drop\s+table|truncate\s+table|union\s+(?:all\s+)?select|['"]?\s*or\s+['"]?1['"]?\s*=\s*['"]?1|\.\./|\.\.\\|\.\.|;\s*--|\$where|\$ne|\$gt|\$gte|\$lt|\$lte|\$regex|\$expr|\$function)"""
)
_MAX_EVENT_ERRORS = 50
_MAX_SANITIZE_DEPTH = 32


def _normalize_sets_for_heimdall(value: Any, *, _depth: int = 0) -> Any:
    """Converte set/frozenset em listas para garantir inspeção completa pelo HeimdallSanitizer."""
    if _depth > _MAX_SANITIZE_DEPTH:
        return value
    if isinstance(value, (set, frozenset)):
        return [_normalize_sets_for_heimdall(item, _depth=_depth + 1) for item in sorted(value, key=str)]
    if isinstance(value, Mapping):
        return {k: _normalize_sets_for_heimdall(v, _depth=_depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_sets_for_heimdall(item, _depth=_depth + 1) for item in value]
    if isinstance(value, tuple):
        return tuple(_normalize_sets_for_heimdall(item, _depth=_depth + 1) for item in value)
    return value


def _is_strict_int(value: Any) -> bool:
    """Retorna True somente para inteiros puros (rejeitando `bool`)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    """Retorna True somente para int/float finitos (rejeitando `bool`, `NaN` e `Inf`)."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _validate_worker_name(name: Any) -> str:
    """Valida nome de worker contra vazio, caracteres de controle e path traversal."""
    if not isinstance(name, str):
        raise ValueError(f"Nome do worker deve ser string; recebido {type(name).__name__}.")
    clean = name.strip()
    if not clean or ".." in clean or not _WORKER_NAME_RE.match(clean):
        raise ValueError(
            f"Nome de worker inválido '{name}': use 1-63 caracteres [A-Za-z0-9_.:-] sem path traversal."
        )
    return clean


class StormTask(BaseModel):
    """Unidade atômica de trabalho disparada em rajada pelo orquestrador THOR."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    task_id: str = Field(..., min_length=1, description="Identificador da tarefa na rajada.")
    name: str = Field(..., min_length=1, description="Nome lógico da tarefa ou worker alvo.")
    payload: dict[str, Any] = Field(
        default_factory=dict,
        description="Dados de entrada da tarefa (validados e sanitizados via Heimdall).",
    )
    timeout_s: float | None = Field(
        default=None,
        gt=0.0,
        description="Timeout máximo por tentativa em segundos (finito > 0).",
    )
    max_retries: int = Field(
        default=0,
        ge=0,
        le=5,
        description="Número máximo de retentativas adicionais após falha (0..5).",
    )
    priority: int = Field(
        default=0,
        description="Prioridade inteira de despacho (valores maiores iniciam primeiro).",
    )

    @field_validator("task_id", "name")
    @classmethod
    def _validate_required_labels(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Campo obrigatório não pode ser vazio.")
        if _CONTROL_CHAR_RE.search(stripped):
            raise ValueError("Caracteres de controle não são permitidos em identificadores.")
        return stripped

    @field_validator("timeout_s", mode="before")
    @classmethod
    def _reject_bool_timeout(cls, value: Any) -> Any:
        if value is None:
            return None
        if not _is_finite_number(value):
            raise ValueError("timeout_s deve ser um número finito maior que zero (não bool).")
        return float(value)

    @field_validator("max_retries", "priority", mode="before")
    @classmethod
    def _reject_non_strict_int(cls, value: Any) -> Any:
        if not _is_strict_int(value):
            raise ValueError("Campo inteiro não aceita bool ou valores não inteiros.")
        return value


class StormTaskResult(BaseModel):
    """Resultado consolidado de execução de uma única `StormTask`."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    task_id: str
    name: str
    succeeded: bool
    attempts: int = Field(..., ge=0)
    output: Any = None
    error: str | None = None
    timed_out: bool = False
    cancelled: bool = False
    duration_ms: float = Field(default=0.0, ge=0.0)


class StormExecutionReport(BaseModel):
    """Relatório agregado de uma rajada (*fan-out / fan-in*) executada pelo THOR.

    Invariante de contadores:
    - `total_tasks == len(results)`
    - `succeeded_tasks + failed_tasks == total_tasks`
    - `timed_out_tasks` e `cancelled_tasks` contabilizam, respectivamente, as tarefas
      cujo resultado registrou `timed_out=True` e `cancelled=True`.
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    storm_id: str = Field(default_factory=lambda: f"storm-{uuid4().hex[:12]}")
    project_id: str
    correlation_id: str
    total_tasks: int = Field(..., ge=0)
    succeeded_tasks: int = Field(..., ge=0)
    failed_tasks: int = Field(..., ge=0)
    timed_out_tasks: int = Field(..., ge=0)
    cancelled_tasks: int = Field(..., ge=0)
    max_concurrency: int = Field(..., ge=1)
    duration_ms: float = Field(..., ge=0.0)
    results: list[StormTaskResult] = Field(default_factory=list)
    event_published: bool = False


@runtime_checkable
class ThorAgentProtocol(Protocol):
    """Contrato formal do agente THOR (Orquestração Paralela Massiva / Fan-Out)."""

    def register_worker(self, name: str, fn: Callable[..., Any]) -> None: ...

    async def strike(
        self,
        tasks: list[StormTask],
        *,
        worker_name: str | None = None,
        worker_fn: Callable[..., Any] | None = None,
        max_concurrency: int = 5,
        global_timeout_s: float | None = None,
        fail_fast: bool = False,
        bus: MercurioEventBus | None = None,
        project_id: str = "pantheon-io",
        correlation_id: str | None = None,
    ) -> StormExecutionReport: ...

    def recent_storms(self, limit: int = 20) -> list[StormExecutionReport]: ...


class ThorStormOrchestrator:
    """Implementação concreta do agente THOR para execução paralela massiva Zero-Trust."""

    def __init__(
        self,
        *,
        bus: MercurioEventBus | None = None,
        sanitizer: HeimdallSanitizer | None = None,
        backoff_base_s: float = 0.05,
        backoff_max_s: float = 2.0,
        jitter_ratio: float = 0.0,
        jitter_seed: int | None = None,
        default_task_timeout_s: float | None = None,
        max_history: int = 100,
    ) -> None:
        if not _is_finite_number(backoff_base_s) or float(backoff_base_s) < 0.0:
            raise ValueError("backoff_base_s deve ser um número finito >= 0.")
        if not _is_finite_number(backoff_max_s) or float(backoff_max_s) < 0.0:
            raise ValueError("backoff_max_s deve ser um número finito >= 0.")
        if float(backoff_max_s) < float(backoff_base_s):
            raise ValueError("backoff_max_s não pode ser menor que backoff_base_s.")
        if not _is_finite_number(jitter_ratio) or not (0.0 <= float(jitter_ratio) <= 1.0):
            raise ValueError("jitter_ratio deve ser um número finito entre 0.0 e 1.0.")
        if jitter_seed is not None and not _is_strict_int(jitter_seed):
            raise ValueError("jitter_seed deve ser um inteiro estrito ou None.")
        if default_task_timeout_s is not None and (
            not _is_finite_number(default_task_timeout_s) or float(default_task_timeout_s) <= 0.0
        ):
            raise ValueError("default_task_timeout_s deve ser um número finito > 0.")
        if not _is_strict_int(max_history) or max_history < 1:
            raise ValueError("max_history deve ser um inteiro estrito >= 1.")

        self.bus: MercurioEventBus | None = bus
        self.sanitizer: HeimdallSanitizer = sanitizer or HeimdallSanitizer()
        self.backoff_base_s: float = float(backoff_base_s)
        self.backoff_max_s: float = float(backoff_max_s)
        self.jitter_ratio: float = float(jitter_ratio)
        self.jitter_seed: int | None = jitter_seed
        self.default_task_timeout_s: float | None = (
            float(default_task_timeout_s) if default_task_timeout_s is not None else None
        )
        self._max_history: int = max_history
        self._workers: dict[str, WorkerFn] = {}
        self._history: deque[StormExecutionReport] = deque(maxlen=self._max_history)

    def register_worker(self, name: str, fn: Callable[..., Any]) -> None:
        """Registra um worker síncrono ou assíncrono identificado por `name`."""
        clean_name = _validate_worker_name(name)
        if not callable(fn):
            raise TypeError(f"Worker '{clean_name}' precisa ser callable.")
        self._workers[clean_name] = fn

    def unregister_worker(self, name: str) -> bool:
        """Remove um worker previamente registrado pelo nome."""
        if not isinstance(name, str):
            return False
        return self._workers.pop(name.strip(), None) is not None

    def list_workers(self) -> list[str]:
        """Retorna os nomes dos workers registrados em ordem determinística."""
        return sorted(self._workers.keys())

    def recent_storms(self, limit: int = 20) -> list[StormExecutionReport]:
        """Retorna cópias defensivas dos relatórios recentes armazenados no histórico circular."""
        if not _is_strict_int(limit):
            raise ValueError("limit deve ser um inteiro estrito.")
        if limit <= 0:
            return []
        return [item.model_copy(deep=True) for item in list(self._history)[-limit:]]

    def compute_backoff_delay(
        self,
        attempt: int,
        *,
        task_id: str = "",
        backoff_base_s: float | None = None,
    ) -> float:
        """Calcula o atraso de backoff exponencial com jitter determinístico opcional.

        `attempt` é o número da tentativa que acabou de falhar (1-indexed).
        """
        if not _is_strict_int(attempt) or attempt < 1:
            raise ValueError("attempt deve ser um inteiro estrito >= 1.")
        raw_base = self.backoff_base_s if backoff_base_s is None else backoff_base_s
        if not _is_finite_number(raw_base) or float(raw_base) < 0.0:
            raise ValueError("backoff_base_s deve ser um número finito >= 0.")
        base = float(raw_base)
        if base == 0.0:
            return 0.0

        exponent = attempt - 1
        if self.backoff_max_s >= base and exponent > 60:
            capped = self.backoff_max_s
        else:
            try:
                exponential = base * (2 ** min(exponent, 60))
            except OverflowError:
                exponential = self.backoff_max_s
            capped = (
                min(self.backoff_max_s, exponential)
                if self.backoff_max_s >= base
                else exponential
            )
        if self.jitter_ratio <= 0.0:
            return round(capped, 6)

        seed_token = "thor-default" if self.jitter_seed is None else str(self.jitter_seed)
        digest = hashlib.sha256(f"{seed_token}:{task_id}:{attempt}".encode("utf-8")).digest()
        unit_interval = int.from_bytes(digest[:8], "big") / float((1 << 64) - 1)
        jitter = capped * self.jitter_ratio * unit_interval
        total = capped + jitter
        if self.backoff_max_s >= base:
            total = min(self.backoff_max_s, total)
        return round(total, 6)

    def _sanitize_text_safe(self, raw: str, *, max_len: int = 512) -> str:
        """Remove controle, redige PII/segredos e neutraliza ameaças Heimdall (fail-closed)."""
        cleaned = _CONTROL_CHAR_RE.sub("", str(raw or "")).strip()
        if not cleaned:
            return ""
        cleaned, _ = self.sanitizer.sanitize_text(cleaned)
        if self.sanitizer.detect_threats(cleaned, path="diagnostic"):
            cleaned = _THREAT_NEUTRALIZE_RE.sub("[redacted]", cleaned)
        cleaned = _PATH_TRAVERSAL_RE.sub("[blocked_traversal]", cleaned)
        if self.sanitizer.detect_threats(cleaned, path="diagnostic"):
            return "[redacted_threat]"
        return cleaned[:max_len]

    def _sanitize_output(
        self,
        value: Any,
        *,
        _seen: set[int] | None = None,
        _depth: int = 0,
    ) -> Any:
        """Sanitiza recursivamente saídas de workers com proteção contra ciclos, PII em chaves e ameaças."""
        if _depth > _MAX_SANITIZE_DEPTH:
            return "[max_depth_reached]"
        if value is None or isinstance(value, bool) or isinstance(value, int):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else str(value)
        if isinstance(value, str):
            return self._sanitize_text_safe(value, max_len=2048)

        seen = _seen if _seen is not None else set()
        obj_id = id(value)
        if obj_id in seen:
            return "[cyclic_ref]"

        if isinstance(value, Mapping):
            seen.add(obj_id)
            try:
                sanitized_map: dict[str, Any] = {}
                for k, v in value.items():
                    safe_key = self._sanitize_text_safe(str(k), max_len=256) or "key"
                    sanitized_map[safe_key] = self._sanitize_output(
                        v, _seen=seen, _depth=_depth + 1
                    )
                if _depth == 0:
                    report = self.sanitizer.sanitize_payload(sanitized_map)
                    if report.blocked:
                        return {"redacted_output": "[redacted_threat]"}
                    return report.sanitized_data
                return sanitized_map
            finally:
                seen.discard(obj_id)

        if isinstance(value, (list, tuple, set, frozenset)):
            seen.add(obj_id)
            try:
                items = sorted(value, key=str) if isinstance(value, (set, frozenset)) else value
                return [
                    self._sanitize_output(item, _seen=seen, _depth=_depth + 1)
                    for item in items
                ]
            finally:
                seen.discard(obj_id)

        return self._sanitize_text_safe(repr(value), max_len=512)

    @staticmethod
    def _is_async_callable(fn: WorkerFn) -> bool:
        if inspect.iscoroutinefunction(fn):
            return True
        call_attr = getattr(fn, "__call__", None)
        return inspect.iscoroutinefunction(call_attr)

    @staticmethod
    def _build_worker_args(fn: WorkerFn, task: StormTask, attempt: int) -> tuple[Any, ...]:
        """Adapta argumentos ao worker sem sobrescrever parâmetros opcionais não relacionados."""
        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError):
            return (task,)

        params = list(sig.parameters.values())
        positional = [
            p
            for p in params
            if p.kind
            in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            )
        ]
        required_pos = [p for p in positional if p.default is inspect.Parameter.empty]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)

        if len(required_pos) >= 2:
            return (task, attempt)
        if len(positional) >= 2 and positional[1].name in {"attempt", "attempt_num", "retry"}:
            return (task, attempt)
        if len(positional) == 0 and not has_varargs:
            return ()
        return (task,)

    async def _invoke_worker_once(
        self,
        fn: WorkerFn,
        task: StormTask,
        attempt: int,
        timeout_s: float | None,
    ) -> Any:
        """Executa uma única tentativa de worker (async ou sync via `to_thread`) com `wait_for`."""
        args = self._build_worker_args(fn, task, attempt)

        if self._is_async_callable(fn):
            coro = fn(*args)
            if timeout_s is not None:
                return await asyncio.wait_for(coro, timeout=timeout_s)
            return await coro

        started = time.monotonic()
        thread_coro = asyncio.to_thread(fn, *args)
        if timeout_s is not None:
            raw_outcome = await asyncio.wait_for(thread_coro, timeout=timeout_s)
        else:
            raw_outcome = await thread_coro

        if inspect.isawaitable(raw_outcome):
            if timeout_s is not None:
                elapsed = time.monotonic() - started
                remaining = timeout_s - elapsed
                if remaining <= 0.0:
                    if inspect.iscoroutine(raw_outcome):
                        raw_outcome.close()
                    raise TimeoutError("worker_awaitable_timeout")
                return await asyncio.wait_for(raw_outcome, timeout=remaining)
            return await raw_outcome

        return raw_outcome

    def _resolve_workers_for_tasks(
        self,
        tasks: Sequence[StormTask],
        *,
        worker_name: str | None,
        worker_fn: WorkerFn | None,
    ) -> list[WorkerFn]:
        """Resolve e valida o worker de cada tarefa ANTES de disparar a rajada."""
        if worker_name is not None and worker_fn is not None:
            raise ValueError("Informe apenas 'worker_name' ou 'worker_fn', nunca ambos.")

        if worker_fn is not None:
            if not callable(worker_fn):
                raise TypeError("worker_fn precisa ser callable.")
            return [worker_fn for _ in tasks]

        if worker_name is not None:
            clean_name = _validate_worker_name(worker_name)
            if clean_name not in self._workers:
                raise KeyError(f"Worker '{clean_name}' não registrado no agente THOR.")
            resolved = self._workers[clean_name]
            return [resolved for _ in tasks]

        if not tasks:
            return []

        resolved_list: list[WorkerFn] = []
        missing: list[str] = []
        for task in tasks:
            candidate = self._workers.get(task.name)
            if candidate is None:
                missing.append(task.name)
            else:
                resolved_list.append(candidate)

        if missing:
            unique_missing = sorted(set(missing))
            raise ValueError(
                f"Worker não especificado e tarefas sem worker registrado: {', '.join(unique_missing)}."
            )
        return resolved_list

    def _validate_strike_inputs(
        self,
        tasks: Sequence[StormTask],
        *,
        max_concurrency: int,
        global_timeout_s: float | None,
        fail_fast: bool,
        project_id: str,
        correlation_id: str | None,
        backoff_base_s: float | None,
    ) -> tuple[str, str, float]:
        """Valida integralmente parâmetros da rajada antes de iniciar qualquer execução."""
        if isinstance(tasks, (str, bytes, bytearray)) or not isinstance(tasks, Sequence):
            raise TypeError("tasks deve ser uma sequência de instâncias StormTask.")
        for idx, item in enumerate(tasks):
            if not isinstance(item, StormTask):
                raise TypeError(
                    f"tasks[{idx}] deve ser uma instância de StormTask; recebido {type(item).__name__}."
                )

        if not _is_strict_int(max_concurrency) or max_concurrency < 1:
            raise ValueError("max_concurrency deve ser um inteiro estrito >= 1 (bool não permitido).")

        effective_backoff = self.backoff_base_s if backoff_base_s is None else backoff_base_s
        if not _is_finite_number(effective_backoff) or float(effective_backoff) < 0.0:
            raise ValueError("backoff_base_s deve ser um número finito >= 0.")

        if global_timeout_s is not None and (
            not _is_finite_number(global_timeout_s) or float(global_timeout_s) <= 0.0
        ):
            raise ValueError("global_timeout_s deve ser um número finito > 0.")

        if not isinstance(fail_fast, bool):
            raise ValueError("fail_fast deve ser um booleano.")

        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id deve ser uma string não vazia.")
        clean_project = project_id.strip()
        if _CONTROL_CHAR_RE.search(clean_project):
            raise ValueError("project_id contém caracteres de controle proibidos.")
        if self.sanitizer.detect_threats(clean_project, path="project_id"):
            raise ValueError("project_id contém padrão bloqueado pelo Heimdall.")
        clean_project, _ = self.sanitizer.sanitize_text(clean_project)

        if correlation_id is not None:
            if not isinstance(correlation_id, str) or len(correlation_id.strip()) < 8:
                raise ValueError("correlation_id deve ser uma string com pelo menos 8 caracteres.")
            clean_corr = correlation_id.strip()
            if _CONTROL_CHAR_RE.search(clean_corr):
                raise ValueError("correlation_id contém caracteres de controle proibidos.")
            if self.sanitizer.detect_threats(clean_corr, path="correlation_id"):
                raise ValueError("correlation_id contém padrão bloqueado pelo Heimdall.")
            sanitized_corr, corr_pii = self.sanitizer.sanitize_text(clean_corr)
            if corr_pii or len(sanitized_corr.strip()) < 8:
                clean_corr = f"thor-{uuid4().hex[:12]}"
            else:
                clean_corr = sanitized_corr.strip()
        else:
            clean_corr = str(uuid4())

        return clean_project, clean_corr, float(effective_backoff)

    @staticmethod
    def _resolve_event_priority(
        total_tasks: int,
        succeeded_tasks: int,
        failed_tasks: int,
    ) -> EventPriority:
        if failed_tasks == 0:
            return "normal"
        if total_tasks > 0 and succeeded_tasks == 0:
            return "critical"
        return "high"

    async def strike(
        self,
        tasks: list[StormTask],
        *,
        worker_name: str | None = None,
        worker_fn: Callable[..., Any] | None = None,
        max_concurrency: int = 5,
        global_timeout_s: float | None = None,
        fail_fast: bool = False,
        bus: MercurioEventBus | None = None,
        project_id: str = "pantheon-io",
        correlation_id: str | None = None,
        backoff_base_s: float | None = None,
    ) -> StormExecutionReport:
        """Dispara uma rajada paralela controlada com retries, timeouts, Heimdall e Mercúrio."""
        clean_project, effective_corr, effective_backoff = self._validate_strike_inputs(
            tasks,
            max_concurrency=max_concurrency,
            global_timeout_s=global_timeout_s,
            fail_fast=fail_fast,
            project_id=project_id,
            correlation_id=correlation_id,
            backoff_base_s=backoff_base_s,
        )
        resolved_workers = self._resolve_workers_for_tasks(
            tasks,
            worker_name=worker_name,
            worker_fn=worker_fn,
        )

        storm_id = f"storm-{uuid4().hex[:12]}"
        storm_started = time.monotonic()
        global_deadline = (
            storm_started + float(global_timeout_s) if global_timeout_s is not None else None
        )

        ordered_results: list[StormTaskResult] = []
        if tasks:
            semaphore = asyncio.Semaphore(max_concurrency)
            abort_event = asyncio.Event()
            abort_mode: list[Literal["fail_fast", "global_timeout"] | None] = [None]

            # Despacho por prioridade decrescente preservando ordem original em empates
            dispatch_indices = sorted(
                range(len(tasks)),
                key=lambda idx: (-tasks[idx].priority, idx),
            )

            trackers: dict[int, dict[str, Any]] = {}
            results_by_index: dict[int, StormTaskResult] = {}

            async def _execute_one(idx: int) -> tuple[int, StormTaskResult]:
                task = tasks[idx]
                worker = resolved_workers[idx]
                tracker = trackers[idx]
                task_started = time.monotonic()
                tracker["started_at"] = task_started

                safe_task_id = self._sanitize_text_safe(task.task_id, max_len=128) or f"task-{idx}"
                safe_task_name = self._sanitize_text_safe(task.name, max_len=128) or "worker"

                if abort_event.is_set():
                    elapsed_ms = round(max(0.0, (time.monotonic() - task_started) * 1000.0), 3)
                    reason = (
                        "cancelled_by_global_timeout"
                        if abort_mode[0] == "global_timeout"
                        else "cancelled_by_fail_fast"
                    )
                    return idx, StormTaskResult(
                        task_id=safe_task_id,
                        name=safe_task_name,
                        succeeded=False,
                        attempts=0,
                        error=reason,
                        timed_out=False,
                        cancelled=True,
                        duration_ms=elapsed_ms,
                    )

                # Portão Heimdall de entrada: bloqueia SQLi/NoSQLi/path traversal ANTES de executar
                id_threats = self.sanitizer.detect_threats(task.task_id, path="task_id")
                name_threats = self.sanitizer.detect_threats(task.name, path="task_name")
                normalized_payload = _normalize_sets_for_heimdall(task.payload)
                payload_report = self.sanitizer.sanitize_payload(normalized_payload)
                combined_blocks = list(id_threats) + list(name_threats) + list(payload_report.block_reasons)

                if payload_report.blocked or combined_blocks:
                    safe_reasons = [
                        self._sanitize_text_safe(item, max_len=128) for item in combined_blocks
                    ]
                    elapsed_ms = round(max(0.0, (time.monotonic() - task_started) * 1000.0), 3)
                    return idx, StormTaskResult(
                        task_id=safe_task_id,
                        name=safe_task_name,
                        succeeded=False,
                        attempts=0,
                        output=None,
                        error=f"heimdall_blocked:{','.join(safe_reasons)}",
                        timed_out=False,
                        cancelled=False,
                        duration_ms=elapsed_ms,
                    )

                sanitized_payload = (
                    dict(payload_report.sanitized_data)
                    if isinstance(payload_report.sanitized_data, Mapping)
                    else {}
                )
                sanitized_task = task.model_copy(
                    update={
                        "task_id": safe_task_id,
                        "name": safe_task_name,
                        "payload": sanitized_payload,
                    }
                )

                max_attempts = task.max_retries + 1
                per_task_timeout = (
                    task.timeout_s if task.timeout_s is not None else self.default_task_timeout_s
                )
                last_error: str | None = None
                last_timed_out = False

                for attempt in range(1, max_attempts + 1):
                    if abort_event.is_set():
                        elapsed_ms = round(max(0.0, (time.monotonic() - task_started) * 1000.0), 3)
                        is_global = abort_mode[0] == "global_timeout"
                        return idx, StormTaskResult(
                            task_id=safe_task_id,
                            name=safe_task_name,
                            succeeded=False,
                            attempts=tracker["attempts"],
                            error="global_timeout_exceeded" if is_global else "cancelled_by_fail_fast",
                            timed_out=bool(is_global and tracker["started"]),
                            cancelled=True,
                            duration_ms=elapsed_ms,
                        )

                    if global_deadline is not None and time.monotonic() >= global_deadline:
                        elapsed_ms = round(max(0.0, (time.monotonic() - task_started) * 1000.0), 3)
                        was_started = bool(tracker["started"])
                        return idx, StormTaskResult(
                            task_id=safe_task_id,
                            name=safe_task_name,
                            succeeded=False,
                            attempts=tracker["attempts"],
                            error="global_timeout_exceeded"
                            if was_started
                            else "cancelled_by_global_timeout",
                            timed_out=was_started,
                            cancelled=True,
                            duration_ms=elapsed_ms,
                        )

                    async with semaphore:
                        if abort_event.is_set():
                            elapsed_ms = round(
                                max(0.0, (time.monotonic() - task_started) * 1000.0), 3
                            )
                            is_global = abort_mode[0] == "global_timeout"
                            return idx, StormTaskResult(
                                task_id=safe_task_id,
                                name=safe_task_name,
                                succeeded=False,
                                attempts=tracker["attempts"],
                                error="global_timeout_exceeded"
                                if (is_global and tracker["started"])
                                else (
                                    "cancelled_by_global_timeout"
                                    if is_global
                                    else "cancelled_by_fail_fast"
                                ),
                                timed_out=bool(is_global and tracker["started"]),
                                cancelled=True,
                                duration_ms=elapsed_ms,
                            )

                        attempt_timeout = per_task_timeout
                        bounded_by_global = False
                        if global_deadline is not None:
                            remaining_global = global_deadline - time.monotonic()
                            if remaining_global <= 0.0:
                                elapsed_ms = round(
                                    max(0.0, (time.monotonic() - task_started) * 1000.0), 3
                                )
                                was_started = bool(tracker["started"])
                                return idx, StormTaskResult(
                                    task_id=safe_task_id,
                                    name=safe_task_name,
                                    succeeded=False,
                                    attempts=tracker["attempts"],
                                    error="global_timeout_exceeded"
                                    if was_started
                                    else "cancelled_by_global_timeout",
                                    timed_out=was_started,
                                    cancelled=True,
                                    duration_ms=elapsed_ms,
                                )
                            if attempt_timeout is None or remaining_global < attempt_timeout:
                                attempt_timeout = remaining_global
                                bounded_by_global = True

                        tracker["started"] = True
                        tracker["attempts"] = attempt

                        try:
                            raw_output = await self._invoke_worker_once(
                                worker,
                                sanitized_task,
                                attempt,
                                attempt_timeout,
                            )
                            sanitized_output = self._sanitize_output(raw_output)
                            elapsed_ms = round(
                                max(0.0, (time.monotonic() - task_started) * 1000.0), 3
                            )
                            return idx, StormTaskResult(
                                task_id=safe_task_id,
                                name=safe_task_name,
                                succeeded=True,
                                attempts=attempt,
                                output=sanitized_output,
                                error=None,
                                timed_out=False,
                                cancelled=False,
                                duration_ms=elapsed_ms,
                            )
                        except TimeoutError:
                            if bounded_by_global and (
                                global_deadline is not None and time.monotonic() >= global_deadline
                            ):
                                elapsed_ms = round(
                                    max(0.0, (time.monotonic() - task_started) * 1000.0), 3
                                )
                                return idx, StormTaskResult(
                                    task_id=safe_task_id,
                                    name=safe_task_name,
                                    succeeded=False,
                                    attempts=attempt,
                                    error="global_timeout_exceeded",
                                    timed_out=True,
                                    cancelled=True,
                                    duration_ms=elapsed_ms,
                                )
                            last_timed_out = True
                            timeout_label = (
                                f"{per_task_timeout:.3f}s"
                                if per_task_timeout is not None
                                else "limit"
                            )
                            last_error = f"task_timeout_after_{timeout_label}"
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            last_timed_out = False
                            last_error = self._sanitize_text_safe(f"{type(exc).__name__}: {exc}")

                    # Backoff exponencial fora do semáforo para não reter slots durante espera
                    if attempt < max_attempts:
                        delay = self.compute_backoff_delay(
                            attempt,
                            task_id=safe_task_id,
                            backoff_base_s=effective_backoff,
                        )
                        if global_deadline is not None:
                            remaining_global = global_deadline - time.monotonic()
                            if remaining_global <= 0.0:
                                elapsed_ms = round(
                                    max(0.0, (time.monotonic() - task_started) * 1000.0), 3
                                )
                                return idx, StormTaskResult(
                                    task_id=safe_task_id,
                                    name=safe_task_name,
                                    succeeded=False,
                                    attempts=attempt,
                                    error="global_timeout_exceeded",
                                    timed_out=True,
                                    cancelled=True,
                                    duration_ms=elapsed_ms,
                                )
                            delay = min(delay, remaining_global)
                        if delay > 0.0:
                            await asyncio.sleep(delay)

                elapsed_ms = round(max(0.0, (time.monotonic() - task_started) * 1000.0), 3)
                return idx, StormTaskResult(
                    task_id=safe_task_id,
                    name=safe_task_name,
                    succeeded=False,
                    attempts=tracker["attempts"],
                    output=None,
                    error=last_error or "task_failed",
                    timed_out=last_timed_out,
                    cancelled=False,
                    duration_ms=elapsed_ms,
                )

            task_to_index: dict[asyncio.Task[tuple[int, StormTaskResult]], int] = {}
            pending: set[asyncio.Task[tuple[int, StormTaskResult]]] = set()

            for idx in dispatch_indices:
                trackers[idx] = {
                    "started": False,
                    "attempts": 0,
                    "started_at": storm_started,
                }
                async_task = asyncio.create_task(_execute_one(idx))
                task_to_index[async_task] = idx
                pending.add(async_task)

            try:
                while pending:
                    wait_timeout: float | None = None
                    if global_deadline is not None:
                        wait_timeout = global_deadline - time.monotonic()
                        if wait_timeout <= 0.0:
                            abort_mode[0] = "global_timeout"
                            abort_event.set()
                            break

                    done, pending = await asyncio.wait(
                        pending,
                        timeout=wait_timeout,
                        return_when=asyncio.FIRST_COMPLETED if fail_fast else asyncio.ALL_COMPLETED,
                    )

                    if not done:
                        abort_mode[0] = "global_timeout"
                        abort_event.set()
                        break

                    trigger_fail_fast = False
                    for finished in done:
                        finished_idx = task_to_index[finished]
                        if finished.cancelled():
                            safe_id = (
                                self._sanitize_text_safe(tasks[finished_idx].task_id, max_len=128)
                                or f"task-{finished_idx}"
                            )
                            safe_name = (
                                self._sanitize_text_safe(tasks[finished_idx].name, max_len=128)
                                or "worker"
                            )
                            elapsed_ms = round(
                                max(
                                    0.0,
                                    (time.monotonic() - trackers[finished_idx]["started_at"]) * 1000.0,
                                ),
                                3,
                            )
                            res = StormTaskResult(
                                task_id=safe_id,
                                name=safe_name,
                                succeeded=False,
                                attempts=trackers[finished_idx]["attempts"],
                                error="task_cancelled",
                                timed_out=False,
                                cancelled=True,
                                duration_ms=elapsed_ms,
                            )
                        else:
                            exc = finished.exception()
                            if exc is not None:
                                safe_id = (
                                    self._sanitize_text_safe(tasks[finished_idx].task_id, max_len=128)
                                    or f"task-{finished_idx}"
                                )
                                safe_name = (
                                    self._sanitize_text_safe(tasks[finished_idx].name, max_len=128)
                                    or "worker"
                                )
                                elapsed_ms = round(
                                    max(
                                        0.0,
                                        (time.monotonic() - trackers[finished_idx]["started_at"]) * 1000.0,
                                    ),
                                    3,
                                )
                                res = StormTaskResult(
                                    task_id=safe_id,
                                    name=safe_name,
                                    succeeded=False,
                                    attempts=trackers[finished_idx]["attempts"],
                                    error=self._sanitize_text_safe(f"{type(exc).__name__}: {exc}"),
                                    timed_out=False,
                                    cancelled=False,
                                    duration_ms=elapsed_ms,
                                )
                            else:
                                _, res = finished.result()
                        results_by_index[finished_idx] = res
                        if fail_fast and not res.succeeded:
                            trigger_fail_fast = True

                    if trigger_fail_fast:
                        abort_mode[0] = "fail_fast"
                        abort_event.set()
                        break
            except BaseException:
                abort_event.set()
                for running in pending:
                    running.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                raise

            if pending:
                if abort_mode[0] is None:
                    abort_mode[0] = "global_timeout"
                abort_event.set()
                for running in pending:
                    running.cancel()
                await asyncio.gather(*pending, return_exceptions=True)

                is_global_timeout = abort_mode[0] == "global_timeout"
                for cancelled_task in pending:
                    c_idx = task_to_index[cancelled_task]
                    if c_idx in results_by_index:
                        continue
                    tracker = trackers[c_idx]
                    safe_id = (
                        self._sanitize_text_safe(tasks[c_idx].task_id, max_len=128)
                        or f"task-{c_idx}"
                    )
                    safe_name = (
                        self._sanitize_text_safe(tasks[c_idx].name, max_len=128)
                        or "worker"
                    )
                    elapsed_ms = round(
                        max(0.0, (time.monotonic() - tracker["started_at"]) * 1000.0),
                        3,
                    )
                    was_started = bool(tracker["started"])
                    results_by_index[c_idx] = StormTaskResult(
                        task_id=safe_id,
                        name=safe_name,
                        succeeded=False,
                        attempts=tracker["attempts"],
                        output=None,
                        error=(
                            "global_timeout_exceeded"
                            if (is_global_timeout and was_started)
                            else (
                                "cancelled_by_global_timeout"
                                if is_global_timeout
                                else "cancelled_by_fail_fast"
                            )
                        ),
                        timed_out=bool(is_global_timeout and was_started),
                        cancelled=True,
                        duration_ms=elapsed_ms,
                    )

            ordered_results = [results_by_index[i] for i in range(len(tasks))]

        total_duration_ms = round(max(0.0, (time.monotonic() - storm_started) * 1000.0), 3)
        total_tasks = len(ordered_results)
        succeeded_tasks = sum(1 for item in ordered_results if item.succeeded)
        failed_tasks = total_tasks - succeeded_tasks
        timed_out_tasks = sum(1 for item in ordered_results if item.timed_out)
        cancelled_tasks = sum(1 for item in ordered_results if item.cancelled)

        effective_bus = bus if bus is not None else self.bus
        event_published = False

        if effective_bus is not None:
            priority = self._resolve_event_priority(total_tasks, succeeded_tasks, failed_tasks)
            all_errors = [
                {
                    "task_id": self._sanitize_text_safe(item.task_id, max_len=128),
                    "name": self._sanitize_text_safe(item.name, max_len=128),
                    "error": self._sanitize_text_safe(item.error or "", max_len=256),
                    "timed_out": item.timed_out,
                    "cancelled": item.cancelled,
                    "attempts": item.attempts,
                }
                for item in ordered_results
                if not item.succeeded
            ]
            sanitized_errors = all_errors[:_MAX_EVENT_ERRORS]
            event = PantheonEvent(
                correlation_id=effective_corr,
                source="thor",
                topic="thor.storm.completed",
                priority=priority,
                project_id=clean_project,
                payload={
                    "storm_id": storm_id,
                    "total_tasks": total_tasks,
                    "succeeded_tasks": succeeded_tasks,
                    "failed_tasks": failed_tasks,
                    "timed_out_tasks": timed_out_tasks,
                    "cancelled_tasks": cancelled_tasks,
                    "max_concurrency": max_concurrency,
                    "fail_fast": fail_fast,
                    "duration_ms": total_duration_ms,
                    "errors": sanitized_errors,
                    "errors_truncated": max(0, len(all_errors) - len(sanitized_errors)),
                },
                metadata={
                    "agent": "thor",
                    "worker_name": worker_name.strip() if isinstance(worker_name, str) else None,
                    "global_timeout_s": global_timeout_s,
                },
            )
            pub_result = await effective_bus.publish(event)
            event_published = bool(pub_result.accepted and not pub_result.blocked)

        report = StormExecutionReport(
            storm_id=storm_id,
            project_id=clean_project,
            correlation_id=effective_corr,
            total_tasks=total_tasks,
            succeeded_tasks=succeeded_tasks,
            failed_tasks=failed_tasks,
            timed_out_tasks=timed_out_tasks,
            cancelled_tasks=cancelled_tasks,
            max_concurrency=max_concurrency,
            duration_ms=total_duration_ms,
            results=ordered_results,
            event_published=event_published,
        )
        self._history.append(report)
        return report

    def health_snapshot(self) -> dict[str, Any]:
        """Retorna telemetria consolidada do estado atual do agente THOR."""
        latest = self._history[-1].model_dump(mode="json") if self._history else None
        return {
            "agent": "thor",
            "registered_workers": self.list_workers(),
            "storms_recorded": len(self._history),
            "max_history": self._max_history,
            "backoff_base_s": self.backoff_base_s,
            "backoff_max_s": self.backoff_max_s,
            "jitter_ratio": self.jitter_ratio,
            "default_task_timeout_s": self.default_task_timeout_s,
            "latest_storm": latest,
        }


__all__ = [
    "StormExecutionReport",
    "StormTask",
    "StormTaskResult",
    "ThorAgentProtocol",
    "ThorStormOrchestrator",
    "WorkerFn",
]
