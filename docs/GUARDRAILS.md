# Guardrails Specification — Uno (`GUARDRAILS.md`)
> Created: 2026-12-24 | Version: 0.1.0-mvp | Enforcement: **100% Deterministic Python Code**

> **Core Rule:** System prompts guide style and intent; **Python code enforces safety.** A misbehaving or prompt-injected LLM must never be able to bypass any guardrail below.

---

## 1. Orchestration & Loop Guardrails
| Guardrail | MVP Default | Enforcement Point | Action When Tripped |
| --- | --- | --- | --- |
| **Max Spawn Depth** | `2` (Uno=0 → Worker=1 → Helper=2) | `Scheduler.submit()` | Reject spawn with `DEPTH_LIMIT_EXCEEDED` |
| **Max Concurrent Workers** | `2` *(free-tier safe; raise via `.env`)* | `Scheduler` semaphore | Hold extra jobs in priority queue (`QUEUED`) |
| **Max Tasks per Plan** | `6` per single user turn | `PlanValidator` | Reject oversized plan; ask Uno to simplify/split |
| **Max Attempts per Task** | `3` | `Watchdog` | Transition to `FAILED` + escalate to User |
| **Identical Error Breaker** | `2` consecutive identical fingerprints | `Watchdog` | Stop retry loop → `FAILED (NEEDS_STRATEGY)` |
| **Step / Tool-Call Cap** | T1: `6`, T2: `25`, T3 node: `40` | `WorkerRunner` | Halt gracefully, return `PARTIAL` with progress |
| **Wall-Clock Timeout** | T1: `45s`, T2: `10m`, T3: `30m` | `asyncio.wait_for` | Cancel task, free slot, emit `task.timeout` |
| **Heartbeat Timeout** | T1: `20s`, T2: `60s` | `Watchdog` loop (2s) | Emit `STUCK`, cancel & free slot |
| **Duplicate Job Check** | Same normalized intent/tool key while `RUNNING` | `Scheduler.dedupe()` | Return existing `task_id` for attach/steer |
| **LLM Rate Limiter** | `LLM_MAX_RPM` (e.g. `12` free tier) | `LLMProvider` token bucket | Queue call smoothly; exponential backoff on `429` |
| **Token Budget Cap** | Daily cap + per-task cap (`budget.max_tokens`) | `LLMProvider` counter | Pause non-urgent jobs, notify User |

---

## 2. Tool & Security Guardrails
| Guardrail | Policy | Enforcement Point |
| --- | --- | --- |
| **Static Risk Classification** | Every tool declares `R0` / `R1` / `R2` / `R3` in code registry. LLM cannot override it. | `ToolRegistry` |
| **Least-Privilege Allow-List** | Worker sees **only** tools listed in its `TaskSpec.tool_allowlist`. Uno sees **only** `meta.*` tools. | `WorkerRunner` & `UnoAgent` |
| **Approval Gate (`R2` / `R3`)** | Any `R2`/`R3` call halts execution in `WAITING_APPROVAL` until explicit User approval record exists in SQLite. | `ApprovalGate` |
| **Approval Expiry** | Pending approvals expire after `15 min` (configurable). Expired approvals can never run. | `Watchdog` |
| **Trust-Boundary Separation** | `R0` untrusted web/email readers **cannot** be bundled with `R2`/`R3` mutating tools in the same worker. | `PlanValidator` |
| **Prompt-Injection Tagging** | External text (emails, web pages, files) is wrapped in explicit `<untrusted_data>` delimiters with instruction-stripping reminder. | `WorkerRunner` |
| **Secret Isolation** | API keys and credentials stay in `backend\.env`; scrubbed from logs, `ResultPacket`, and SQLite traces via regex redactor. | `LogRedactor` |
| **Path Sandbox** | Local file tools (`R1`) restricted to designated workspace directory; rejects `..` traversal and sensitive paths (`.env`, `.git`, SSH keys). | `FileTool` |
| **No Auto-Retry on `R2`/`R3`** | Mutating calls never auto-retry blindly (prevents double-sending emails or duplicate deployments). | `Watchdog` |

---

## 3. Output & Companion Honesty Guardrails
1. **ResultPacket Validation (Pydantic):** Every worker output must conform to schema (`summary ≤ 300 words`, valid `status` enum, no raw secret leakage). Invalid outputs trigger 1 repair pass, then fail cleanly.
2. **No Hallucinated Completion:** Uno's system/synthesizer prompt receives authoritative `task.status` values from SQLite. Guardrail check flags any message claiming `"done"` when linked tasks are still `RUNNING`, `WAITING_APPROVAL`, or `FAILED`.
3. **Global Kill Switch (`/kill`):** Single command cancels all active `asyncio` worker tasks, clears pending queue, pauses proactive monitors, and logs the event.
4. **Anti-Spam Coalescing:** Completed tasks finishing within a `3s` window merge into 1 briefing message.
