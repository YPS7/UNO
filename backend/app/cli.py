"""Interactive terminal console for Uno (zero dependencies)."""
from __future__ import annotations

import asyncio

from app.config import Settings
from app.orchestrator.uno import UnoSystem
from app.providers.api import build_provider
from app.schemas import JobEvent


async def _print_events(event: JobEvent) -> None:
    if event.type in ("chat.briefing", "task.approval_needed", "task.failed", "task.stuck"):
        print(f"\n[Uno EVENT | {event.type}] {event.payload}\nYou> ", end="", flush=True)


async def main() -> None:
    settings = Settings.load()
    provider = build_provider(settings)
    uno = UnoSystem(settings, provider)
    uno.bus.subscribe(_print_events)
    await uno.start()

    print(f"=== {settings.uno_name} Local CLI ===")
    print("Commands: /jobs | /approvals | /approve <id> | /deny <id> | /cancel <id> | /kill")
    print("          /sessions | /end [title] | /memory | /remember <key>::<fact> | /forget <id> | /prune [days] | /quit")
    print(f"Connectors: {uno.connector_status()}\n")

    try:
        while True:
            raw = await asyncio.to_thread(input, "You> ")
            line = raw.strip()
            if not line:
                continue
            if line in ("/quit", "/exit"):
                break
            if line == "/jobs":
                print(uno.scheduler.snapshot())
                continue
            if line == "/approvals":
                print(uno.approvals.pending())
                continue
            if line.startswith("/approve "):
                print(uno.approvals.resolve(line.split(" ", 1)[1].strip(), True))
                continue
            if line.startswith("/deny "):
                print(uno.approvals.resolve(line.split(" ", 1)[1].strip(), False))
                continue
            if line.startswith("/cancel "):
                print(await uno.scheduler.cancel_task(line.split(" ", 1)[1].strip()))
                continue
            if line == "/kill":
                print("Killed:", await uno.scheduler.kill_all())
                continue
            if line == "/sessions":
                for s in uno.store.list_sessions(limit=10):
                    print(f"- {s['id']} [{s['started_at'][:16]}] {s['title']} ({s['status']}): {s['summary']}")
                continue
            if line.startswith("/end"):
                title = line[4:].strip() or None
                print(await uno.end_and_summarize_session(title=title))
                continue
            if line == "/memory":
                for m in uno.store.list_memories():
                    print(f"- {m['id']} | {m['mem_key']}: {m['content']}")
                continue
            if line.startswith("/remember ") and "::" in line:
                k, v = line[10:].split("::", 1)
                print(uno.store.add_memory(k.strip(), v.strip(), source_session_id=uno.companion_state().current_session_id))
                continue
            if line.startswith("/forget "):
                print("Deleted:", uno.store.delete_memory(line.split(" ", 1)[1].strip()))
                continue
            if line.startswith("/prune"):
                parts = line.split()
                days = int(parts[1]) if len(parts) > 1 else 30
                print(uno.store.prune_memory(older_than_days=days))
                continue

            res = await uno.handle_user_message(line)
            print(f"{settings.uno_name}> {res['reply']}")
    finally:
        await uno.stop()


if __name__ == "__main__":
    asyncio.run(main())
