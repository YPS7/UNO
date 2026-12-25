"""LLM provider abstraction + token-bucket RPM rate limiter."""
from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class LLMResponse:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    model: str = "mock"


class TokenBucketRateLimiter:
    """Simple async RPM limiter protecting free-tier / single API keys from 429 bursts."""

    def __init__(self, max_rpm: int = 12) -> None:
        self._min_interval = 60.0 / max(1, max_rpm)
        self._lock = asyncio.Lock()
        self._last_ts = 0.0

    async def acquire(self) -> None:
        async with self._lock:
            now = time.monotonic()
            wait = self._min_interval - (now - self._last_ts)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_ts = time.monotonic()


class LLMProvider(ABC):
    @abstractmethod
    async def generate(self, role: str, system: str, prompt: str, json_mode: bool = False) -> LLMResponse:
        ...
