# Task Checklist — Uno (`software-ai-agent`)
> Single source of truth. Updated by Main Architect only.

| ID | Task | Owner | Status | QA Cycle | Acceptance Criteria |
| --- | --- | --- | --- | --- | --- |
| T-001 | Research open-source ESP32/AI companion landscape | ARCHITECT | DONE | — | Landscape summarized in blueprint artifact |
| T-002 | Scaffold `software-ai-agent` project harness & git repo | ARCHITECT | DONE | — | Folders, logs, docs, `.gitignore`, `.env.example`, git init |
| T-003 | Author complete Uno MVP dev docs (PRD, Architecture, Main Agent, Guardrails, Evals, Dev Plan, Memory/Integrations, README) | ARCHITECT | DONE | — | All docs ready in repo |
| T-004 | Build Harness Core + Guardrails (`backend/app/harness/*`, `schemas.py`) | ARCHITECT / BE | DONE | 0/2 | `15/15` offline evals passing (`0` tokens) |
| T-005 | Build Uno Orchestrator + Single-Key LLM Provider + GitHub/Gmail/Calendar Connectors | ARCHITECT / BE | DONE | 0/2 | Connectors R0 read-only, R2/R3 gated, mock tested |
| T-006 | Build SQLite WAL+FTS5 Multi-Tier Memory Layer + Session Summaries + Delete/Prune | ARCHITECT / BE | DONE | 0/2 | Passed `M01–M04` evals (pin, summary, FTS, delete, TTL prune) |
| T-007 | Build Interactive CLI, HTTP+SSE Server, Installable Mobile PWA & Top-Right Hanging Windows Widget | ARCHITECT / FE | DONE | 0/2 | `uno_widget.py` compiles; HTTP/PWA/chat/memory routes smoke-tested |
| T-008 | Connect User's Live LLM API Key (`backend/.env`) + Optional GitHub/Gmail/Calendar Creds | USER + ARCHITECT | WAITING_USER | — | Drop key in `backend/.env` locally (never paste in chat) |
| T-009 | Run Live Golden Eval Suite (15 cases) & Tune Routing | QA + BE | PENDING | 0/2 | After live key is set |
| T-010 | Hardware Edge Adapter (ESP32-S3 N16R8 + OLED + INMP441) | FUTURE | DEFERRED | — | Consumes same `CompanionState` contract |
