"""SQLite (WAL + FTS5) multi-tier memory & audit store for Uno."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.harness.redactor import redact_obj, redact_text
from app.schemas import ResultPacket, TaskSpec, TaskStatus, new_id, utc_now_iso


class UnoStore:
    """Single-file local database: sessions, messages, feedback, tasks, memories, approvals, events."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON;")
            if self.db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode = WAL;")
            self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                summary TEXT NOT NULL DEFAULT '',
                monitors_json TEXT NOT NULL DEFAULT '[]'
            );

            CREATE TABLE IF NOT EXISTS session_messages (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                feedback TEXT,
                feedback_note TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
                plan_id TEXT,
                title TEXT NOT NULL,
                tier TEXT NOT NULL,
                worker_type TEXT NOT NULL,
                status TEXT NOT NULL,
                priority INTEGER NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                depth INTEGER NOT NULL DEFAULT 1,
                dedupe_key TEXT NOT NULL DEFAULT '',
                spec_json TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                result_json TEXT,
                error_fingerprint TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS worker_runs (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                attempt INTEGER NOT NULL,
                status TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                duration_ms INTEGER NOT NULL DEFAULT 0,
                tokens_in INTEGER NOT NULL DEFAULT 0,
                tokens_out INTEGER NOT NULL DEFAULT 0,
                error_fingerprint TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS memories (
                id TEXT PRIMARY KEY,
                mem_key TEXT NOT NULL,
                content TEXT NOT NULL,
                tags TEXT NOT NULL DEFAULT '',
                source_session_id TEXT,
                pinned INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                expires_at TEXT
            );

            CREATE TABLE IF NOT EXISTS approvals (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                risk TEXT NOT NULL,
                reason TEXT NOT NULL,
                args_json TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                resolved_at TEXT
            );

            CREATE TABLE IF NOT EXISTS events (
                id TEXT PRIMARY KEY,
                session_id TEXT,
                task_id TEXT,
                type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                ts TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_messages_session ON session_messages(session_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_tasks_session ON tasks(session_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_sessions_started ON sessions(started_at);
            CREATE INDEX IF NOT EXISTS idx_memories_expires ON memories(expires_at);
            """
        )
        # FTS5 full-text index across sessions, messages, tasks, and memories
        self._fts_enabled = False
        try:
            self._conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
                    kind, ref_id UNINDEXED, session_id UNINDEXED, text, ts UNINDEXED
                );
                """
            )
            self._fts_enabled = True
        except sqlite3.OperationalError:
            self._fts_enabled = False
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _fts_put(self, kind: str, ref_id: str, session_id: str, text: str, ts: str) -> None:
        if not self._fts_enabled or not text.strip():
            return
        self._conn.execute("DELETE FROM memory_fts WHERE kind = ? AND ref_id = ?", (kind, ref_id))
        self._conn.execute(
            "INSERT INTO memory_fts(kind, ref_id, session_id, text, ts) VALUES (?, ?, ?, ?, ?)",
            (kind, ref_id, session_id or "", redact_text(text), ts),
        )

    def _fts_del(self, kind: str, ref_id: str) -> None:
        if not self._fts_enabled:
            return
        self._conn.execute("DELETE FROM memory_fts WHERE kind = ? AND ref_id = ?", (kind, ref_id))

    # --- Sessions & Summaries ---
    def create_session(self, title: str = "New Session", session_id: str | None = None) -> dict[str, Any]:
        sid = session_id or new_id("sess")
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO sessions(id, title, started_at, status) VALUES (?, ?, ?, 'ACTIVE')",
                (sid, title, now),
            )
            self._conn.commit()
        return self.get_session(sid)  # type: ignore[return-value]

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["monitors"] = json.loads(d.pop("monitors_json") or "[]")
        return d

    def get_or_create_active_session(self) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM sessions WHERE status = 'ACTIVE' ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
        if row:
            d = dict(row)
            d["monitors"] = json.loads(d.pop("monitors_json") or "[]")
            return d
        return self.create_session(title=f"Session {utc_now_iso()[:10]}")

    def set_session_monitors(self, session_id: str, monitors: list[str]) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE sessions SET monitors_json = ? WHERE id = ?",
                (json.dumps(monitors), session_id),
            )
            self._conn.commit()

    def close_session(self, session_id: str, summary: str, title: str | None = None) -> dict[str, Any] | None:
        now = utc_now_iso()
        clean_summary = redact_text(summary.strip())
        with self._lock:
            if title:
                self._conn.execute(
                    "UPDATE sessions SET ended_at = ?, status = 'CLOSED', summary = ?, title = ? WHERE id = ?",
                    (now, clean_summary, title, session_id),
                )
            else:
                self._conn.execute(
                    "UPDATE sessions SET ended_at = ?, status = 'CLOSED', summary = ? WHERE id = ?",
                    (now, clean_summary, session_id),
                )
            self._fts_put("session", session_id, session_id, f"{title or ''} {clean_summary}", now)
            self._conn.commit()
        return self.get_session(session_id)

    def list_sessions(self, limit: int = 20, date_prefix: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if date_prefix:
                rows = self._conn.execute(
                    "SELECT * FROM sessions WHERE started_at LIKE ? ORDER BY started_at DESC LIMIT ?",
                    (f"{date_prefix}%", limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM sessions ORDER BY started_at DESC LIMIT ?", (limit,)
                ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["monitors"] = json.loads(d.pop("monitors_json") or "[]")
            result.append(d)
        return result

    def recent_session_summaries(self, limit: int = 5) -> list[dict[str, str]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, title, started_at, summary FROM sessions
                WHERE summary != '' ORDER BY started_at DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_session(self, session_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            if self._fts_enabled:
                self._conn.execute("DELETE FROM memory_fts WHERE session_id = ?", (session_id,))
            self._conn.execute("DELETE FROM memories WHERE source_session_id = ?", (session_id,))
            self._conn.commit()
        return cur.rowcount > 0

    # --- Messages & Feedback ---
    def add_message(self, session_id: str, role: str, content: str, msg_id: str | None = None) -> dict[str, Any]:
        mid = msg_id or new_id("msg")
        now = utc_now_iso()
        clean = redact_text(content)
        with self._lock:
            self._conn.execute(
                "INSERT INTO session_messages(id, session_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
                (mid, session_id, role, clean, now),
            )
            self._fts_put("message", mid, session_id, clean, now)
            self._conn.commit()
        return {"id": mid, "session_id": session_id, "role": role, "content": clean, "created_at": now}

    def set_message_feedback(self, message_id: str, feedback: str, note: str = "") -> bool:
        clean_note = redact_text(note)
        with self._lock:
            cur = self._conn.execute(
                "UPDATE session_messages SET feedback = ?, feedback_note = ? WHERE id = ?",
                (feedback, clean_note, message_id),
            )
            self._conn.commit()
        return cur.rowcount > 0

    def get_session_messages(self, session_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM session_messages WHERE session_id = ? ORDER BY created_at ASC LIMIT ?",
                (session_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_session_detail(self, session_id: str) -> dict[str, Any] | None:
        sess = self.get_session(session_id)
        if not sess:
            return None
        with self._lock:
            msgs = self._conn.execute(
                "SELECT * FROM session_messages WHERE session_id = ? ORDER BY created_at ASC",
                (session_id,),
            ).fetchall()
            tasks = self._conn.execute(
                "SELECT id, title, tier, worker_type, status, summary, attempts, created_at FROM tasks WHERE session_id = ? ORDER BY created_at ASC",
                (session_id,),
            ).fetchall()
        sess["messages"] = [dict(r) for r in msgs]
        sess["tasks"] = [dict(r) for r in tasks]
        return sess

    # --- Tasks & Worker Runs ---
    def save_task(self, spec: TaskSpec, plan_id: str, status: TaskStatus) -> None:
        now = utc_now_iso()
        clean_spec = json.dumps(redact_obj(spec.to_dict()))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO tasks(id, session_id, plan_id, title, tier, worker_type, status,
                                  priority, attempts, depth, dedupe_key, spec_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at
                """,
                (
                    spec.task_id,
                    spec.session_id or None,
                    plan_id,
                    spec.title,
                    spec.tier.value,
                    spec.worker_type,
                    status.value,
                    spec.priority.value,
                    spec.depth,
                    spec.dedupe_key,
                    clean_spec,
                    now,
                    now,
                ),
            )
            self._fts_put("task", spec.task_id, spec.session_id, spec.title, now)
            self._conn.commit()

    def update_task_status(
        self,
        task_id: str,
        status: TaskStatus,
        attempts: int | None = None,
        packet: ResultPacket | None = None,
    ) -> None:
        now = utc_now_iso()
        with self._lock:
            if packet is not None:
                clean_summary = redact_text(packet.summary)
                clean_result = json.dumps(redact_obj(packet.to_dict()))
                self._conn.execute(
                    """
                    UPDATE tasks SET status = ?, summary = ?, result_json = ?, error_fingerprint = ?,
                                     attempts = COALESCE(?, attempts), updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        status.value,
                        clean_summary,
                        clean_result,
                        packet.error_fingerprint,
                        attempts,
                        now,
                        task_id,
                    ),
                )
                row = self._conn.execute("SELECT session_id, title FROM tasks WHERE id = ?", (task_id,)).fetchone()
                if row:
                    self._fts_put("task", task_id, row["session_id"] or "", f"{row['title']} {clean_summary}", now)
            else:
                self._conn.execute(
                    "UPDATE tasks SET status = ?, attempts = COALESCE(?, attempts), updated_at = ? WHERE id = ?",
                    (status.value, attempts, now, task_id),
                )
            self._conn.commit()

    def record_worker_run(
        self,
        task_id: str,
        attempt: int,
        status: str,
        duration_ms: int = 0,
        tokens_in: int = 0,
        tokens_out: int = 0,
        error_fingerprint: str = "",
        note: str = "",
    ) -> None:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO worker_runs(id, task_id, attempt, status, started_at, ended_at,
                                        duration_ms, tokens_in, tokens_out, error_fingerprint, note)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_id("run"),
                    task_id,
                    attempt,
                    status,
                    now,
                    now,
                    duration_ms,
                    tokens_in,
                    tokens_out,
                    error_fingerprint,
                    redact_text(note),
                ),
            )
            self._conn.commit()

    def list_tasks(self, limit: int = 50, session_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if session_id:
                rows = self._conn.execute(
                    "SELECT * FROM tasks WHERE session_id = ? ORDER BY created_at DESC LIMIT ?",
                    (session_id, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["result"] = json.loads(d["result_json"]) if d.get("result_json") else None
            d.pop("spec_json", None)
            d.pop("result_json", None)
            out.append(d)
        return out

    # --- Long-Term Memories (with TTL & Deletion) ---
    def add_memory(
        self,
        mem_key: str,
        content: str,
        tags: str = "",
        source_session_id: str | None = None,
        pinned: bool = True,
        ttl_days: int | None = None,
    ) -> dict[str, Any]:
        mid = new_id("mem")
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat(timespec="seconds").replace("+00:00", "Z")
        expires = (
            (now_dt + timedelta(days=ttl_days)).isoformat(timespec="seconds").replace("+00:00", "Z")
            if ttl_days is not None
            else None
        )
        clean_content = redact_text(content)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO memories(id, mem_key, content, tags, source_session_id, pinned, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (mid, mem_key, clean_content, tags, source_session_id, 1 if pinned else 0, now, expires),
            )
            self._fts_put("memory", mid, source_session_id or "", f"{mem_key} {clean_content} {tags}", now)
            self._conn.commit()
        return {
            "id": mid,
            "mem_key": mem_key,
            "content": clean_content,
            "tags": tags,
            "source_session_id": source_session_id,
            "pinned": pinned,
            "created_at": now,
            "expires_at": expires,
        }

    def list_memories(self, limit: int = 50, include_expired: bool = False) -> list[dict[str, Any]]:
        now = utc_now_iso()
        with self._lock:
            if include_expired:
                rows = self._conn.execute(
                    "SELECT * FROM memories ORDER BY pinned DESC, created_at DESC LIMIT ?", (limit,)
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT * FROM memories
                    WHERE expires_at IS NULL OR expires_at > ?
                    ORDER BY pinned DESC, created_at DESC LIMIT ?
                    """,
                    (now, limit),
                ).fetchall()
        return [dict(r) for r in rows]

    def delete_memory(self, memory_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            self._fts_del("memory", memory_id)
            self._conn.commit()
        return cur.rowcount > 0

    def search_memory(self, query: str, date_prefix: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        with self._lock:
            if date_prefix:
                rows = self._conn.execute(
                    "SELECT 'session' AS kind, id AS ref_id, id AS session_id, summary AS text, started_at AS ts FROM sessions WHERE started_at LIKE ? ORDER BY started_at DESC LIMIT ?",
                    (f"{date_prefix}%", limit),
                ).fetchall()
                results.extend(dict(r) for r in rows)
                rows = self._conn.execute(
                    "SELECT 'task' AS kind, id AS ref_id, session_id, title || ': ' || summary AS text, created_at AS ts FROM tasks WHERE created_at LIKE ? ORDER BY created_at DESC LIMIT ?",
                    (f"{date_prefix}%", limit),
                ).fetchall()
                results.extend(dict(r) for r in rows)
                return results[:limit]

            tokens = [t.strip() for t in query.replace('"', " ").split() if t.strip()]
            if self._fts_enabled and tokens:
                match_expr = " OR ".join(f'"{t}"*' for t in tokens[:6])
                try:
                    rows = self._conn.execute(
                        "SELECT kind, ref_id, session_id, text, ts FROM memory_fts WHERE memory_fts MATCH ? ORDER BY rank LIMIT ?",
                        (match_expr, limit),
                    ).fetchall()
                    return [dict(r) for r in rows]
                except sqlite3.OperationalError:
                    pass
            like = f"%{query}%"
            rows = self._conn.execute(
                "SELECT 'memory' AS kind, id AS ref_id, source_session_id AS session_id, content AS text, created_at AS ts FROM memories WHERE content LIKE ? OR mem_key LIKE ? LIMIT ?",
                (like, like, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def prune_memory(self, older_than_days: int = 30, remove_expired: bool = True) -> dict[str, int]:
        now = utc_now_iso()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=older_than_days)).isoformat(timespec="seconds").replace("+00:00", "Z")
        with self._lock:
            expired_deleted = 0
            if remove_expired:
                exp_ids = [
                    r["id"]
                    for r in self._conn.execute(
                        "SELECT id FROM memories WHERE expires_at IS NOT NULL AND expires_at <= ?", (now,)
                    ).fetchall()
                ]
                for mid in exp_ids:
                    self._fts_del("memory", mid)
                cur = self._conn.execute(
                    "DELETE FROM memories WHERE expires_at IS NOT NULL AND expires_at <= ?", (now,)
                )
                expired_deleted = cur.rowcount

            ev_cur = self._conn.execute("DELETE FROM events WHERE ts < ?", (cutoff,))
            msg_ids = [
                r["id"]
                for r in self._conn.execute(
                    "SELECT id FROM session_messages WHERE created_at < ?", (cutoff,)
                ).fetchall()
            ]
            for mid in msg_ids:
                self._fts_del("message", mid)
            msg_cur = self._conn.execute("DELETE FROM session_messages WHERE created_at < ?", (cutoff,))
            self._conn.commit()
        return {
            "expired_memories_deleted": expired_deleted,
            "events_deleted": ev_cur.rowcount,
            "messages_deleted": msg_cur.rowcount,
        }

    # --- Approvals & Events ---
    def save_approval(self, record: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO approvals(id, task_id, tool_name, risk, reason, args_json, status, created_at, expires_at, resolved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET status=excluded.status, resolved_at=excluded.resolved_at
                """,
                (
                    record["id"],
                    record["task_id"],
                    record["tool_name"],
                    record["risk"],
                    record["reason"],
                    json.dumps(redact_obj(record["args"])),
                    record["status"],
                    record["created_at"],
                    record["expires_at"],
                    record.get("resolved_at"),
                ),
            )
            self._conn.commit()

    def list_approvals(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if status:
                rows = self._conn.execute(
                    "SELECT * FROM approvals WHERE status = ? ORDER BY created_at DESC", (status,)
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM approvals ORDER BY created_at DESC LIMIT 50").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["args"] = json.loads(d.pop("args_json") or "{}")
            out.append(d)
        return out

    def append_event(self, event_dict: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO events(id, session_id, task_id, type, payload_json, ts) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    event_dict["event_id"],
                    event_dict.get("session_id"),
                    event_dict.get("task_id"),
                    event_dict["type"],
                    json.dumps(redact_obj(event_dict.get("payload", {}))),
                    event_dict["ts"],
                ),
            )
            self._conn.commit()

    def memory_context_for_uno(self, max_sessions: int = 5, max_facts: int = 10) -> str:
        """Compact briefing injected into Uno's context window (low token cost!)."""
        facts = self.list_memories(limit=max_facts)
        summaries = self.recent_session_summaries(limit=max_sessions)
        lines: list[str] = []
        if facts:
            lines.append("Pinned Memory:")
            for f in facts:
                lines.append(f"- {f['mem_key']}: {f['content']}")
        if summaries:
            lines.append("Recent Sessions:")
            for s in summaries:
                date_str = s["started_at"][:16].replace("T", " ")
                lines.append(f"- [{date_str}] {s['title']}: {s['summary']}")
        return "\n".join(lines) if lines else "(No prior memories yet.)"
