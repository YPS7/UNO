"""Async in-process EventBus supporting live SSE subscribers & history."""
from __future__ import annotations

import asyncio
from collections import deque
from typing import Awaitable, Callable

from app.schemas import JobEvent

Subscriber = Callable[[JobEvent], Awaitable[None]]


class EventBus:
    def __init__(self, history_size: int = 200) -> None:
        self._subscribers: list[Subscriber] = []
        self._queues: set[asyncio.Queue[JobEvent]] = set()
        self._history: deque[JobEvent] = deque(maxlen=history_size)

    def subscribe(self, fn: Subscriber) -> None:
        self._subscribers.append(fn)

    def add_queue(self, maxsize: int = 100) -> asyncio.Queue[JobEvent]:
        q: asyncio.Queue[JobEvent] = asyncio.Queue(maxsize=maxsize)
        self._queues.add(q)
        return q

    def remove_queue(self, q: asyncio.Queue[JobEvent]) -> None:
        self._queues.discard(q)

    def recent(self, limit: int = 50) -> list[dict]:
        items = list(self._history)[-limit:]
        return [ev.to_dict() for ev in items]

    async def emit(self, event: JobEvent) -> None:
        self._history.append(event)
        for q in list(self._queues):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                try:
                    q.get_nowait()
                    q.put_nowait(event)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    pass
        for sub in list(self._subscribers):
            await sub(event)
