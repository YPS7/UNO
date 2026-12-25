"""Secret scrubber for logs, traces, and ResultPackets."""
from __future__ import annotations

import re
from typing import Any

_SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"sk-[0-9A-Za-z\-_]{16,}"),
    re.compile(r"gsk_[0-9A-Za-z\-_]{16,}"),
    re.compile(r"gh[pousr]_[0-9A-Za-z]{20,}"),
    re.compile(r"github_pat_[0-9A-Za-z_]{20,}"),
    re.compile(r"(?i)(api[_-]?key|password|secret|token)\s*[:=]\s*['\"]?([^\s'\",;}]{8,})"),
]


def redact_text(text: str) -> str:
    if not text:
        return text
    out = text
    for pattern in _SECRET_PATTERNS[:-1]:
        out = pattern.sub("[REDACTED]", out)
    out = _SECRET_PATTERNS[-1].sub(lambda m: f"{m.group(1)}=[REDACTED]", out)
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
    return any(tok in lower for tok in ("api_key", "password", "secret", "app_password", "access_token"))
