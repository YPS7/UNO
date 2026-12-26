"""Real personal connectors (GitHub REST, Gmail IMAP read-only, Calendar iCal) + safe sandbox local tools."""
from __future__ import annotations

import asyncio
import email
import imaplib
import json
import re
import urllib.request
from datetime import datetime, timezone
from email.header import decode_header
from pathlib import Path
from typing import Any

from app.config import Settings
from app.schemas import RiskLevel
from app.tools.git_push import safe_stage_commit_push
from app.tools.registry import ToolDef, ToolRegistry


def _decode_mime(val: str | None) -> str:
    if not val:
        return ""
    parts = decode_header(val)
    out = []
    for text, enc in parts:
        if isinstance(text, bytes):
            out.append(text.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(text)
    return "".join(out)


def _fetch_github_sync(token: str, username: str) -> dict[str, Any]:
    if not token:
        return {
            "status": "not_configured",
            "hint": "Set GITHUB_TOKEN (fine-grained read-only PAT) in backend/.env to connect your GitHub.",
            "items": [],
        }
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "uno-local-agent",
    }
    url = "https://api.github.com/user/repos?sort=updated&per_page=8"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        repos = json.loads(resp.read().decode("utf-8"))
    items = [
        {
            "name": r.get("full_name"),
            "private": r.get("private"),
            "open_issues": r.get("open_issues_count"),
            "updated_at": r.get("updated_at"),
        }
        for r in repos
    ]
    return {"status": "ok", "user": username or "authenticated", "count": len(items), "items": items}


def _fetch_gmail_sync(addr: str, app_password: str, limit: int = 5) -> dict[str, Any]:
    if not addr or not app_password:
        return {
            "status": "not_configured",
            "hint": "Set GMAIL_ADDRESS and GMAIL_APP_PASSWORD in backend/.env for read-only IMAP.",
            "items": [],
        }
    imap = imaplib.IMAP4_SSL("imap.gmail.com", 993)
    try:
        imap.login(addr, app_password)
        imap.select("INBOX", readonly=True)
        _, data = imap.search(None, "UNSEEN")
        msg_ids = data[0].split()[-limit:] if data and data[0] else []
        items = []
        for mid in reversed(msg_ids):
            _, msg_data = imap.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            raw = msg_data[0][1] if msg_data and msg_data[0] else b""
            msg = email.message_from_bytes(raw)
            items.append(
                {
                    "from": _decode_mime(msg.get("From")),
                    "subject": _decode_mime(msg.get("Subject")),
                    "date": msg.get("Date", ""),
                }
            )
        return {"status": "ok", "unread_sample": len(items), "items": items}
    finally:
        try:
            imap.logout()
        except Exception:
            pass


