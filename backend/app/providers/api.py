"""Single-key REST adapter for Gemini, OpenAI-compatible (OpenAI/Groq/OpenRouter), and local Ollama."""
from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request

from app.config import Settings
from app.providers.base import LLMProvider, LLMResponse, TokenBucketRateLimiter
from app.providers.mock import MockLLMProvider


class SingleKeyAPIProvider(LLMProvider):
    """Stdlib urllib adapter — drop any single API key into backend/.env and Uno switches live!"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._limiter = TokenBucketRateLimiter(settings.llm_max_rpm)

    async def generate(self, role: str, system: str, prompt: str, json_mode: bool = False) -> LLMResponse:
        await self._limiter.acquire()
        model = self._settings.model_for_role(role)
        provider = self._settings.llm_provider
        return await asyncio.to_thread(self._call_sync, provider, model, system, prompt, json_mode)

    def _call_sync(self, provider: str, model: str, system: str, prompt: str, json_mode: bool) -> LLMResponse:
        s = self._settings
        if provider == "gemini":
            chosen = model if model != "default" else "gemini-2.5-flash"
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{chosen}:generateContent?key={s.llm_api_key}"
            body: dict = {
                "system_instruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            }
            if json_mode:
                body["generationConfig"] = {"responseMimeType": "application/json"}
            data = self._post_json(url, body, {})
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            usage = data.get("usageMetadata", {})
            return LLMResponse(
                text=text,
                tokens_in=usage.get("promptTokenCount", 0),
                tokens_out=usage.get("candidatesTokenCount", 0),
                model=chosen,
            )

        if provider == "ollama":
            base = (s.llm_base_url or "http://127.0.0.1:11434").rstrip("/")
            chosen = model if model != "default" else "llama3.2"
            body = {
                "model": chosen,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "stream": False,
            }
            data = self._post_json(f"{base}/api/chat", body, {})
            return LLMResponse(text=data["message"]["content"], model=chosen)

        # OpenAI-compatible: openrouter / openai / groq / custom base_url
        default_bases = {
            "openrouter": "https://openrouter.ai/api/v1",
            "groq": "https://api.groq.com/openai/v1",
            "openai_compat": "https://api.openai.com/v1",
            "openai": "https://api.openai.com/v1",
        }
        default_models = {
            "openrouter": "openrouter/free",
            "groq": "llama-3.3-70b-versatile",
        }
        base = (s.llm_base_url or default_bases.get(provider, "https://api.openai.com/v1")).rstrip("/")
        chosen = model if model != "default" else default_models.get(provider, "gpt-4o-mini")
        body = {
            "model": chosen,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {s.llm_api_key}"}
        if provider == "openrouter":
            headers["HTTP-Referer"] = "http://localhost:8787"
            headers["X-Title"] = "Uno Local AI Agent"
        data = self._post_json(f"{base}/chat/completions", body, headers)
        text = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})
        return LLMResponse(
            text=text,
            tokens_in=usage.get("prompt_tokens", 0),
            tokens_out=usage.get("completion_tokens", 0),
            model=chosen,
        )

    @staticmethod
    def _post_json(url: str, body: dict, extra_headers: dict[str, str]) -> dict:
        headers = {"Content-Type": "application/json", **extra_headers}
        req = urllib.request.Request(
            url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")[:300]
            raise RuntimeError(f"http_{exc.code}: {detail}") from exc


def build_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "mock":
        return MockLLMProvider()
    if settings.llm_provider == "ollama":
        return SingleKeyAPIProvider(settings)
    if not settings.llm_api_key:
        return MockLLMProvider()
    return SingleKeyAPIProvider(settings)
