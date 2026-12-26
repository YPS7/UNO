"""Secret scanner & scrubber for logs, traces, ResultPackets, and pre-push git safety."""
from __future__ import annotations

import re
from typing import Any

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z\-_]{20,}")),
    ("openai_or_openrouter_key", re.compile(r"sk-[0-9A-Za-z\-_]{16,}")),
    ("groq_key", re.compile(r"gsk_[0-9A-Za-z\-_]{16,}")),
    ("github_classic_pat", re.compile(r"gh[pousr]_[0-9A-Za-z]{20,}")),
    ("github_fine_pat", re.compile(r"github_pat_[0-9A-Za-z_]{20,}")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("url_credentials", re.compile(r"https?://[^/\s:@]+:[^/\s:@]+@[^\s]+")),
    ("bearer_token", re.compile(r"(?i)bearer\s+[A-Za-z0-9\-._~+/]{24,}=*")),
]

_KV_SECRET_PATTERN = re.compile(
    r"(?i)(api[_-]?key|app[_-]?password|password|secret|access[_-]?token|github[_-]?token)\s*[:=]\s*['\"]?([^\s'\",;}\[\]]{8,})"
)


def find_secrets(text: str) -> list[str]:
    """Returns names of secret types detected inside text (never returns the raw secret)."""
    if not text:
        return []
    hits = [name for name, pat in _SECRET_PATTERNS if pat.search(text)]
    if _KV_SECRET_PATTERN.search(text):
        hits.append("kv_secret_assignment")
    return sorted(set(hits))


def redact_text(text: str) -> str:
    if not text:
        return text
    out = text
    for _, pattern in _SECRET_PATTERNS:
        out = pattern.sub("[REDACTED]", out)
    out = _KV_SECRET_PATTERN.sub(lambda m: f"{m.group(1)}=[REDACTED]", out)
    return out


def redact_obj(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [redact_obj(v) for v in value]
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if _is_secret_key(k) else redact_obj(v)) for k, v in value.items()}
    return value


def _is_secret_key(key: str) -> bool:
    lower = key.lower()
    return any(tok in lower for tok in ("api_key", "password", "secret", "app_password", "access_token", "github_token"))
