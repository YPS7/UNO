"""Safe selective Git push helper for Uno (never commits secrets, never force-pushes)."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from app.harness.redactor import find_secrets

_FORBIDDEN_NAMES = {
    ".env",
    "launch_uno.vbs",
}
_FORBIDDEN_SUFFIXES = (".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3", ".log", ".pem", ".key", ".p12", ".pfx")
_FORBIDDEN_PARTS = {"sandbox_workspace", "_tmp_ws", "__pycache__", "node_modules"}
_MAX_FILE_BYTES = 2 * 1024 * 1024  # 2 MB cap prevents committing accidental huge binaries


def _is_relevant_safe_path(repo_root: Path, rel_path: str) -> tuple[bool, str]:
    norm = rel_path.replace("\\", "/").strip()
    if not norm or norm.startswith("/") or ".." in norm.split("/"):
        return False, "invalid_path"
    parts = norm.split("/")
    name = parts[-1].lower()
    if name in _FORBIDDEN_NAMES or name.startswith(".env.") and name != ".env.example":
        return False, "forbidden_secret_file"
    if name.endswith(_FORBIDDEN_SUFFIXES):
        return False, "forbidden_runtime_or_key_file"
    if any(p in _FORBIDDEN_PARTS for p in parts):
        return False, "excluded_dir"
    full = repo_root / norm
    if full.is_file() and full.stat().st_size > _MAX_FILE_BYTES:
        return False, "file_too_large"
    return True, "ok"


def _git(repo_root: Path, *args: str, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def plan_safe_git_changes(repo_root: Path) -> dict[str, Any]:
    """Inspects working tree, separates relevant safe code/docs from skipped files, scans for secrets."""
    st = _git(repo_root, "status", "--porcelain")
    if st.returncode != 0:
        return {"ok": False, "error": st.stderr.strip() or "git status failed"}

    to_stage: list[str] = []
    skipped: list[dict[str, str]] = []
    for raw in st.stdout.splitlines():
        if len(raw) < 4:
            continue
        rel = raw[3:].strip().strip('"')
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1].strip()
        safe, reason = _is_relevant_safe_path(repo_root, rel)
        if not safe:
            skipped.append({"file": rel, "reason": reason})
            continue
        full = repo_root / rel
        if full.is_file():
            try:
                content = full.read_text(encoding="utf-8", errors="ignore")
                secret_hits = find_secrets(content)
                # Allow regex definitions & test placeholders only in redactor/tests? Block real patterns everywhere else!
                if secret_hits and rel.replace("\\", "/") not in ("backend/app/harness/redactor.py", "tests/test_evals.py"):
                    skipped.append({"file": rel, "reason": f"secret_detected:{','.join(secret_hits)}"})
                    continue
            except Exception:
                pass
        to_stage.append(rel)

    return {"ok": True, "to_stage": to_stage, "skipped": skipped}


def safe_stage_commit_push(
    repo_root: Path,
    commit_message: str = "chore: update Uno via agent harness",
    remote: str = "origin",
    branch: str = "main",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Selectively stages safe files, re-scans staged diff for secrets, commits, and pushes (NO force-push)."""
    plan = plan_safe_git_changes(repo_root)
    if not plan["ok"]:
        return {"status": "error", **plan}

    to_stage: list[str] = plan["to_stage"]
    skipped: list[dict[str, str]] = plan["skipped"]

    if not to_stage:
        return {"status": "clean", "message": "No new safe code changes to push.", "skipped": skipped}

    if dry_run:
        return {"status": "dry_run", "to_stage": to_stage, "skipped": skipped}

    # Explicit per-file add (never blind `git add -A`)
    add_res = _git(repo_root, "add", "--", *to_stage)
    if add_res.returncode != 0:
        return {"status": "error", "error": add_res.stderr.strip(), "skipped": skipped}

    # Second defense: scan the staged diff itself before committing!
    diff_res = _git(repo_root, "diff", "--cached", "--unified=0")
    added_lines = "\n".join(
        line[1:] for line in diff_res.stdout.splitlines() if line.startswith("+") and not line.startswith("+++")
    )
    # Exclude known safe test/redactor files only if those aren't the source of a real key
    non_test_files = [f for f in to_stage if f.replace("\\", "/") not in ("backend/app/harness/redactor.py", "tests/test_evals.py")]
    if non_test_files:
        nd = _git(repo_root, "diff", "--cached", "--unified=0", "--", *non_test_files)
        non_test_added = "\n".join(
            line[1:] for line in nd.stdout.splitlines() if line.startswith("+") and not line.startswith("+++")
        )
        hits = find_secrets(non_test_added)
        if hits:
            _git(repo_root, "reset", "HEAD")
            return {
                "status": "blocked_secret",
                "error": f"Push blocked! Secret pattern(s) detected in staged diff: {hits}. Nothing committed or pushed.",
                "skipped": skipped,
            }

    msg = (commit_message or "chore: update Uno").strip()[:120]
    commit_res = _git(repo_root, "commit", "-m", msg)
    if commit_res.returncode != 0:
        return {"status": "error", "error": (commit_res.stderr or commit_res.stdout).strip(), "skipped": skipped}

    # Strictly normal push — NEVER --force!
    push_res = _git(repo_root, "push", remote, branch, timeout=45)
    if push_res.returncode != 0:
        return {
            "status": "commit_ok_push_failed",
            "committed": to_stage,
            "skipped": skipped,
            "error": (push_res.stderr or push_res.stdout).strip(),
        }

    return {
        "status": "pushed",
        "branch": branch,
        "committed_files": to_stage,
        "skipped": skipped,
        "commit_message": msg,
    }
