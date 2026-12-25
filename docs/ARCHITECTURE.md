# Architecture — Uno (`software-ai-agent`)
> Created: 2026-12-24 | Updated: 2026-12-24 | Version: 0.2.0-mvp | Status: Ready for Build

## 1. System Overview
The system separates **personality & orchestration** (Main Assistant Agent), **deterministic supervision** (Harness Runtime), **execution** (isolated Sub-Agent Workers), and **presentation** (Web/CLI/PWA now, ESP32-S3 OLED later).

```mermaid
flowchart TB
    subgraph Surfaces ["Client Surfaces (Interchangeable Adapters)"]
        WEB["Web / Mobile PWA\n(Chat + Job Board + Approvals + Virtual OLED)"]
        CLI["CLI / Dev Console\n(Quick Test Harness)"]
        ESP["Future ESP32-S3 Edge\n(OLED + INMP441 + Optional Speaker)"]
    end

    subgraph Brain ["Main Assistant Agent (Orchestrator)"]
        PERSONA["Persona, Mood & Memory"]
        ROUTER["Delegation & Sizing Policy\n(T0 / T1-Bundle / T2 / T3-DAG)"]
        SYNTH["Briefing & Alert Synthesizer\n(Anti-Spam Batcher)"]
    end

    subgraph Harness ["Deterministic Harness Runtime (No LLM)"]
        BUS["Async Event Bus"]
        SCHED["DAG Scheduler & Concurrency Pool"]
        LOCK["Resource Lease / Mutex Manager"]
        WATCH["Supervisor / Watchdog\n(Heartbeats, Timeouts, Circuit Breakers)"]
        GATE["Policy & Approval Gate\n(R0 / R1 / R2 / R3)"]
        STORE[("SQLite State Store\n(Tasks, Runs, Events, Memory, Approvals)")]
    end

    subgraph Workers ["Ephemeral Isolated Sub-Agents"]
        W1["Tier 1: Light / Bundled Worker\n(Fast/Cheap Model, Read-Only)"]
        W2["Tier 2: Specialist Worker\n(Research / Config / Email / Code)"]
        W3["Tier 3: DAG Worker Group\n(Parallel + Verifier/QA Node)"]
    end

    subgraph Tools ["Tool & MCP Layer"]
        MCP["Allow-Listed Tool & MCP Registry\n(Calendar, Mail, Web, Files, Remote Ops)"]
    end

    WEB <-->|REST + WebSocket| BUS
    CLI <-->|WebSocket| BUS
    ESP -.->|Future Same WS Contract| BUS

    BUS <--> Brain
    ROUTER -->|TaskPlan| SCHED
    SCHED --> LOCK
    SCHED --> GATE
    SCHED --> Workers
    Workers --> MCP
    GATE -.->|Blocks R2/R3 Until Approved| MCP
    Workers -->|Heartbeat + Events + ResultPacket| BUS
    WATCH <--> BUS
    BUS <--> STORE
    BUS --> SYNTH
```

---

## 2. Proposed Tech Stack
| Layer | Choice | Rationale |
| --- | --- | --- |
| **Runtime & API** | **Python 3.12 + FastAPI + asyncio + WebSockets** | Clean async concurrency for spawning/monitoring parallel workers, native typing (`pydantic`), best AI/MCP ecosystem. |
| **State Store** | **SQLite** (WAL mode via `aiosqlite` / SQLAlchemy) | Local-first, zero-infra, ACID task/event/memory ledger, trivial backup/reset. |
| **LLM Provider Router** | Single `LLMProvider` interface (`api_key` in `.env`) | MVP routes all logical roles (`orchestrator`, `light_worker`, `specialist_worker`) to **1 configured API key**; future multi-model & `Ollama` drop in via config only. |
| **Tool Protocol** | **MCP-compatible Tool Registry** | Uniform schema, permission tags (`R0`–`R3`), easy future plug-in of Gmail, Calendar, GitHub, SSH ops. |
| **Frontend (Phase C)** | **React + Vite + TypeScript + Tailwind** | Installable PWA (mobile + desktop), live job monitor board, approval cards, virtual 128×64 OLED canvas. |
| **Testing** | **pytest + pytest-asyncio** | Deterministic harness testing with fake/scripted LLM & worker adapters (fast, zero API cost). |
| **Hardware (Phase E)** | **ESP32-S3 N16R8** (`hardware/`) | Deferred until software harness is solid; connects strictly via `/ws/client` contract. |

---

## 3. Core Architectural Subsystems