def _fetch_ical_sync(url: str, limit: int = 8) -> dict[str, Any]:
    if not url:
        return {
            "status": "not_configured",
            "hint": "Set CALENDAR_ICAL_URL (Google Calendar secret iCal URL) in backend/.env.",
            "items": [],
        }
    req = urllib.request.Request(url, headers={"User-Agent": "uno-local-agent"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    blocks = raw.split("BEGIN:VEVENT")[1:]
    events = []
    for blk in blocks:
        summary_m = re.search(r"SUMMARY[^:]*:([^\r\n]+)", blk)
        start_m = re.search(r"DTSTART[^:]*:([^\r\n]+)", blk)
        if summary_m and start_m:
            events.append({"start": start_m.group(1).strip(), "summary": summary_m.group(1).strip()})
    events.sort(key=lambda e: e["start"])
    return {"status": "ok", "count": min(len(events), limit), "items": events[:limit]}


def _safe_workspace_path(workspace: Path, rel_name: str) -> Path:
    workspace.mkdir(parents=True, exist_ok=True)
    cleaned = rel_name.strip().lstrip("/\\")
    if not cleaned or ".." in cleaned or cleaned.startswith("."):
        raise ValueError("Invalid sandbox filename (no traversal or dotfiles).")
    target = (workspace / cleaned).resolve()
    if workspace.resolve() not in target.parents:
        raise ValueError("Path escapes sandbox workspace.")
    return target


def register_starter_tools(registry: ToolRegistry, settings: Settings) -> None:
    async def clock_read(_: dict[str, Any]) -> dict[str, str]:
        now = datetime.now(timezone.utc)
        return {"utc_iso": now.isoformat(timespec="seconds").replace("+00:00", "Z")}

    async def github_read(_: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(_fetch_github_sync, settings.github_token, settings.github_username)

    async def email_read(args: dict[str, Any]) -> dict[str, Any]:
        limit = int(args.get("limit", 5))
        return await asyncio.to_thread(_fetch_gmail_sync, settings.gmail_address, settings.gmail_app_password, limit)

    async def calendar_read(_: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(_fetch_ical_sync, settings.calendar_ical_url)

    async def weather_read(args: dict[str, Any]) -> dict[str, Any]:
        city = str(args.get("city", "local"))
        return {"status": "demo", "city": city, "note": "Live weather connector optional — currently offline demo."}

    async def research_stub(args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query", ""))
        return {
            "status": "ok",
            "query": query,
            "note": "Connect live web search/MCP plugin post-MVP; summarized using configured LLM when live key is set.",
        }

    async def note_write(args: dict[str, Any]) -> dict[str, Any]:
        name = str(args.get("filename", "note.md"))
        content = str(args.get("content", ""))
        path = _safe_workspace_path(settings.workspace_dir, name)
        path.write_text(content, encoding="utf-8")
        return {"status": "saved", "path": str(path)}

    async def email_send(args: dict[str, Any]) -> dict[str, Any]:
        # Guarded by R2 ApprovalGate — will never run without explicit user approval!
        return {
            "status": "queued_dry_run",
            "to": args.get("to", ""),
            "subject": args.get("subject", ""),
            "note": "Approved! SMTP send hook is in dry-run mode until you enable live sending.",
        }

    async def server_cleanup(args: dict[str, Any]) -> dict[str, Any]:
        # Guarded by R3 ApprovalGate — never auto-retried, always explicit confirmation!
        return {"status": "dry_run_only", "target": args.get("target", "")}

    async def git_push(args: dict[str, Any]) -> dict[str, Any]:
        # Guarded by R2 ApprovalGate — selectively stages safe files, scans for secrets, NO force-push!
        repo_root = Path(__file__).resolve().parent.parent.parent.parent
        msg = str(args.get("commit_message", "chore: update Uno via agent harness"))
        dry_run = bool(args.get("dry_run", False))
        return await asyncio.to_thread(safe_stage_commit_push, repo_root, msg, "origin", "main", dry_run)

    registry.register(ToolDef("clock.read", RiskLevel.R0, "Read current UTC clock.", clock_read))
    registry.register(ToolDef("github.read", RiskLevel.R0, "List recent GitHub repos & open issues (PAT read-only).", github_read, untrusted_output=True))
    registry.register(ToolDef("email.read", RiskLevel.R0, "Read unread Gmail headers via IMAP (read-only PEEK).", email_read, untrusted_output=True))
    registry.register(ToolDef("calendar.read", RiskLevel.R0, "List upcoming calendar events via secret iCal URL.", calendar_read, untrusted_output=True))
    registry.register(ToolDef("weather.read", RiskLevel.R0, "Check weather summary.", weather_read))
    registry.register(ToolDef("research.web", RiskLevel.R0, "Perform research task (isolated untrusted T2 worker).", research_stub, untrusted_output=True))
    registry.register(ToolDef("notes.write", RiskLevel.R1, "Write a note/draft inside sandbox_workspace.", note_write))
    registry.register(ToolDef("email.send", RiskLevel.R2, "Send an email (REQUIRES APPROVAL).", email_send))
    registry.register(ToolDef("git.push", RiskLevel.R2, "Selectively stage, secret-scan, commit & push safe repo files to GitHub (NO force-push, REQUIRES APPROVAL).", git_push))
    registry.register(ToolDef("server.cleanup", RiskLevel.R3, "Destructive server action (EXPLICIT APPROVAL, NO AUTO-RETRY).", server_cleanup))
