"""Zero-dependency HTTP + SSE server exposing Uno API & installable Mobile/Laptop PWA."""
from __future__ import annotations

import asyncio
import json
import mimetypes
import secrets
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from app.config import Settings
from app.harness.redactor import find_secrets
from app.harness.security import detect_injection
from app.orchestrator.uno import UnoSystem
from app.providers.api import build_provider


class UnoRuntimeHost:
    """Runs Uno's asyncio event loop in a background thread so ThreadingHTTPServer stays responsive."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.provider = build_provider(settings)
        self.uno = UnoSystem(settings, self.provider)
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._ready = threading.Event()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self.uno.start())
        self._ready.set()
        self._loop.run_forever()

    def start(self) -> None:
        self._thread.start()
        self._ready.wait(timeout=5.0)

    def stop(self) -> None:
        if self._loop.is_running():
            fut = asyncio.run_coroutine_threadsafe(self.uno.stop(), self._loop)
            try:
                fut.result(timeout=3.0)
            except Exception:
                pass
            self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=3.0)

    def call(self, coro, timeout: float = 15.0) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout=timeout)


def make_handler(host: UnoRuntimeHost, frontend_dir: Path):
    uno = host.uno
    settings = host.settings

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return  # keep console clean

        def _authorized(self) -> bool:
            if not settings.access_token:
                return True
            hdr = self.headers.get("Authorization", "")
            qs = parse_qs(urlparse(self.path).query)
            tok = hdr.replace("Bearer ", "").strip() or (qs.get("token", [""])[0])
            return secrets.compare_digest(tok, settings.access_token)

        def _security_headers(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")

        def _json(self, payload: Any, code: int = 200) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self._security_headers()
            origin = self.headers.get("Origin", "")
            if origin and (origin.startswith("http://127.0.0.1") or origin.startswith("http://localhost")):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                return {}
            if length > 16384:
                raise ValueError("Payload too large (max 16 KB)")
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def _serve_static(self, rel_path: str) -> None:
            target = (frontend_dir / rel_path).resolve()
            if frontend_dir.resolve() not in target.parents and target != frontend_dir.resolve():
                self._json({"error": "forbidden"}, 403)
                return
            if not target.is_file():
                target = frontend_dir / "index.html"
            if not target.is_file():
                self._json({"error": "frontend not found"}, 404)
                return
            mime, _ = mimetypes.guess_type(str(target))
            raw = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime or "application/octet-stream")
            self.send_header("Content-Length", str(len(raw)))
            self._security_headers()
            self.end_headers()
            self.wfile.write(raw)

        def do_OPTIONS(self) -> None:
            self._json({}, 200)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/health":
                self._json({"ok": True, "name": settings.uno_name, "connectors": uno.connector_status()})
                return

            if path.startswith("/api/"):
                if not self._authorized():
                    self._json({"error": "unauthorized"}, 401)
                    return

                if path == "/api/state":
                    self._json(
                        {
                            "companion": uno.companion_state().to_dict(),
                            "connectors": uno.connector_status(),
                            "jobs": uno.scheduler.snapshot(),
                            "approvals": uno.approvals.pending(),
                            "tools": uno.registry.list_public(),
                        }
                    )
                    return

                if path == "/api/jobs":
                    self._json({"jobs": uno.scheduler.snapshot(), "history": uno.store.list_tasks(limit=30)})
                    return

                if path == "/api/approvals":
                    self._json({"pending": uno.approvals.pending(), "history": uno.store.list_approvals()})
                    return

                if path == "/api/sessions":
                    date_prefix = qs.get("date", [None])[0]
                    self._json({"sessions": uno.store.list_sessions(limit=30, date_prefix=date_prefix)})
                    return

                if path.startswith("/api/sessions/"):
                    sid = path.split("/api/sessions/", 1)[1].strip("/")
                    detail = uno.store.get_session_detail(sid)
                    if not detail:
                        self._json({"error": "session not found"}, 404)
                    else:
                        self._json(detail)
                    return

                if path == "/api/memories":
                    q = qs.get("q", [""])[0]
                    date_prefix = qs.get("date", [None])[0]
                    if q or date_prefix:
                        self._json({"results": uno.store.search_memory(q, date_prefix=date_prefix, limit=20)})
                    else:
                        self._json({"memories": uno.store.list_memories(limit=50)})
                    return

                if path == "/api/events":
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    q = host.call(self._async_sub())
                    try:
                        snap = json.dumps({"type": "snapshot", "payload": uno.companion_state().to_dict()})
                        self.wfile.write(f"data: {snap}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        last_ping = time.monotonic()
                        while True:
                            try:
                                ev = host.call(asyncio.wait_for(q.get(), timeout=1.0), timeout=3.0)
                                self.wfile.write(f"data: {json.dumps(ev.to_dict())}\n\n".encode("utf-8"))
                                self.wfile.flush()
                            except asyncio.TimeoutError:
                                if time.monotonic() - last_ping > 15:
                                    self.wfile.write(b": ping\n\n")
                                    self.wfile.flush()
                                    last_ping = time.monotonic()
                    except Exception:
                        pass
                    finally:
                        host.call(self._async_unsub(q))
                    return

                self._json({"error": "not found"}, 404)
                return

            # Static PWA files
            rel = "index.html" if path == "/" else path.lstrip("/")
            self._serve_static(rel)

        async def _async_sub(self):
            return uno.bus.add_queue()

        async def _async_unsub(self, q):
            uno.bus.remove_queue(q)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/") and not self._authorized():
                self._json({"error": "unauthorized"}, 401)
                return
            try:
                body = self._read_json()
            except ValueError as exc:
                self._json({"error": str(exc)}, 413)
                return

            if path == "/api/chat":
                text = str(body.get("text", "")).strip()
                if not text:
                    self._json({"error": "text required"}, 400)
                    return
                res = host.call(uno.handle_user_message(text), timeout=30.0)
                self._json({**res, "companion": uno.companion_state().to_dict()})
                return

            if path == "/api/session/end":
                title = body.get("title")
                res = host.call(uno.end_and_summarize_session(title=title), timeout=30.0)
                self._json(res)
                return

            if path == "/api/feedback":
                mid = str(body.get("message_id", ""))
                fb = str(body.get("feedback", ""))
                note = str(body.get("note", ""))
                ok = uno.store.set_message_feedback(mid, fb, note)
                self._json({"ok": ok})
                return

            if path == "/api/approvals/resolve":
                aid = str(body.get("approval_id", ""))
                approved = bool(body.get("approved", False))
                rec = uno.approvals.resolve(aid, approved)
                if not rec:
                    self._json({"error": "approval not pending"}, 404)
                else:
                    self._json({"ok": True, "approval": rec})
                return

            if path == "/api/jobs/cancel":
                tid = str(body.get("task_id", ""))
                ok = host.call(uno.scheduler.cancel_task(tid))
                self._json({"ok": ok})
                return

            if path == "/api/kill":
                count = host.call(uno.scheduler.kill_all())
                self._json({"ok": True, "cancelled": count})
                return

            if path == "/api/memories":
                key = str(body.get("key", "note")).strip()
                content = str(body.get("content", "")).strip()
                tags = str(body.get("tags", ""))
                ttl_days = body.get("ttl_days")
                ttl = int(ttl_days) if ttl_days not in (None, "", 0) else None
                if not content:
                    self._json({"error": "content required"}, 400)
                    return
                if find_secrets(content):
                    self._json({"error": "Blocked: do not store raw API keys or passwords in long-term memory."}, 400)
                    return
                inj = detect_injection(content)
                if inj:
                    self._json({"error": f"Blocked potential memory-poisoning text ({inj})."}, 400)
                    return
                mem = uno.store.add_memory(
                    mem_key=key,
                    content=content,
                    tags=tags,
                    source_session_id=uno.companion_state().current_session_id,
                    ttl_days=ttl,
                )
                self._json({"ok": True, "memory": mem})
                return

            if path == "/api/memories/prune":
                days = int(body.get("older_than_days", 30))
                res = uno.store.prune_memory(older_than_days=days)
                self._json({"ok": True, **res})
                return

            self._json({"error": "not found"}, 404)

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/") and not self._authorized():
                self._json({"error": "unauthorized"}, 401)
                return

            if path.startswith("/api/memories/"):
                mid = path.split("/api/memories/", 1)[1].strip("/")
                self._json({"ok": uno.store.delete_memory(mid)})
                return

            if path.startswith("/api/sessions/"):
                sid = path.split("/api/sessions/", 1)[1].strip("/")
                ok = uno.store.delete_session(sid)
                self._json({"ok": ok})
                return

            self._json({"error": "not found"}, 404)

    return Handler


def run_server(settings: Settings | None = None) -> None:
    s = settings or Settings.load()
    frontend_dir = Path(__file__).resolve().parent.parent.parent / "frontend"
    host = UnoRuntimeHost(s)
    host.start()
    server = ThreadingHTTPServer((s.host, s.port), make_handler(host, frontend_dir))
    print(f"\nUno running locally at: http://{s.host}:{s.port}")
    if s.host == "0.0.0.0" and not s.access_token:
        print("[SECURITY WARNING] UNO_HOST=0.0.0.0 with empty UNO_ACCESS_TOKEN! Set a token in backend/.env.")
    print(f"LLM Provider: {s.llm_provider} | Live Key Set: {host.uno.connector_status()['llm_live']}")
    print("Press Ctrl+C to stop.\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Uno...")
    finally:
        server.server_close()
        host.stop()


if __name__ == "__main__":
    run_server()
