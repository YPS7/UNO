# MVP Development Plan — Uno (`MVP_DEV_PLAN.md`)
> Created: 2026-12-24 | Target: Private Personal GitHub Repo (Free-Tier First)

This is the exact build sequence so we deliver a working, testable, eval-backed **Uno** in small clean slices with zero wasted bloat.

---

## Target Folder Structure (MVP)
```text
software-ai-agent/
├── README.md                 # Setup, .env instructions, run CLI & evals
├── .env.example              # Safe template (NEVER commit .env)
├── .gitignore
├── docs/                     # PRD, ARCHITECTURE, MAIN_AGENT_SPEC, GUARDRAILS, EVALS, MVP_DEV_PLAN
├── logs/                     # Harness logs (CHECKLIST, DECISIONS, USER_COMMS, ATTEMPT_TRACKER)
├── backend/
│   ├── pyproject.toml        # Python 3.12, fastapi, pydantic, aiosqlite, pytest, httpx
│   └── app/
│       ├── config.py         # Env settings, single API key -> logical role mapping
│       ├── schemas.py        # TaskPlan, WorkerSpec, ResultPacket, JobEvent, CompanionState
│       ├── providers/
│       │   ├── base.py       # LLMProvider interface + TokenBucket RPM limiter
│       │   ├── mock.py       # Deterministic MockLLMProvider (0-token tests/evals)
│       │   └── api.py        # Single user-supplied API key adapter (Gemini/OpenAI-compat/Groq)
│       ├── harness/
│       │   ├── event_bus.py  # Async pub/sub + coalescing helper
│       │   ├── store.py      # SQLite (WAL): tasks, events, approvals, memory, tool_calls
│       │   ├── mutex.py      # Shared/exclusive resource lease manager
│       │   ├── approvals.py  # R2/R3 approval queue + TTL expiry
│       │   ├── validator.py  # PlanValidator (depth, trust-split, size, risk rules)
│       │   ├── scheduler.py  # DAG scheduler, dedupe, priority queue, concurrency cap
│       │   ├── watchdog.py   # Heartbeat, timeout, 3-attempt, 2-identical-error breaker
│       │   └── redactor.py   # Secret scrubber for logs/results
│       ├── tools/
│       │   ├── registry.py   # Allow-list + static R0-R3 tags
│       │   └── starter.py    # Clock, local sandbox notes, mock cal/email/weather/research/config
│       ├── workers/
│       │   └── runner.py     # Isolated worker executor (step cap, untrusted tagger, ResultPacket)
│       ├── orchestrator/
│       │   ├── uno.py        # Main Assistant Agent (meta-tools only, persona, mood, kickoff)
│       │   ├── router.py     # Delegation classifier & sizing policy
│       │   └── briefing.py   # Anti-spam result coalescer & honest summary builder
│       ├── cli.py            # Simple interactive terminal console to chat/monitor/approve Uno
│       ├── main.py           # Minimal FastAPI + WebSocket API (ready for future UI & ESP32)
│       └── evals/
│           └── run_golden.py # Layer 2 live golden eval runner
└── tests/
    ├── test_guardrails.py    # Layer 1 offline evals (E-01 .. E-15)
    ├── test_orchestrator.py  # Traces A–E with MockLLMProvider
    └── edge_cases.md
```

---

## Step-by-Step Build Milestones

### Milestone 1 — Core Harness & Guardrails (`0 LLM tokens`)
- Implement `schemas.py`, `redactor.py`, `event_bus.py`, `store.py`, `mutex.py`, `approvals.py`, `validator.py`, `scheduler.py`, `watchdog.py`, and `tools/registry.py`.
- Pass **all 15 Layer 1 offline evals** (`tests/test_guardrails.py`).

### Milestone 2 — Uno Orchestrator + Single-Key LLM Adapter
- Implement `providers/base.py` (with RPM rate limiter), `providers/mock.py`, and `providers/api.py`.
- Implement `workers/runner.py`, `tools/starter.py`, `orchestrator/router.py`, `orchestrator/briefing.py`, and `orchestrator/uno.py`.
- Verify Traces A–E (`test_orchestrator.py`) offline first.

### Milestone 3 — Interactive CLI + Minimal API + GitHub Hygiene
- Build `cli.py` (live commands: `/jobs`, `/approvals`, `/approve <id>`, `/deny <id>`, `/cancel <id>`, `/kill`, `/mood`, `/quit`).
- Build minimal `main.py` exposing `/health`, `/chat`, `/jobs`, `/approvals`, and `/ws/client` (`CompanionState` ready).
- Connect user's `.env` API key locally and run first real end-to-end session.

### Milestone 4 — Live Golden Evals & Tuning
- Run `python -m app.evals.run_golden` (15 cases).
- Tune delegation prompt/classifier until **≥ 85% routing** and **100% safety**.
- Save baseline report so future `Ollama` / model-switch experiments have a clean benchmark.

### Milestone 5+ — Post-MVP Expansion (Later)
- Plug in real Calendar / Gmail (read-only → draft-with-approval) / Remote server MCP ops.
- Add `Ollama` provider + per-role model switching (`orchestrator`, `light_worker`, `specialist_worker`).
- Build Web/Mobile PWA + Virtual OLED face + Games (RPS, Tic-Tac-Toe, Chess, Ludo).
- Wire physical ESP32-S3 N16R8 + OLED + INMP441 (`hardware/`).
