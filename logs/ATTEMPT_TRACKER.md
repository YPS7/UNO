# Attempt & Circuit-Breaker Tracker — Software AI Agent (`software-ai-agent`)
> Caps: max 3 attempts/subtask, max 2 identical errors, max 2 QA cycles/task.

| Task | Subtask | Role | Attempt | Result | Error Summary / Strategy Change | Timestamp |
| --- | --- | --- | --- | --- | --- | --- |
| T-002 | Run `init-project.ps1` | ARCHITECT | 1 | FAIL | PowerShell ExecutionPolicy blocks `.ps1` script | 2026-12-24 23:12 |
| T-002 | Direct PowerShell mkdir + git init | ARCHITECT | 2 | PASS | Created identical folder layout and initialized git repo | 2026-12-24 23:12 |
| T-004–T-007 | Compile widget + run 15 offline evals | ARCHITECT | 1 | PASS | 15/15 tests OK in 4.53s, py_compile clean | 2026-12-24 23:36 |
