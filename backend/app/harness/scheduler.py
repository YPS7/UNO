"""DAG TaskScheduler with concurrency cap, priority queue, dedupe, mutexes, retries & kill switch."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from app.harness.approvals import ApprovalGate
from app.harness.event_bus import EventBus
from app.harness.mutex import MutexManager
from app.harness.store import UnoStore
from app.harness.validator import PlanValidator
from app.harness.watchdog import WatchdogLoop, WatchdogState
from app.schemas import (
    JobEvent,
    ResultPacket,
    TERMINAL_STATUSES,
    TaskPlan,
    TaskSpec,
    TaskStatus,
)

WorkerFn = Callable[[TaskSpec, Callable[[], None], Callable[[str], Awaitable[None]]], Awaitable[ResultPacket]]


@dataclass
class _Entry:
    spec: TaskSpec
    plan_id: str
    status: TaskStatus = TaskStatus.QUEUED
    attempts: int = 0
    result: ResultPacket | None = None
    running_task: asyncio.Task | None = None
    steer_notes: list[str] = field(default_factory=list)
    stuck: bool = False


class TaskScheduler:
    def __init__(
        self,
        store: UnoStore,
        bus: EventBus,
        validator: PlanValidator,
        approvals: ApprovalGate,
        worker_fn: WorkerFn,
        max_concurrent_workers: int = 2,
        watchdog_interval_sec: float = 0.25,
    ) -> None:
        self._store = store
        self._bus = bus
        self._validator = validator
        self._approvals = approvals
        self._worker_fn = worker_fn
        self._max_concurrent = max_concurrent_workers
        self._mutex = MutexManager()
        self._watchdog_state = WatchdogState()
        self._watchdog = WatchdogLoop(
            self._watchdog_state,
            on_stuck=self._handle_stuck,
            interval_sec=watchdog_interval_sec,
        )
        self._entries: dict[str, _Entry] = {}
        self._wake = asyncio.Event()
        self._loop_task: asyncio.Task | None = None
        self._stopped = False
        self._killed = False
        self._max_observed_running = 0

    @property
    def max_observed_running(self) -> int:
        return self._max_observed_running

    def start(self) -> None:
        self._stopped = False
        self._killed = False
        self._watchdog.start()
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.create_task(self._dispatch_loop())

    async def stop(self) -> None:
        self._stopped = True
        self._wake.set()
        await self._watchdog.stop()
        if self._loop_task and not self._loop_task.done():
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass

    def find_active_by_dedupe(self, dedupe_key: str) -> str | None:
        if not dedupe_key:
            return None
        for tid, e in self._entries.items():
            if e.spec.dedupe_key == dedupe_key and e.status not in TERMINAL_STATUSES:
                return tid
        return None

    async def submit_plan(self, plan: TaskPlan) -> list[str]:
        self._validator.validate_plan(plan)
        submitted_ids: list[str] = []
        for spec in plan.tasks:
            if spec.dedupe_key:
                existing = self.find_active_by_dedupe(spec.dedupe_key)
                if existing:
                    submitted_ids.append(existing)
                    continue
            status = TaskStatus.WAITING_DEPS if spec.depends_on else TaskStatus.QUEUED
            entry = _Entry(spec=spec, plan_id=plan.plan_id, status=status)
            self._entries[spec.task_id] = entry
            self._store.save_task(spec, plan.plan_id, status)
            await self._bus.emit(
                JobEvent(
                    type="task.queued",
                    task_id=spec.task_id,
                    session_id=spec.session_id,
                    payload={"title": spec.title, "tier": spec.tier.value, "status": status.value},
                )
            )
            submitted_ids.append(spec.task_id)
        self._killed = False
        self._wake.set()
        return submitted_ids

    def steer(self, task_id: str, instruction: str) -> bool:
        entry = self._entries.get(task_id)
        if not entry or entry.status in TERMINAL_STATUSES:
            return False
        entry.steer_notes.append(instruction)
        return True

    async def cancel_task(self, task_id: str, reason: str = "User cancelled") -> bool:
        entry = self._entries.get(task_id)
        if not entry or entry.status in TERMINAL_STATUSES:
            return False
        entry.status = TaskStatus.CANCELLED
        pkt = ResultPacket(task_id=task_id, status=TaskStatus.CANCELLED, summary=reason)
        entry.result = pkt
        self._store.update_task_status(task_id, TaskStatus.CANCELLED, entry.attempts, pkt)
        if entry.running_task and not entry.running_task.done():
            entry.running_task.cancel()
        self._mutex.release_all(task_id)
        self._watchdog_state.unregister(task_id)
        await self._bus.emit(
            JobEvent(
                type="task.cancelled",
                task_id=task_id,
                session_id=entry.spec.session_id,
                payload={"reason": reason},
            )
        )
        self._wake.set()
        return True

    async def kill_all(self, reason: str = "Global kill switch activated") -> int:
        self._killed = True
        self._approvals.cancel_all()
        count = 0
        for tid, entry in list(self._entries.items()):
            if entry.status not in TERMINAL_STATUSES:
                if await self.cancel_task(tid, reason=reason):
                    count += 1
        return count

    def active_count(self) -> int:
        return sum(1 for e in self._entries.values() if e.status not in TERMINAL_STATUSES)

    def running_count(self) -> int:
        return sum(1 for e in self._entries.values() if e.status in (TaskStatus.RUNNING, TaskStatus.WAITING_APPROVAL))

    def snapshot(self) -> list[dict]:
        return [
            {
                "task_id": e.spec.task_id,
                "title": e.spec.title,
                "tier": e.spec.tier.value,
                "worker_type": e.spec.worker_type,
                "status": e.status.value,
                "attempts": e.attempts,
                "priority": e.spec.priority.value,
                "summary": e.result.summary if e.result else "",
                "session_id": e.spec.session_id,
                "error_fingerprint": e.result.error_fingerprint if e.result else "",
            }
            for e in self._entries.values()
        ]

    def get_entry_result(self, task_id: str) -> ResultPacket | None:
        entry = self._entries.get(task_id)
        return entry.result if entry else None

    async def wait_for(self, task_ids: list[str], timeout: float = 10.0) -> dict[str, ResultPacket]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if all(
                tid in self._entries and self._entries[tid].status in TERMINAL_STATUSES
                for tid in task_ids
            ):
                break
            await asyncio.sleep(0.02)
        return {
            tid: self._entries[tid].result
            for tid in task_ids
            if tid in self._entries and self._entries[tid].result is not None
        }

    def _handle_stuck(self, task_id: str) -> None:
        entry = self._entries.get(task_id)
        if not entry or entry.status in TERMINAL_STATUSES or entry.stuck:
            return
        entry.stuck = True
        if entry.running_task and not entry.running_task.done():
            entry.running_task.cancel()

    async def _dispatch_loop(self) -> None:
        while not self._stopped:
            self._promote_deps()
            if not self._killed:
                self._start_eligible()
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=0.05)
            except asyncio.TimeoutError:
                pass

    def _promote_deps(self) -> None:
        for entry in self._entries.values():
            if entry.status != TaskStatus.WAITING_DEPS:
                continue
            deps = [self._entries.get(d) for d in entry.spec.depends_on]
            if any(d is not None and d.status in (TaskStatus.FAILED, TaskStatus.CANCELLED) for d in deps):
                entry.status = TaskStatus.CANCELLED
                entry.result = ResultPacket(
                    task_id=entry.spec.task_id,
                    status=TaskStatus.CANCELLED,
                    summary="Upstream DAG dependency failed or was cancelled.",
                )
                self._store.update_task_status(entry.spec.task_id, TaskStatus.CANCELLED, entry.attempts, entry.result)
                continue
            if all(d is not None and d.status in (TaskStatus.COMPLETED, TaskStatus.PARTIAL) for d in deps):
                entry.status = TaskStatus.QUEUED
                self._store.update_task_status(entry.spec.task_id, TaskStatus.QUEUED)

    def _start_eligible(self) -> None:
        candidates = [
            e for e in self._entries.values() if e.status in (TaskStatus.QUEUED, TaskStatus.WAITING_LOCK)
        ]
        candidates.sort(key=lambda e: (-e.spec.priority.value, e.spec.task_id))
        for entry in candidates:
            if self.running_count() >= self._max_concurrent:
                break
            if not self._mutex.try_acquire(entry.spec.task_id, entry.spec.locks):
                if entry.status != TaskStatus.WAITING_LOCK:
                    entry.status = TaskStatus.WAITING_LOCK
                    self._store.update_task_status(entry.spec.task_id, TaskStatus.WAITING_LOCK)
                continue
            entry.status = TaskStatus.RUNNING
            cur_running = self.running_count()
            if cur_running > self._max_observed_running:
                self._max_observed_running = cur_running
            entry.running_task = asyncio.create_task(self._execute(entry))

    async def _execute(self, entry: _Entry) -> None:
        spec = entry.spec
        try:
            while entry.attempts < spec.budget.max_attempts and entry.status != TaskStatus.CANCELLED:
                entry.attempts += 1
                entry.stuck = False
                self._store.update_task_status(spec.task_id, TaskStatus.RUNNING, entry.attempts)
                self._watchdog_state.register(spec.task_id, spec.budget.heartbeat_timeout_sec)
                started = time.monotonic()
                await self._bus.emit(
                    JobEvent(
                        type="task.started",
                        task_id=spec.task_id,
                        session_id=spec.session_id,
                        payload={"title": spec.title, "attempt": entry.attempts, "tier": spec.tier.value},
                    )
                )

                def heartbeat() -> None:
                    self._watchdog_state.beat(spec.task_id)

                async def progress(note: str) -> None:
                    heartbeat()
                    await self._bus.emit(
                        JobEvent(
                            type="task.progress",
                            task_id=spec.task_id,
                            session_id=spec.session_id,
                            payload={"note": note},
                        )
                    )

                try:
                    pkt = await asyncio.wait_for(
                        self._worker_fn(spec, heartbeat, progress),
                        timeout=spec.budget.timeout_sec,
                    )
                except asyncio.CancelledError:
                    if entry.stuck:
                        pkt = ResultPacket(
                            task_id=spec.task_id,
                            status=TaskStatus.FAILED,
                            summary="Worker stopped responding (heartbeat timeout); cancelled by watchdog.",
                            error_fingerprint="heartbeat_timeout",
                        )
                        await self._bus.emit(
                            JobEvent(
                                type="task.stuck",
                                task_id=spec.task_id,
                                session_id=spec.session_id,
                                payload={"reason": "heartbeat_timeout"},
                            )
                        )
                        self._finish(entry, TaskStatus.FAILED, pkt, started)
                        return
                    raise
                except asyncio.TimeoutError:
                    pkt = ResultPacket(
                        task_id=spec.task_id,
                        status=TaskStatus.FAILED,
                        summary=f"Task timed out after {spec.budget.timeout_sec}s.",
                        error_fingerprint="wall_timeout",
                    )

                if pkt.status in (TaskStatus.COMPLETED, TaskStatus.PARTIAL, TaskStatus.CANCELLED):
                    self._finish(entry, pkt.status, pkt, started)
                    return

                # Never auto-retry R2/R3 mutating actions (prevents double-send/deploy!)
                if pkt.error_fingerprint == "no_auto_retry_mutating":
                    self._finish(entry, TaskStatus.FAILED, pkt, started)
                    return

                # Identical-error circuit breaker (2x identical -> halt immediately)
                tripped = self._watchdog_state.record_error(spec.task_id, pkt.error_fingerprint or "worker_error")
                if tripped:
                    pkt.summary = f"NEEDS_STRATEGY: Repeated error '{pkt.error_fingerprint}' twice. {pkt.summary}"
                    self._finish(entry, TaskStatus.FAILED, pkt, started)
                    return

                if entry.attempts < spec.budget.max_attempts:
                    entry.status = TaskStatus.RETRYING
                    self._store.record_worker_run(
                        spec.task_id,
                        entry.attempts,
                        "RETRYING",
                        duration_ms=int((time.monotonic() - started) * 1000),
                        error_fingerprint=pkt.error_fingerprint,
                        note=pkt.summary,
                    )
                    await asyncio.sleep(0.05)
                else:
                    self._finish(entry, TaskStatus.FAILED, pkt, started)
                    return
        except asyncio.CancelledError:
            if entry.status != TaskStatus.CANCELLED:
                entry.status = TaskStatus.CANCELLED
                pkt = ResultPacket(task_id=spec.task_id, status=TaskStatus.CANCELLED, summary="Cancelled.")
                entry.result = pkt
                self._store.update_task_status(spec.task_id, TaskStatus.CANCELLED, entry.attempts, pkt)
        finally:
            self._watchdog_state.unregister(spec.task_id)
            self._mutex.release_all(spec.task_id)
            self._wake.set()

    def _finish(self, entry: _Entry, status: TaskStatus, pkt: ResultPacket, started: float) -> None:
        entry.status = status
        entry.result = pkt
        dur = int((time.monotonic() - started) * 1000)
        pkt.metrics["attempts"] = entry.attempts
        pkt.metrics["duration_ms"] = dur
        self._store.update_task_status(entry.spec.task_id, status, entry.attempts, pkt)
        self._store.record_worker_run(
            entry.spec.task_id,
            entry.attempts,
            status.value,
            duration_ms=dur,
            tokens_in=pkt.metrics.get("tokens_in", 0),
            tokens_out=pkt.metrics.get("tokens_out", 0),
            error_fingerprint=pkt.error_fingerprint,
            note=pkt.summary,
        )
        ev_type = {
            TaskStatus.COMPLETED: "task.completed",
            TaskStatus.PARTIAL: "task.partial",
            TaskStatus.FAILED: "task.failed",
            TaskStatus.CANCELLED: "task.cancelled",
        }.get(status, "task.completed")
        asyncio.create_task(
            self._bus.emit(
                JobEvent(
                    type=ev_type,
                    task_id=entry.spec.task_id,
                    session_id=entry.spec.session_id,
                    payload={"title": entry.spec.title, "status": status.value, "summary": pkt.summary},
                )
            )
        )
