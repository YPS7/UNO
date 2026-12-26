"""Environment-based configuration for Uno (zero external dependencies)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Settings:
    uno_name: str
    wake_phrase: str
    host: str
    port: int
    access_token: str

    llm_provider: str
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    llm_model_orchestrator: str
    llm_model_light_worker: str
    llm_model_specialist_worker: str

    max_concurrent_workers: int
    max_spawn_depth: int
    max_tasks_per_plan: int
    llm_max_rpm: int
    approval_ttl_seconds: int
    idle_sleep_seconds: int
    sqlite_path: Path
    workspace_dir: Path

    github_token: str
    github_username: str
    gmail_address: str
    gmail_app_password: str
    calendar_ical_url: str

    def model_for_role(self, role: str) -> str:
        mapping = {
            "orchestrator": self.llm_model_orchestrator,
            "light_worker": self.llm_model_light_worker,
            "specialist_worker": self.llm_model_specialist_worker,
        }
        return mapping.get(role) or self.llm_model or "default"

    @classmethod
    def load(cls, env_file: Path | None = None) -> "Settings":
        backend_dir = Path(__file__).resolve().parent.parent
        _load_dotenv(env_file or (backend_dir / ".env"))
        sqlite_raw = os.getenv("SQLITE_PATH", str(backend_dir / "uno.db"))
        ws_raw = os.getenv("LOCAL_WORKSPACE_DIR", str(backend_dir / "sandbox_workspace"))
        cloud_port = os.getenv("PORT", "")
        default_host = "0.0.0.0" if cloud_port else "127.0.0.1"
        resolved_port = int(cloud_port or os.getenv("UNO_PORT", "8787"))
        return cls(
            uno_name=os.getenv("UNO_NAME", "Uno"),
            wake_phrase=os.getenv("UNO_WAKE_PHRASE", "Uno lets work"),
            host=os.getenv("UNO_HOST", default_host),
            port=resolved_port,
            access_token=os.getenv("UNO_ACCESS_TOKEN", ""),
            llm_provider=os.getenv("LLM_PROVIDER", "mock").lower(),
            llm_api_key=os.getenv("LLM_API_KEY", ""),
            llm_base_url=os.getenv("LLM_BASE_URL", ""),
            llm_model=os.getenv("LLM_MODEL", ""),
            llm_model_orchestrator=os.getenv("LLM_MODEL_ORCHESTRATOR", ""),
            llm_model_light_worker=os.getenv("LLM_MODEL_LIGHT_WORKER", ""),
            llm_model_specialist_worker=os.getenv("LLM_MODEL_SPECIALIST_WORKER", ""),
            max_concurrent_workers=max(1, int(os.getenv("MAX_CONCURRENT_WORKERS", "2"))),
            max_spawn_depth=max(1, int(os.getenv("MAX_SPAWN_DEPTH", "2"))),
            max_tasks_per_plan=max(1, int(os.getenv("MAX_TASKS_PER_PLAN", "6"))),
            llm_max_rpm=max(1, int(os.getenv("LLM_MAX_RPM", "12"))),
            approval_ttl_seconds=max(5, int(os.getenv("APPROVAL_TTL_SECONDS", "900"))),
            idle_sleep_seconds=max(10, int(os.getenv("IDLE_SLEEP_SECONDS", "180"))),
            sqlite_path=Path(sqlite_raw),
            workspace_dir=Path(ws_raw),
            github_token=os.getenv("GITHUB_TOKEN", ""),
            github_username=os.getenv("GITHUB_USERNAME", ""),
            gmail_address=os.getenv("GMAIL_ADDRESS", ""),
            gmail_app_password=os.getenv("GMAIL_APP_PASSWORD", ""),
            calendar_ical_url=os.getenv("CALENDAR_ICAL_URL", ""),
        )
