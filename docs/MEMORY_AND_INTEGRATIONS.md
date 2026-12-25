# Memory Layer, Personal Integrations & Ambient Presence — Uno
> Created: 2026-12-24 | Scope: Single-User Local Ecosystem (No SaaS / No Plans)

---

## 1. Database Choice & Multi-Tier Memory Architecture

### Recommendation: **SQLite (WAL Mode) + FTS5 Full-Text Search** *(Single file: `uno.db`)*
Why SQLite + FTS5 beats Postgres/Pinecone/Chroma for a personal 1-user assistant right now:
- **Zero servers, zero cost, built into Python 3.12.**
- **Exact timeline queries** (*"What did we do on Dec 1 around 1:00 PM?"*) work natively via indexed ISO timestamps.
- **Full-text search (`FTS5`)** finds past tasks, decisions, notes, and feedback instantly across thousands of sessions.
- **Single-file backup & total deletion privacy** — delete any row, session, or the whole `.db` cleanly.
- **Easy future upgrade:** Add `sqlite-vec` inside the **same single file** later if you want fuzzy semantic embeddings.

### Schema (4 Linked Memory Tiers)
| Table | What It Stores | Lifecycle / Deletion |
| --- | --- | --- |
| **`sessions`** | `id`, `title`, `started_at`, `ended_at`, `status`, **`summary`** (tiny 2–4 sentence rollup fed to Uno!) | Kept compact; deletable by ID (cascade or summary-only) |
| **`session_messages`** | Every user turn, Uno reply, optional `feedback` (`good` / `bad` / correction note), linked to `session_id` + timestamp | Pruneable older than *N* days or deletable per session |
| **`tasks` & `worker_runs`** | Exact sub-agents spawned, tier, tool calls, `ResultPacket`, duration, status, errors — linked to `session_id` | Raw logs pruneable; compact outcome stays searchable |
| **`memories`** | Pinned long-term knowledge facts (`key`, `content`, `tags`, `source_session_id`, `pinned`, `expires_at` TTL) | Delete by ID, expire automatically via TTL, or prune expired |
| **`approvals` & `events`** | Audit trail of `R2`/`R3` approvals, denials, watchdog trips, and session changes | Retention-window pruneable |
| **`memory_fts`** *(virtual)* | FTS5 full-text index across `sessions.summary`, `session_messages.content`, `tasks.title/summary`, `memories.content` | Kept synced on insert/delete |

### How Uno Uses Memory Without Blowing Up Context
1. **Always loaded (tiny):** Top pinned `memories` + **last 5 compact `session_summary` lines** (~200–400 tokens total!).
2. **On demand (`recall_memory` meta-tool):** When you say *"Continue what we worked on Dec 1 at 1 PM"*, Uno searches `sessions` by date range + `FTS5` keyword match, pulls that session's summary + task outcomes + your past feedback, and resumes smoothly.
3. **End-of-session compaction:** When a session closes (`/end` or idle timeout), Uno generates a **tiny 2–3 sentence summary** stored in `sessions.summary` so future sessions know what happened *without* re-reading thousands of old messages.
4. **One-command cleanup / forgetting:**
   - `/memory` — list active memories & session summaries
   - `/memory add <key> :: <fact>` — pin a fact
   - `/memory forget <id>` — permanently delete one fact
   - `/memory prune [days]` — purge expired memories + raw tool/message logs older than *N* days (keeping pinned facts & tiny summaries unless `--all`)
   - `/session delete <id>` — wipe an entire session, its messages, tasks, and FTS index rows

---

## 2. Connecting Your Personal Accounts (GitHub, Gmail, Calendar)

All connectors plug into Uno's **`ToolRegistry`** with strict static risk tags (`R0` read-only by default, `R2` writes **always paused for your approval**). Credentials live strictly in `backend\.env` (gitignored).

### A. GitHub (`github.read` `R0` / `github.create_issue` `R2`)
- **Easiest Setup (Recommended):**
  1. Go to GitHub → *Settings → Developer settings → Fine-grained personal access tokens*.
  2. Create a token scoped **only** to the repos you want, with **Metadata / Contents / Issues / Pull Requests / Actions: Read-only**.
  3. Put `GITHUB_TOKEN=...` and `GITHUB_USERNAME=...` in `backend\.env`.
