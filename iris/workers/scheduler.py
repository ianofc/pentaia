"""IRIS Async Scheduler: agendador assíncrono de coletas periódicas com publicação no Mercúrio."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from mercurio.bus import MercurioEventBus, PentaEvent

ScanCallable = Callable[[], dict[str, Any] | Awaitable[dict[str, Any]]]


@dataclass(slots=True)
class SchedulerStats:
    runs_completed: int = 0
    runs_failed: int = 0
    events_published: int = 0
    last_run_at: datetime | None = None
    last_error: str | None = None


class IrisAsyncScheduler:
    """Agenda varreduras periódicas do IRIS sem bloquear o event loop."""

    def __init__(
        self,
        scan_fn: ScanCallable,
        *,
        interval_s: float = 300.0,
        bus: MercurioEventBus | None = None,
        project_id: str = "pentaia",
        topic: str = "iris.trends.detected",
    ) -> None:
        self.scan_fn = scan_fn
        self.interval_s = max(0.01, float(interval_s))
        self.bus = bus
        self.project_id = project_id
        self.topic = topic
        self.stats = SchedulerStats()
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    async def run_once(self) -> PentaEvent | None:
        """Executa uma varredura isolada e publica o resultado no `MercurioEventBus`."""
        try:
            raw = self.scan_fn()
            data = await raw if inspect.isawaitable(raw) else raw
            payload = data if isinstance(data, dict) else {"result": data}
            self.stats.runs_completed += 1
            self.stats.last_run_at = datetime.now(timezone.utc)
            self.stats.last_error = None

            event = PentaEvent(
                source="iris",
                target="tas",
                topic=self.topic,
                priority="normal",
                project_id=self.project_id,
                payload={
                    **payload,
                    "summary": str(payload.get("summary") or f"Scheduled IRIS scan #{self.stats.runs_completed}"),
                },
                metadata={"scheduler_run": self.stats.runs_completed},
            )
            if self.bus is not None:
                publish_result = await self.bus.publish(event)
                if publish_result.accepted:
                    self.stats.events_published += 1
                return publish_result.event
            return event
        except Exception as exc:
            self.stats.runs_failed += 1
            self.stats.last_run_at = datetime.now(timezone.utc)
            self.stats.last_error = f"{type(exc).__name__}: {exc}"
            return None

    async def run_loop(self, *, max_iterations: int | None = None) -> SchedulerStats:
        """Executa ciclos periódicos até `stop()` ou atingir `max_iterations`."""
        self._stop_event.clear()
        iterations = 0
        while not self._stop_event.is_set():
            await self.run_once()
            iterations += 1
            if max_iterations is not None and iterations >= max_iterations:
                break
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.interval_s)
            except asyncio.TimeoutError:
                continue
        return self.stats

    def start(self, *, max_iterations: int | None = None) -> asyncio.Task[None]:
        """Inicia o agendador em background como `asyncio.Task`."""
        if self._task is None or self._task.done():
            async def _runner() -> None:
                await self.run_loop(max_iterations=max_iterations)

            self._task = asyncio.create_task(_runner())
        return self._task

    async def stop(self) -> None:
        """Sinaliza parada limpa e aguarda a conclusão da tarefa ativa."""
        self._stop_event.set()
        if self._task is not None:
            await self._task
            self._task = None


async def schedule_periodic_scan(
    scan_fn: ScanCallable,
    *,
    interval_s: float = 300.0,
    bus: MercurioEventBus | None = None,
    project_id: str = "pentaia",
    max_iterations: int = 1,
) -> SchedulerStats:
    """Executa ciclos agendados de coleta IRIS e retorna as estatísticas consolidadas."""
    scheduler = IrisAsyncScheduler(
        scan_fn,
        interval_s=interval_s,
        bus=bus,
        project_id=project_id,
    )
    return await scheduler.run_loop(max_iterations=max_iterations)
