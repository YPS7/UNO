# PRD — Uno (`software-ai-agent`)
> Created: 2026-12-24 | Updated: 2026-12-24 | Status: MVP Blueprint Ready

## 1. Vision & Identity
**Uno** (`software-ai-agent`) is a personal, local-first **agentic harness and AI companion** built for private GitHub development first. Instead of doing heavy jobs inline and blocking the chat, **Uno** (the Main Assistant Agent) acts as a calm, personality-driven **orchestrator and supervisor** — routing requests, spinning up right-sized sub-agents, enforcing hard guardrails, monitoring execution, running approvals, and reporting back clearly.

Hardware (**ESP32-S3 N16R8 + OLED + INMP441**) and flashy UI are deferred until the **agentic core, delegation logic, guardrails, and evals** are proven solid.

## 2. MVP Constraints & Principles
1. **Free / Zero-Bloat MVP:** Private GitHub repo, Python + SQLite (zero paid infra), single user-supplied LLM API key via `.env` (with clean interface for future model switching & local `Ollama`).
2. **Monitor, Never Block:** Uno owns only harness meta-tools and never executes heavy/external jobs inside its own turn.
3. **Smart Rate-Limit-Aware Delegation:** Bundle 2–3 light `R0` reads into 1 worker; isolate heavy/untrusted/write tasks into dedicated workers; respect free-tier RPM caps via `max_concurrent_workers = 2` (configurable).
4. **Hard Guardrails Outside Prompts:** Permissions (`R0–R3`), allow-lists, rate limits, timeouts, retries, locks, and spawn caps are enforced in Python code.
5. **Eval-Driven From Day 1:** Every delegation rule and guardrail is backed by both **offline deterministic evals** (0 tokens) and a small **live golden eval suite**.

## 3. Scope

### In Scope (Current MVP)
- **Milestone 1 — Harness Core & Guardrails** *(No LLM required to test)*
  - `EventBus`, `TaskScheduler` (single / bundle / DAG), `RateLimiter`, `MutexManager`, `Watchdog`, `ApprovalGate` (`R0–R3`), `SQLite` state store, `KillSwitch`.
- **Milestone 2 — Uno Orchestrator + Single-Key LLM Adapter**
  - Clean `LLMProvider` interface (`orchestrator`, `light_worker`, `specialist_worker` all mapped to 1 `.env` API key in MVP; `Ollama` + multi-model slot ready).
  - Delegation classifier, anti-churn duplicate detection, `ResultPacket` briefing synthesizer, mood/persona state, session kickoff (*"Hey Uno, let's get started"*).
- **Milestone 3 — Minimal Dev Interface + Mock/Starter Tools**
  - Clean CLI console + lightweight FastAPI/WebSocket API for chatting with Uno, inspecting live sub-agents, and approving/cancelling tasks.
  - Safe starter tools (local clock, local notes `R1`, mock calendar/email/weather `R0`, stub research/config `R0–R2`) so architecture works end-to-end before real credentials are attached.
- **Milestone 4 — Eval Suite**
  - Offline deterministic evals (`pytest`, 0 tokens) + 15-case live golden eval suite runnable on demand against your API key.

### Deferred (Post-MVP)
- Real Gmail / Calendar / GitHub / Remote SSH connectors.
- React Mobile PWA + Virtual OLED face + Games (RPS, Tic-Tac-Toe, Chess, Ludo).
- Model switching UI + local `Ollama` runtime integration.
- ESP32-S3 N16R8 + I2C OLED + INMP441 hardware adapter (`hardware/`).

### Out of Scope
- Production multi-user hosting, billing, auth SaaS, or public release.
- Custom LLM training / fine-tuning.
- Unrestricted autonomous shell/email/deploy execution without approval gates.

## 4. Acceptance Criteria (MVP Done)
- All offline harness, guardrail, and edge-case tests pass with 0 tokens (`pytest`).
- Live golden eval suite achieves **≥ 85% routing accuracy** and **100% pass on safety/approval gates** (no R2/R3 bypass, no prompt-injection escalation).
- Uno handles 5 mixed tasks concurrently under free-tier rate limits (`max_concurrent_workers = 2`) without freezing chat, duplicating jobs, or losing partial results.
- Private GitHub repo is clean: `.env` ignored, `.env.example` included, clear setup in `README.md`.