- **Bonus Option:** Reuse your local `gh` CLI login (`gh auth status`) without creating another token.
- **Included Ready-to-Use Stub/Adapter:** `backend/app/tools/connectors.py` reads GitHub REST API directly via stdlib `urllib` when `GITHUB_TOKEN` is set; gracefully falls back to clear `"not configured"` status otherwise.

### B. Gmail (`email.read` `R0` / `email.draft` `R1` / `email.send` `R2`)
- **Day-1 Personal Path (Simplest — Zero Google Cloud Console):**
  1. Enable **2-Step Verification** on your Google Account.
  2. Create an **App Password** for `"Uno"`.
  3. Put `GMAIL_ADDRESS=you@gmail.com` and `GMAIL_APP_PASSWORD=...` in `backend\.env`.
  4. Uno connects over SSL **IMAP (`imap.gmail.com:993`)** strictly in **read-only mode** (`BODY.PEEK` so it doesn't even mark unread mails as read!).
- **Upgrade Path (Later):** Google Cloud OAuth2 (`gmail.readonly` + `gmail.compose`).
- **Safety:** Email bodies are wrapped in `<untrusted_data>` tags to block prompt injection; sending mail is **`R2`** (always requires your explicit Approve).

### C. Google Calendar (`calendar.read` `R0` / `calendar.create` `R2`)
- **Day-1 Personal Path (Simplest — Zero OAuth):**
  1. Open Google Calendar → *Settings → Your calendar → Integrate calendar → Secret address in iCal format*.
  2. Put `CALENDAR_ICAL_URL=https://calendar.google.com/calendar/ical/.../basic.ics` in `backend\.env`.
  3. Uno fetches & parses upcoming events (`VEVENT` blocks) locally in pure Python!
- **Upgrade Path (Later):** Google Calendar OAuth2 API for creating/editing events (`R2` gated).

### D. Everything Else (Future Drop-Ins)
- **Notes / Tasks / Scratchpad (`R0`/`R1`):** Built-in local SQLite + Markdown export right now.
- **Local Files (`R0`/`R1`):** Sandboxed to an explicit workspace folder.
- **Remote Server / Dev Ops (`R2`/`R3`):** Allow-listed SSH/webhook MCP actions (later).

---

## 3. Cool Ambient Presence (Laptop + Mobile) & Activation

### Laptop (Windows) — Floating Top-Right Hanging Uno Widget
- Built in `desktop/uno_widget.py` using pure Python `tkinter` (zero installs!).
- **Look & Feel:** Tiny, frameless, always-on-top **hanging mascot suspended by a thin thread from the top-right corner of your screen** — inspired by the playful hanging-corner aesthetic, with an **original minimalist acro-companion character** whose eyes & accent color shift live with Uno's mood (`IDLE` soft cyan, `MONITORING` green, `THINKING` violet, `ALERT` amber, `CONCERNED` red, `SLEEPY` dim).
- **Zero clutter:** ~90×130 px silhouette that gently sways; **click it** to open a compact floating quick-command bar (type commands, see running sub-agents, approve/deny, or launch the full dashboard).
- **Activation options:**
  - Click the hanging Uno corner mascot
  - Global/local hotkey (`desktop/start_uno.ps1` / Windows shortcut)
  - Voice trigger (Phase next: local `openWakeWord` / browser Web Speech API mic button inside the PWA saying *"Hey Uno"*!)

### Mobile Phone (Android & iOS) — Installable PWA
- Served straight from your laptop (`http://<laptop-lan-ip>:8787`) — zero App Store needed!
- **Install:** Open the URL in Chrome (Android) or Safari (iOS) → **Add to Home Screen**.
- **Away from home:** Install free **Tailscale** on laptop + phone for private encrypted access from anywhere without opening router ports.
- **UI Presence:** Floating mini **top-right hanging Uno badge** inside the app, compact chat, live sub-agent job board, one-tap Approvals, Session & Memory browser (with Delete/Prune buttons!), and **mic button** (Web Speech API) for *"Hey Uno, let's get started"*.
- **Phone Activation Shortcut:**
  - *iOS Shortcuts:* Trigger `POST /api/chat` with dictated text (`"Hey Siri, ask Uno"`).
  - *Android:* Home-screen PWA shortcut opens directly into listening mode (`/?activate=1`).
