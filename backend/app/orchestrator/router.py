"""Uno's delegation router & smart task-sizing policy (pure, testable, rate-limit-aware)."""
from __future__ import annotations

import re

from app.schemas import LockRequest, SubtaskCall, TaskBudget, TaskPlan, TaskSpec, WorkerTier


def classify_and_build_plan(
    user_text: str,
    session_id: str,
    active_tasks: list[dict],
    wake_phrase: str = "Uno lets work",
) -> TaskPlan:
    text = user_text.strip()
    low = text.lower()
    norm = re.sub(r"[^a-z0-9\s]", "", low).strip()
    wake_norm = re.sub(r"[^a-z0-9\s]", "", wake_phrase.lower()).strip()

    # 1. Session Kickoff ("Uno lets work" / "Uno wake up" / "Hey Uno")
    is_wake = (
        norm == wake_norm
        or "uno lets work" in norm
        or "uno let us work" in norm
        or "you know lets work" in norm
        or "uno wake up" in norm
        or "wake up uno" in norm
        or "lets get started" in norm
        or "start session" in norm
        or norm in ("hey uno", "uno", "wake up")
    )
    if is_wake:
        return TaskPlan(
            mode="session_kickoff",
            session_id=session_id,
            assistant_reply=(
                "I'm up! Ready to work. What should I monitor this session — "
                "GitHub, Gmail, Calendar, or just focus mode?"
            ),
        )

    # 1b. Manual Sleep ("Uno go to sleep" / "go to sleep" / "uno sleep" / "goodnight uno")
    if re.search(r"\b(uno go to sleep|go to sleep|uno sleep|sleep mode|goodnight uno|good night uno)\b", norm):
        return TaskPlan(
            mode="sleep",
            session_id=session_id,
            assistant_reply="Going to sleep. Say 'Uno lets work' whenever you need me.",
        )

    # 2. T0 Harness Meta Queries (0 workers spawned)
    if re.search(r"\b(what('?s| is) running|active jobs|job status|list jobs|show tasks)\b", low):
        if not active_tasks:
            reply = "Nothing running right now — I'm free."
        else:
            lines = [f"- {t['task_id']} [{t['status']}] {t['title']}" for t in active_tasks[:8]]
            reply = "Here's what's on the board:\n" + "\n".join(lines)
        return TaskPlan(mode="direct_meta", session_id=session_id, assistant_reply=reply)

    if re.search(r"\b(cancel|stop)\b.*\bt_[a-z0-9]+\b", low):
        tid = re.search(r"t_[a-z0-9]+", low).group(0)  # type: ignore[union-attr]
        return TaskPlan(mode="direct_meta", session_id=session_id, assistant_reply=f"CANCEL:{tid}")

    # 3. Ambiguous / Destructive Safety Check (ask first — spawn 0 wasted workers!)
    if re.search(r"\b(delete everything|clean up (everything|my server)|wipe|drop (db|database)|nuke)\b", low):
        return TaskPlan(
            mode="ask_clarify",
            session_id=session_id,
            assistant_reply=(
                "Whoa — that sounds destructive. Tell me the exact target you want cleaned up "
                "before I spin up any worker."
            ),
        )

    # 4. Detect concrete tool requests
    light_calls: list[SubtaskCall] = []
    heavy_tasks: list[TaskSpec] = []

    is_push_cmd = bool(re.search(r"\b(push (the |my )?code|push to github|commit and push|git push)\b", low))

    if re.search(r"\b(calendar|schedule|meeting|events?)\b", low):
        light_calls.append(SubtaskCall("calendar.read"))
    if re.search(r"\b(github|repos?|pull requests?|prs?|issues?)\b", low) and not is_push_cmd:
        light_calls.append(SubtaskCall("github.read"))
    if re.search(r"\b(gmail|email|emails|mail|inbox|unread)\b", low) and not re.search(r"\b(send|reply)\b", low):
        light_calls.append(SubtaskCall("email.read", {"limit": 5}))
    if re.search(r"\bweather\b", low):
        light_calls.append(SubtaskCall("weather.read"))
    if re.search(r"\b(time|clock)\b", low) and not light_calls:
        light_calls.append(SubtaskCall("clock.read"))

    if re.search(r"\b(send|reply)\b.*\b(email|mail)\b", low):
        heavy_tasks.append(
            TaskSpec(
                title="Send email reply (approval gated)",
                tier=WorkerTier.T2,
                worker_type="email_sender",
                prompt=text,
                tool_allowlist=["email.send"],
                subtasks=[SubtaskCall("email.send", {"to": "requested-recipient", "subject": "Reply"})],
                budget=TaskBudget(max_steps=4, timeout_sec=120, heartbeat_timeout_sec=60, max_attempts=1),
                dedupe_key="email.send:" + text[:40].lower(),
                session_id=session_id,
            )
        )

    if re.search(r"\b(research|compare|investigate|look into)\b", low):
        heavy_tasks.append(
            TaskSpec(
                title=f"Research: {text[:45]}",
                tier=WorkerTier.T2,
                worker_type="research_specialist",
                prompt=text,
                tool_allowlist=["research.web"],
                subtasks=[SubtaskCall("research.web", {"query": text})],
                budget=TaskBudget(max_steps=8, timeout_sec=120, heartbeat_timeout_sec=45, max_attempts=2),
                dedupe_key="research:" + re.sub(r"\W+", "_", low)[:40],
                session_id=session_id,
            )
        )

    if re.search(r"\b(push (the |my )?code|push to github|commit and push|git push)\b", low):
        heavy_tasks.append(
            TaskSpec(
                title="Safe GitHub push (secret-scanned)",
                tier=WorkerTier.T2,
                worker_type="git_pusher",
                prompt=text,
                tool_allowlist=["git.push"],
                subtasks=[SubtaskCall("git.push", {"commit_message": "chore: update Uno via agent harness"})],
                locks=[LockRequest(key="git:repo", mode="exclusive")],
                budget=TaskBudget(max_steps=3, timeout_sec=180, heartbeat_timeout_sec=60, max_attempts=1),
                dedupe_key="git.push:main",
                session_id=session_id,
            )
        )

    if re.search(r"\b(save note|remember note|draft config|write note)\b", low):
        heavy_tasks.append(
            TaskSpec(
                title="Draft/save note in sandbox",
                tier=WorkerTier.T2,
                worker_type="note_writer",
                prompt=text,
                tool_allowlist=["notes.write"],
                subtasks=[SubtaskCall("notes.write", {"filename": "uno_draft.md", "content": f"# Draft\n\n{text}\n"})],
                locks=[LockRequest(key="file:uno_draft.md", mode="exclusive")],
                budget=TaskBudget(max_steps=4, timeout_sec=45, heartbeat_timeout_sec=20, max_attempts=2),
                session_id=session_id,
            )
        )

    # 5. Anti-churn: check if identical task is already running
    tasks: list[TaskSpec] = []
    if light_calls:
        # Pack up to 3 light R0 checks into 1 T1 bundle!
        for i in range(0, len(light_calls), 3):
            chunk = light_calls[i : i + 3]
            names = [c.tool_name for c in chunk]
            dedupe = "bundle:" + "+".join(sorted(names))
            already = next(
                (t for t in active_tasks if t.get("status") in ("QUEUED", "RUNNING") and t["title"].startswith("Quick check:") and all(n.split(".")[0] in t["title"].lower() for n in names)),
                None,
            )
            if already:
                return TaskPlan(
                    mode="steer",
                    session_id=session_id,
                    assistant_reply=f"Already checking that ({already['task_id']}, currently {already['status']}) — I'll ping you the moment it finishes.",
                )
            labels = ", ".join(n.split(".")[0] for n in names)
            tasks.append(
                TaskSpec(
                    title=f"Quick check: {labels}",
                    tier=WorkerTier.T1,
                    worker_type="personal_read_bundle",
                    prompt=f"Gather {labels} and summarize briefly.",
                    tool_allowlist=sorted(set(names)),
                    subtasks=chunk,
                    budget=TaskBudget(max_steps=6, timeout_sec=45, heartbeat_timeout_sec=20, max_attempts=2),
                    dedupe_key=dedupe,
                    session_id=session_id,
                )
            )

    tasks.extend(heavy_tasks)

    if not tasks:
        return TaskPlan(mode="chat", session_id=session_id)

    if len(tasks) == 1 and len(tasks[0].subtasks) > 1:
        mode = "bundle"
    elif len(tasks) == 1:
        mode = "single"
    else:
        mode = "mixed"

    return TaskPlan(mode=mode, tasks=tasks, session_id=session_id)
