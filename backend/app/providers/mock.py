"""Zero-cost deterministic mock LLM provider for offline dev & evals."""
from __future__ import annotations

from app.providers.base import LLMProvider, LLMResponse


class MockLLMProvider(LLMProvider):
    def __init__(self, custom_handler=None) -> None:
        self._custom = custom_handler
        self.calls: list[dict] = []

    async def generate(self, role: str, system: str, prompt: str, json_mode: bool = False) -> LLMResponse:
        self.calls.append({"role": role, "prompt": prompt})
        if self._custom:
            return LLMResponse(text=self._custom(role, system, prompt, json_mode), model="mock")
        if "session summary" in system.lower():
            first_line = prompt.splitlines()[0][:120] if prompt else "General chat"
            return LLMResponse(text=f"Discussed: {first_line}.", model="mock", tokens_in=20, tokens_out=12)
        return LLMResponse(
            text=f"[mock:{role}] Processed cleanly ({len(prompt)} chars). Add LLM_API_KEY in backend/.env for live AI replies.",
            model="mock",
            tokens_in=max(1, len(prompt) // 4),
            tokens_out=20,
        )
