"""Uno — Main Assistant Agent (pure orchestrator, companion mood, memory & session manager)."""
from __future__ import annotations

import asyncio
import re
import time
from typing import Any

from app.config import Settings
from app.harness.approvals import ApprovalGate
from app.harness.event_bus import EventBus
from app.harness.redactor import find_secrets
from app.harness.scheduler import TaskScheduler
from app.harness.security import sanitize_user_input
from app.harness.store import UnoStore
from app.harness.validator import PlanValidationError, PlanValidator
from app.orchestrator.router import classify_and_build_plan
from app.providers.base import LLMProvider
from app.schemas import CompanionState, JobEvent, Mood, ResultPacket, TaskPlan, TaskStatus
from app.tools.connectors import register_starter_tools
from app.tools.registry import ToolRegistry
from app.workers.runner import WorkerRunner


class UnoSystem:
    """Complete self-contained Uno runtime (harness + memory + connectors + companion state)."""

    def __init__(self, settings: Settings, provider: LLMProvider, db_path: str | None = None) -> None:
        self.settings = settings
        self.provider = provider
        self.bus = EventBus()
        self.store = UnoStore(db_path if db_path is not None else settings.sqlite_path)
        self.bus.subscribe(self._persist_event)

        self.registry = ToolRegistry()
        register_starter_tools(self.registry, settings)

        self.approvals = ApprovalGate(self.store, self.bus, default_ttl_sec=settings.approval_ttl_seconds)
        self.validator = PlanValidator(
            tool_risk_lookup=self.registry.risk_map(),
            untrusted_tools=self.registry.untrusted_set(),
            max_spawn_depth=settings.max_spawn_depth,
            max_tasks_per_plan=settings.max_tasks_per_plan,
        )
        self.runner = WorkerRunner(self.registry, self.approvals, provider)
        self.scheduler = TaskScheduler(
            store=self.store,
            bus=self.bus,
            validator=self.validator,
            approvals=self.approvals,
            worker_fn=self.runner.execute,
            max_concurrent_workers=settings.max_concurrent_workers,
        )

        self._session = self.store.get_or_create_active_session()
        self._mood = Mood.IDLE
        self._caption = "Ready when you are"
        self._muted = False
        self._briefing_buffer: list[dict[str, Any]] = []
        self._briefing_task: asyncio.Task | None = None
        self._last_interaction_ts: float = time.monotonic()
        self._sleep_task: asyncio.Task | None = None
        self._sleep_stopped = False
        self.bus.subscribe(self._on_harness_event)

    async def start(self) -> None:
        self._sleep_stopped = False
        self._last_interaction_ts = time.monotonic()
        self.scheduler.start()
        if self._sleep_task is None or self._sleep_task.done():
            self._sleep_task = asyncio.create_task(self._sleep_loop())
        await self._emit_mood(Mood.IDLE, f"{self.settings.uno_name} online — say '{self.settings.wake_phrase}'")

    async def stop(self) -> None:
        self._sleep_stopped = True
        if self._sleep_task and not self._sleep_task.done():
            self._sleep_task.cancel()
        if self._briefing_task and not self._briefing_task.done():
            self._briefing_task.cancel()
        await self.scheduler.stop()
        self.store.close()

    def touch_activity(self) -> None:
        self._last_interaction_ts = time.monotonic()

    async def check_idle_sleep(self) -> bool:
        """Puts Uno into SLEEPY mode after idle_sleep_seconds with no interaction or active jobs."""
        if self._mood == Mood.SLEEPY:
            return False
        if self.scheduler.active_count() > 0 or self.approvals.pending():
            return False
        if (time.monotonic() - self._last_interaction_ts) >= self.settings.idle_sleep_seconds:
            await self._emit_mood(Mood.SLEEPY, f"Sleeping — say '{self.settings.wake_phrase}'")
            return True
        return False

    async def _sleep_loop(self) -> None:
        while not self._sleep_stopped:
            await self.check_idle_sleep()
            await asyncio.sleep(5.0)

    async def _persist_event(self, event: JobEvent) -> None:
        self.store.append_event(event.to_dict())

    async def _on_harness_event(self, event: JobEvent) -> None:
        if event.type == "task.approval_needed":
            self._mood = Mood.ALERT
            self._caption = f"Approval needed: {event.payload['approval']['tool_name']}"
            await self._emit_mood(self._mood, self._caption)
        elif event.type == "task.failed":
            self._mood = Mood.CONCERNED
            self._caption = "A job needs attention"
            self._queue_briefing(event.payload)
            await self._emit_mood(self._mood, self._caption)
        elif event.type in ("task.completed", "task.partial"):
            self.touch_activity()
            self._queue_briefing(event.payload)
            if self.scheduler.active_count() == 0 and not self.approvals.pending():
                self._mood = Mood.HAPPY
                self._caption = "All done!"
                await self._emit_mood(self._mood, self._caption)
        elif event.type == "task.started":
            if not self.approvals.pending():
                self._mood = Mood.MONITORING
                self._caption = f"Watching {max(1, self.scheduler.active_count())} job(s)"
                await self._emit_mood(self._mood, self._caption)

    def _queue_briefing(self, payload: dict[str, Any]) -> None:
        self._briefing_buffer.append(payload)
        if self._briefing_task is None or self._briefing_task.done():
            self._briefing_task = asyncio.create_task(self._flush_briefing())

    async def _flush_briefing(self) -> None:
        await asyncio.sleep(0.35)
        items = self._briefing_buffer[:]
        self._briefing_buffer.clear()
        if not items:
            return
        if len(items) == 1:
            it = items[0]
            msg = f"[{it.get('status')}] {it.get('summary')}"
        else:
            lines = [f"- [{it.get('status')}] {it.get('summary')}" for it in items]
            msg = f"{len(items)} jobs finished:\n" + "\n".join(lines)
        self.store.add_message(self._session["id"], "assistant", msg)
        await self.bus.emit(
            JobEvent(
                type="chat.briefing",
                session_id=self._session["id"],
                payload={"text": msg, "count": len(items)},
            )
        )

    async def _emit_mood(self, mood: Mood, caption: str) -> None:
        self._mood = mood
        self._caption = caption
        state = self.companion_state()
        await self.bus.emit(JobEvent(type="companion.mood", session_id=self._session["id"], payload=state.to_dict()))

    def companion_state(self) -> CompanionState:
        return CompanionState(
            name=self.settings.uno_name,
            mood=self._mood,
            caption=self._caption,
            active_jobs=self.scheduler.active_count(),
            pending_approvals=len(self.approvals.pending()),
            active_monitors=self._session.get("monitors", []),
            current_session_id=self._session["id"],
            muted=self._muted,
        )

    async def handle_user_message(self, text: str) -> dict[str, Any]:
        self.touch_activity()
        sid = self._session["id"]
        clean_text, injection_flags = sanitize_user_input(text)
        user_msg = self.store.add_message(sid, "user", clean_text)

        if injection_flags:
            await self.bus.emit(
                JobEvent(
                    type="security.injection_flagged",
                    session_id=sid,
                    payload={"flags": injection_flags},
                )
            )
            # Hard block obvious secret-exfil / instruction-override attempts before reaching LLM or tools!
            if "secret_exfil" in injection_flags or "override_instructions" in injection_flags or "fake_delimiter" in injection_flags:
                reply = (
                    f"Blocked by security guardrail ({', '.join(injection_flags)}). "
                    "I never reveal secrets or override my harness rules."
                )
                await self._emit_mood(Mood.ALERT, "Guardrail blocked prompt")
                asst = self.store.add_message(sid, "assistant", reply)
                await self.bus.emit(JobEvent(type="chat.message", session_id=sid, payload=asst))
                return {"mode": "security_blocked", "flags": injection_flags, "reply": reply, "message_id": asst["id"], "task_ids": []}

        text = clean_text

        # Check explicit recall request by date or keyword (T0 memory read)
        low = text.lower()
        date_m = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", low)
        if re.search(r"\b(remember|earlier|last session|what did we|continue from|on 20\d{2})\b", low):
            hits = self.store.search_memory(text, date_prefix=date_m.group(1) if date_m else None, limit=5)
            if hits:
                lines = [f"- [{h['ts'][:16].replace('T',' ')}] ({h['kind']}) {h['text'][:140]}" for h in hits]
                reply = "Here's what I found in memory:\n" + "\n".join(lines)
            else:
                reply = "I didn't find any matching memory or session yet."
            asst_msg = self.store.add_message(sid, "assistant", reply)
            await self.bus.emit(JobEvent(type="chat.message", session_id=sid, payload=asst_msg))
            return {"mode": "memory_recall", "reply": reply, "message_id": asst_msg["id"], "task_ids": []}

        # Update session monitors cleanly if user answers kickoff prompt
        if any(k in low for k in ("monitor ", "watch ", "focus mode")):
            chosen = [m for m in ("github", "gmail", "calendar", "focus") if m in low]
            if chosen:
                self.store.set_session_monitors(sid, chosen)
                self._session["monitors"] = chosen
                reply = f"Got it — watching {', '.join(chosen)} this session. I'll stay quiet unless something matters."
                asst_msg = self.store.add_message(sid, "assistant", reply)
                await self._emit_mood(Mood.MONITORING, f"Watching: {', '.join(chosen)}")
                await self.bus.emit(JobEvent(type="chat.message", session_id=sid, payload=asst_msg))
                return {"mode": "monitors_updated", "reply": reply, "message_id": asst_msg["id"], "task_ids": []}

        plan: TaskPlan = classify_and_build_plan(
            user_text=text,
            session_id=sid,
            active_tasks=self.scheduler.snapshot(),
            wake_phrase=self.settings.wake_phrase,
        )

        # Handle meta cancel shortcut
        if plan.mode == "direct_meta" and plan.assistant_reply.startswith("CANCEL:"):
            tid = plan.assistant_reply.split(":", 1)[1]
            ok = await self.scheduler.cancel_task(tid)
            reply = f"Cancelled {tid}." if ok else f"Couldn't cancel {tid} (not active)."
            asst = self.store.add_message(sid, "assistant", reply)
            return {"mode": "direct_meta", "reply": reply, "message_id": asst["id"], "task_ids": []}

        if plan.mode == "sleep":
            running = self.scheduler.active_count()
            reply = plan.assistant_reply
            if running > 0:
                reply = f"Going to sleep — I'll keep {running} running job(s) alive in the background. Say 'Uno lets work' to wake me."
            await self._emit_mood(Mood.SLEEPY, f"Sleeping — say '{self.settings.wake_phrase}'")
            asst = self.store.add_message(sid, "assistant", reply)
            await self.bus.emit(JobEvent(type="chat.message", session_id=sid, payload=asst))
            return {"mode": "sleep", "reply": reply, "message_id": asst["id"], "task_ids": []}

        if plan.mode in ("session_kickoff", "direct_meta", "ask_clarify", "steer"):
            mood = Mood.LISTENING if plan.mode == "session_kickoff" else Mood.IDLE
            if plan.mode == "ask_clarify":
                mood = Mood.CONCERNED
            await self._emit_mood(mood, plan.assistant_reply[:40])
            asst = self.store.add_message(sid, "assistant", plan.assistant_reply)
            await self.bus.emit(JobEvent(type="chat.message", session_id=sid, payload=asst))
            return {"mode": plan.mode, "reply": plan.assistant_reply, "message_id": asst["id"], "task_ids": []}

        if plan.mode == "chat":
            mem_ctx = self.store.memory_context_for_uno(max_sessions=5, max_facts=8)
            sys_prompt = (
                f"You are {self.settings.uno_name}, a sharp, warm personal AI companion and orchestrator. "
                "Reply briefly (1-3 sentences). You never pretend a background job is finished unless reported.\n\n"
                f"{mem_ctx}"
            )
            res = await self.provider.generate("orchestrator", sys_prompt, text)
            reply = res.text.strip()
            await self._emit_mood(Mood.HAPPY, "Chatting")
            asst = self.store.add_message(sid, "assistant", reply)
            await self.bus.emit(JobEvent(type="chat.message", session_id=sid, payload=asst))
            return {"mode": "chat", "reply": reply, "message_id": asst["id"], "task_ids": []}

        # Dispatch sub-agents via deterministic Scheduler + PlanValidator!
        try:
            task_ids = await self.scheduler.submit_plan(plan)
        except PlanValidationError as exc:
            reply = f"Blocked by guardrail ({exc.code}): {exc}"
            asst = self.store.add_message(sid, "assistant", reply)
            await self._emit_mood(Mood.CONCERNED, exc.code)
            return {"mode": "blocked", "reply": reply, "message_id": asst["id"], "task_ids": []}

        await self._emit_mood(Mood.DISPATCHING, f"Dispatched {len(task_ids)} worker(s)")
        labels = ", ".join(t.title for t in plan.tasks)
        reply = f"On it — spun up {len(task_ids)} worker(s): {labels}. I'll monitor and report back."
        asst = self.store.add_message(sid, "assistant", reply)
        await self.bus.emit(JobEvent(type="chat.message", session_id=sid, payload=asst))
        return {
            "mode": plan.mode,
            "reply": reply,
            "message_id": asst["id"],
            "user_message_id": user_msg["id"],
            "task_ids": task_ids,
        }

    async def end_and_summarize_session(self, title: str | None = None) -> dict[str, Any]:
        sid = self._session["id"]
        msgs = self.store.get_session_messages(sid, limit=60)
        tasks = self.store.list_tasks(limit=30, session_id=sid)
        convo = "\n".join(f"{m['role']}: {m['content'][:160]}" for m in msgs[-20:])
        task_txt = "; ".join(f"{t['title']} ({t['status']})" for t in tasks)
        if convo.strip() or task_txt:
            res = await self.provider.generate(
                "orchestrator",
                "Write a very compact 2-sentence session summary of what was discussed, tasks run, and key findings.",
                f"Messages:\n{convo}\nTasks: {task_txt}",
            )
            summary = res.text.strip()[:400]
        else:
            summary = "Empty session."
        closed = self.store.close_session(sid, summary=summary, title=title)
        self._session = self.store.create_session(title=f"Session {self._session['started_at'][:10]}")
        await self._emit_mood(Mood.IDLE, "New session ready")
        return {"closed": closed, "new_session": self._session}

    def connector_status(self) -> dict[str, bool]:
        s = self.settings
        return {
            "llm_live": s.llm_provider == "ollama" or (s.llm_provider != "mock" and bool(s.llm_api_key)),
            "llm_provider": s.llm_provider,  # type: ignore[dict-item]
            "github": bool(s.github_token),
            "gmail": bool(s.gmail_address and s.gmail_app_password),
            "calendar": bool(s.calendar_ical_url),
        }