### 3.1 The 4-Tier Worker Taxonomy
| Tier | Name | Typical Model Class | Tool Access | Max Runtime | Max Steps | Concurrency |
| --- | --- | --- | --- | --- | --- | --- |
| **T0** | Orchestrator Meta | Fast/balanced (main chat) | **Harness meta-tools only** (read queue, spawn, steer, cancel, mood, memory) | Instant | 1–2 | Always responsive |
| **T1** | Light / Bundled Worker | Cheap & fast (`flash` / `mini` / local 7B–8B) | Read-only external tools (`R0`) + note capture (`R1`) | 45 s | 6 | Bundles 1–3 light tasks |
| **T2** | Specialist Worker | Strong (`pro` / reasoning) | Domain-scoped allow-list (`R0`–`R2` gated) | 10 min | 25 | 1 per heavy task |
| **T3** | DAG / Swarm Group | Same logical role mapping (mixed tiers post-MVP) | Explicit per-node allow-list | 30 min | 40/node | Max **2 active workers** in MVP (free-tier safe; raise to 4+ later via `.env`) |

> **Hard Depth Cap:** `MAX_SPAWN_DEPTH = 2` (Main Orchestrator = depth 0 → Worker = depth 1 → optional Helper = depth 2, only if explicitly enabled on a T3 task). Prevents runaway fork bombs.

