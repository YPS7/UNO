"""Shared data contracts for Uno's harness, memory, and companion state."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
import uuid


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


class RiskLevel(str, Enum):
    R0 = "R0"  # Read-only
    R1 = "R1"  # Local reversible write
    R2 = "R2"  # External / stateful mutation (approval required)
    R3 = "R3"  # Destructive / sensitive (explicit approval, zero auto-retry)


class WorkerTier(str, Enum):
    T0 = "T0"  # Orchestrator meta only (no worker spawned)
    T1 = "T1"  # Single or bundled light worker
    T2 = "T2"  # Dedicated specialist worker
    T3 = "T3"  # Multi-node DAG worker group


class TaskStatus(str, Enum):
    QUEUED = "QUEUED"
    WAITING_DEPS = "WAITING_DEPS"
    WAITING_LOCK = "WAITING_LOCK"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    RETRYING = "RETRYING"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class Mood(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    DISPATCHING = "DISPATCHING"
    MONITORING = "MONITORING"
    SPEAKING = "SPEAKING"
    HAPPY = "HAPPY"
    CONCERNED = "CONCERNED"
    ALERT = "ALERT"
    SLEEPY = "SLEEPY"
    GAMING = "GAMING"


class Priority(int, Enum):
    LOW = 1
    NORMAL = 2
    HIGH = 3
    URGENT = 4


TERMINAL_STATUSES = {
    TaskStatus.COMPLETED,
    TaskStatus.PARTIAL,
    TaskStatus.FAILED,
    TaskStatus.CANCELLED,
}


@dataclass
class LockRequest:
    key: str
    mode: str = "shared"  # "shared" | "exclusive"


@dataclass
class TaskBudget:
    max_steps: int = 6
    timeout_sec: float = 45.0
    heartbeat_timeout_sec: float = 20.0
    max_attempts: int = 3
    max_tokens: int = 6000


@dataclass
class SubtaskCall:
    tool_name: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass
class TaskSpec:
    title: str
    tier: WorkerTier
    worker_type: str
    prompt: str
    tool_allowlist: list[str]
    task_id: str = field(default_factory=lambda: new_id("t"))
    session_id: str = ""
    subtasks: list[SubtaskCall] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    locks: list[LockRequest] = field(default_factory=list)
    budget: TaskBudget = field(default_factory=TaskBudget)
    priority: Priority = Priority.NORMAL
    depth: int = 1
    dedupe_key: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TaskPlan:
    mode: str  # "chat" | "direct_meta" | "single" | "bundle" | "dag" | "ask_clarify" | "session_kickoff" | "steer"
    tasks: list[TaskSpec] = field(default_factory=list)
    plan_id: str = field(default_factory=lambda: new_id("plan"))
    user_turn_id: str = ""
    session_id: str = ""
    priority: Priority = Priority.NORMAL
    assistant_reply: str = ""


@dataclass
class ResultPacket:
    task_id: str
    status: TaskStatus
    summary: str
    structured_results: dict[str, Any] = field(default_factory=dict)
    artifacts: list[str] = field(default_factory=list)
    suggested_followup: str = ""
    error_fingerprint: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)

    def word_count(self) -> int:
        return len(self.summary.split())

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        return data


@dataclass
class JobEvent:
    type: str
    task_id: str | None = None
    session_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    event_id: str = field(default_factory=lambda: new_id("ev"))
    ts: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "ts": self.ts,
            "type": self.type,
            "task_id": self.task_id,
            "session_id": self.session_id,
            "payload": self.payload,
        }


@dataclass
class CompanionState:
    name: str
    mood: Mood
    caption: str
    active_jobs: int
    pending_approvals: int
    active_monitors: list[str] = field(default_factory=list)
    current_session_id: str = ""
    muted: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "mood": self.mood.value,
            "caption": self.caption,
            "active_jobs": self.active_jobs,
            "pending_approvals": self.pending_approvals,
            "active_monitors": self.active_monitors,
            "current_session_id": self.current_session_id,
            "muted": self.muted,
        }
