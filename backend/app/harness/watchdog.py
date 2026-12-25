"""Deterministic Watchdog enforcing heartbeats, identical-error breaker, and retry caps."""
from __future__ import annotations

import asyncio
import time
from typing import Callable


class WatchdogState:
    def __init__(self) -> None:
        self.last_heartbeat: dict[str, float] = {}
        self.timeout_sec: dict[str, float] = {}
        self.last_error: dict[str, str] = {}
        self.identical_error_count: dict[str, int] = {}

    def register(self, task_id: str, heartbeat_timeout_sec: float) -> None:
        self.last_heartbeat[task_id] = time.monotonic()
        self.timeout_sec[task_id] = heartbeat_timeout_sec

    def beat(self, task_id: str) -> None:
        if task_id in self.last_heartbeat:
            self.last_heartbeat[task_id] = time.monotonic()

    def unregister(self, task_id: str) -> None:
        self.last_heartbeat.pop(task_id, None)
        self.timeout_sec.pop(task_id, None)
        self.last_error.pop(task_id, None)
        self.identical_error_count.pop(task_id, None)

    def record_error(self, task_id: str, fingerprint: str) -> bool:
        """Returns True when the 2-identical-error circuit breaker trips."""
        fp = (fingerprint or "unknown_error").strip().lower()
        if self.last_error.get(task_id) == fp:
            self.identical_error_count[task_id] = self.identical_error_count.get(task_id, 1) + 1
        else:
            self.last_error[task_id] = fp
            self.identical_error_count[task_id] = 1
        return self.identical_error_count[task_id] >= 2

    def check_stale(self) -> list[str]:
        now = time.monotonic()
        stale = []
        for task_id, last in list(self.last_heartbeat.items()):
            if now - last > self.timeout_sec.get(task_id, 20.0):
                stale.append(task_id)
        return stale


class WatchdogLoop:
    def __init__(
        self,
        state: WatchdogState,
        on_stuck: Callable[[str], None],
        interval_sec: float = 0.25,
    ) -> None:
        self._state = state
        self._on_stuck = on_stuck
        self._interval = interval_sec
        self._task: asyncio.Task | None = None
        self._stopped = False

    def start(self) -> None:
        self._stopped = False
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._stopped = True
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        while not self._stopped:
            for tid in self._state.check_stale():
                self._on_stuck(tid)
            await asyncio.sleep(self._interval)