### 3.2 Worker Lifecycle State Machine
```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> WAITING_DEPS: Has unfinished upstream DAG nodes
    WAITING_DEPS --> QUEUED: All dependencies COMPLETED
    QUEUED --> WAITING_LOCK: Resource mutex busy
    WAITING_LOCK --> QUEUED: Mutex acquired
    QUEUED --> RUNNING: Slot granted by Scheduler
    RUNNING --> WAITING_APPROVAL: Hits R2/R3 tool call
    WAITING_APPROVAL --> RUNNING: Approved
    WAITING_APPROVAL --> CANCELLED: Denied or expired
    RUNNING --> RETRYING: Transient error (attempt < max)
    RETRYING --> RUNNING: Backoff elapsed
    RUNNING --> COMPLETED: Valid ResultPacket returned
    RUNNING --> FAILED: Cap hit / fatal error / watchdog kill
    RUNNING --> CANCELLED: User or Orchestrator cancel
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

### 3.3 Deterministic Supervisor / Watchdog (Circuit Breakers)
Runs purely in Python (`asyncio` loop, **zero LLM tokens**) checking every 2 seconds:
1. **Heartbeat Timeout:** Worker silent > `heartbeat_timeout_sec` (e.g., 20 s for T1, 60 s for T2) → emit `STUCK`, cancel & optionally retry once with fresh context.
2. **Identical Error Loop:** Same normalized error signature **2× consecutively** → stop blind retry, mark `NEEDS_STRATEGY` or escalate to user.
3. **Max Retries:** Hard cap **3 attempts** per task (`attempts <= 3`).
4. **Budget Cap:** Per-task & daily global token/cost/step ceiling; exceeding cap pauses job and notifies user.
5. **Global Concurrency & Rate-Limit Cap:** MVP defaults to `MAX_CONCURRENT_WORKERS = 2` + token-bucket RPM limiter (`LLM_MAX_RPM`) to protect free-tier API keys from `429` bursts (priority order: `URGENT > HIGH > NORMAL > LOW`). Raise via `.env` for paid/local Ollama models later.
6. **Stale Approval Expiry:** Unanswered `WAITING_APPROVAL` requests expire safely (default 15 min) — never silently execute hours later.

### 3.4 Resource Lease / Mutex Manager
Prevents two concurrent sub-agents from colliding:
- Example lock keys: `file:D:/proj/config.yaml`, `account:gmail_primary`, `server:prod-box`, `calendar:primary:write`.
- Supports `shared` (multiple concurrent `R0` reads) vs. `exclusive` (`R1+` writes).

### 3.5 Risk Tiers & Approval Gate
Every registered tool declares a static risk level (cannot be lowered by an LLM prompt):
| Risk | Meaning | Default Policy |
| --- | --- | --- |
| `R0` | Read-only (calendar read, mail read, web search, status check) | Auto-execute |
| `R1` | Reversible local write (save note, local scratch file, draft in DB) | Auto-execute & log |
| `R2` | External or stateful mutation (send email, edit live config, push git, start remote service) | **Pause → `WAITING_APPROVAL` (User card/confirm)** |
| `R3` | Destructive / financial / security-sensitive (delete data, drop DB, prod deploy, billing) | **Pause → Explicit confirm + reason; zero auto-retry** |

---

## 4. Shared Data & Event Contracts

### 4.1 `TaskPlan` (Orchestrator → Harness)
```json
{
  "plan_id": "plan_01J...",
  "user_turn_id": "u_042",
  "mode": "bundle", // "direct_meta" | "single" | "bundle" | "dag"
  "priority": "normal",
  "tasks": [
    {
      "task_id": "t_101",
      "title": "Check today's calendar & VIP unread emails",
      "tier": "T1",
      "worker_type": "personal_read_bundle",
      "subtasks": ["calendar.list_today", "email.list_vip_unread"],
      "tool_allowlist": ["calendar.read", "email.read"],
      "depends_on": [],
      "locks": [{ "key": "calendar:primary", "mode": "shared" }],
      "budget": { "max_steps": 6, "timeout_sec": 45, "max_attempts": 2, "max_tokens": 6000 },
      "prompt": "Fetch today's events and unread VIP emails. Summarize concisely."
    }
  ]
}
```

### 4.2 `ResultPacket` (Worker → Orchestrator — Context-Safe!)
> **Rule:** Raw logs, huge HTML, and tool traces stay in SQLite/artifacts. The Orchestrator **only** receives this compact summary (~300 words max) to prevent context pollution.

```json
{
  "task_id": "t_101",
  "status": "PARTIAL", // "COMPLETED" | "PARTIAL" | "FAILED" | "CANCELLED"
  "summary": "Found 2 meetings today (10:00 standup, 15:30 review). Email check timed out.",
  "structured_results": {
    "calendar": { "status": "ok", "count": 2, "items": ["10:00 Standup", "15:30 Design Review"] },
    "email": { "status": "timeout", "error": "IMAP connection timed out after 15s" }
  },
  "artifacts": [],
  "suggested_followup": "Retry email check separately or verify network.",
  "metrics": { "attempts": 1, "duration_ms": 16200, "tokens_in": 940, "tokens_out": 210, "model": "fast" },
  "error_fingerprint": "imap_timeout"
}
```

### 4.3 `JobEvent` (Event Bus → All Clients)
```json
{
  "event_id": "ev_9001",
  "ts": "2026-12-24T23:15:02Z",
  "type": "task.progress", // task.queued | task.started | task.progress | task.approval_needed | task.completed | task.failed | task.cancelled | companion.mood | chat.message
  "task_id": "t_101",
  "payload": { "stage": "fetching_email", "percent": 60, "note": "Calendar done; checking inbox..." }
}
```

### 4.4 `CompanionState` (Hardware-Ready Edge Contract)
Future **ESP32-S3 + 128×64 OLED** and the **Virtual OLED Simulator** consume the exact same payload:
```json
{
  "mood": "MONITORING", // IDLE | LISTENING | THINKING | DISPATCHING | MONITORING | SPEAKING | HAPPY | CONCERNED | ALERT | SLEEPY | GAMING
  "caption": "3 jobs running",
  "active_jobs": 3,
  "pending_approvals": 1,
  "active_monitors": ["email", "calendar", "focus"],
  "muted": false
}
```

---

## 5. Module Map (Planned Repo Layout)
```text
software-ai-agent/
├── docs/
│   ├── PRD.md
│   ├── ARCHITECTURE.md      # This file
│   ├── MAIN_AGENT_SPEC.md   # Orchestrator brain, decision rules & traces
│   └── DESIGN_SPEC.md       # UI/UX + Virtual OLED tokens
├── logs/                    # DECISIONS, USER_COMMS, MANAGER_COMMS, CHECKLIST, ATTEMPT_TRACKER
├── backend/                 # Phase B
│   └── app/
│       ├── main.py          # FastAPI + WebSocket gateway
│       ├── orchestrator/    # Main Assistant Agent, delegation router, briefing synthesizer
│       ├── harness/         # EventBus, Scheduler/DAG, Watchdog, MutexManager, ApprovalGate
│       ├── workers/         # Worker runner, T1/T2/T3 templates, fake/mock workers for tests
│       ├── tools/           # Allow-listed tool & MCP registry (R0–R3 tagged)
│       ├── companion/       # Persona, mood mapper, memory manager, session kickoff
│       └── store/           # SQLite schema & repositories
├── frontend/                # Phase C (React PWA + Virtual OLED Simulator)
├── hardware/                # Phase E (ESP32-S3 firmware — untouched for now)
└── tests/                   # Harness determinism, DAG, locks, circuit breakers, edge cases
```

---

## 6. Security, Guardrails & Companion Docs
- All credentials/API keys live strictly in `backend\.env` (gitignored) — see `.env.example`. Never sent to workers that don't declare them, never exposed to UI or future ESP32.
- Full code-enforced guardrails specification: [`docs/GUARDRAILS.md`](./GUARDRAILS.md).
- Full eval harness & golden test cases: [`docs/EVALS.md`](./EVALS.md).
- Exact MVP file-by-file build order: [`docs/MVP_DEV_PLAN.md`](./MVP_DEV_PLAN.md).
- Single **Global Kill Switch** cancels all active workers and pauses proactive monitors immediately.
