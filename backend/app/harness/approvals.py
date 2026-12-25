"""R2/R3 human-in-the-loop ApprovalGate with strict TTL expiry."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from app.harness.event_bus import EventBus
from app.harness.store import UnoStore
from app.schemas import JobEvent, RiskLevel, new_id, utc_now_iso


class ApprovalGate:
    def __init__(self, store: UnoStore, bus: EventBus, default_ttl_sec: float = 900.0) -> None:
        self._store = store
        self._bus = bus
        self._default_ttl_sec = default_ttl_sec
        self._waiters: dict[str, asyncio.Future[str]] = {}
        self._records: dict[str, dict[str, Any]] = {}

    def pending(self) -> list[dict[str, Any]]:
        return [r for r in self._records.values() if r["status"] == "PENDING"]

    async def request_approval(
        self,
        task_id: str,
        session_id: str,
        tool_name: str,
        risk: RiskLevel,
        reason: str,
        args: dict[str, Any],
        ttl_sec: float | None = None,
    ) -> str:
        """Blocks until user approves, denies, or TTL expires. Returns 'APPROVED' | 'DENIED' | 'EXPIRED'."""
        aid = new_id("apr")
        ttl = self._default_ttl_sec if ttl_sec is None else ttl_sec
        now_dt = datetime.now(timezone.utc)
        expires_at = (now_dt + timedelta(seconds=ttl)).isoformat(timespec="seconds").replace("+00:00", "Z")
        record = {
            "id": aid,
            "task_id": task_id,
            "tool_name": tool_name,
            "risk": risk.value,
            "reason": reason,
            "args": args,
            "status": "PENDING",
            "created_at": utc_now_iso(),
            "expires_at": expires_at,
            "resolved_at": None,
        }
        self._records[aid] = record
        self._store.save_approval(record)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[str] = loop.create_future()
        self._waiters[aid] = fut
        await self._bus.emit(
            JobEvent(
                type="task.approval_needed",
                task_id=task_id,
                session_id=session_id,
                payload={"approval": record},
            )
        )
        try:
            decision = await asyncio.wait_for(fut, timeout=ttl)
        except asyncio.TimeoutError:
            decision = "EXPIRED"
            self._finalize(aid, "EXPIRED")
            await self._bus.emit(
                JobEvent(
                    type="approval.expired",
                    task_id=task_id,
                    session_id=session_id,
                    payload={"approval_id": aid, "tool_name": tool_name},
                )
            )
        except asyncio.CancelledError:
            self._finalize(aid, "CANCELLED")
            raise
        finally:
            self._waiters.pop(aid, None)
        return decision

    def resolve(self, approval_id: str, approved: bool) -> dict[str, Any] | None:
        record = self._records.get(approval_id)
        if not record or record["status"] != "PENDING":
            return None
        status = "APPROVED" if approved else "DENIED"
        self._finalize(approval_id, status)
        fut = self._waiters.get(approval_id)
        if fut and not fut.done():
            fut.set_result(status)
        return record

    def _finalize(self, approval_id: str, status: str) -> None:
        record = self._records.get(approval_id)
        if not record:
            return
        record["status"] = status
        record["resolved_at"] = utc_now_iso()
        self._store.save_approval(record)

    def cancel_all(self) -> None:
        for aid, fut in list(self._waiters.items()):
            self._finalize(aid, "CANCELLED")
            if not fut.done():
                fut.cancel()
        self._waiters.clear()
