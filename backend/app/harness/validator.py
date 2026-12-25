"""Deterministic PlanValidator enforcing spawn depth, trust boundaries, and plan caps."""
from __future__ import annotations

from app.schemas import RiskLevel, TaskPlan, TaskSpec, WorkerTier


class PlanValidationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class PlanValidator:
    def __init__(
        self,
        tool_risk_lookup: dict[str, RiskLevel],
        untrusted_tools: set[str] | None = None,
        max_spawn_depth: int = 2,
        max_tasks_per_plan: int = 6,
    ) -> None:
        self._risk = tool_risk_lookup
        self._untrusted = untrusted_tools or set()
        self._max_depth = max_spawn_depth
        self._max_tasks = max_tasks_per_plan

    def validate_task(self, spec: TaskSpec) -> None:
        if spec.depth > self._max_depth:
            raise PlanValidationError(
                "DEPTH_LIMIT_EXCEEDED",
                f"Task '{spec.title}' depth {spec.depth} exceeds MAX_SPAWN_DEPTH={self._max_depth}.",
            )
        unknown = [t for t in spec.tool_allowlist if t not in self._risk]
        if unknown:
            raise PlanValidationError("UNKNOWN_TOOL", f"Unknown tool(s) in allowlist: {unknown}")

        # Trust-boundary guardrail: never mix untrusted external readers with R2/R3 mutating tools!
        has_untrusted = any(t in self._untrusted for t in spec.tool_allowlist)
        has_mutating = any(self._risk[t] in (RiskLevel.R2, RiskLevel.R3) for t in spec.tool_allowlist)
        if has_untrusted and has_mutating:
            raise PlanValidationError(
                "TRUST_BOUNDARY_VIOLATION",
                f"Task '{spec.title}' mixes untrusted reader tools with R2/R3 mutating tools; split into separate workers.",
            )

        # Every subtask call must be inside the declared allowlist
        for call in spec.subtasks:
            if call.tool_name not in spec.tool_allowlist:
                raise PlanValidationError(
                    "TOOL_NOT_IN_ALLOWLIST",
                    f"Subtask tool '{call.tool_name}' is not declared in task allowlist.",
                )

        if spec.tier == WorkerTier.T1 and len(spec.subtasks) > 3:
            raise PlanValidationError(
                "BUNDLE_TOO_LARGE",
                "T1 bundle allows at most 3 light subtasks; split into separate workers.",
            )

    def validate_plan(self, plan: TaskPlan) -> None:
        if len(plan.tasks) > self._max_tasks:
            raise PlanValidationError(
                "PLAN_TOO_LARGE",
                f"Plan has {len(plan.tasks)} tasks (max {self._max_tasks}).",
            )
        ids = {t.task_id for t in plan.tasks}
        for spec in plan.tasks:
            self.validate_task(spec)
        # Detect dependency cycles in DAG plans (DFS)
        graph = {t.task_id: [d for d in t.depends_on if d in ids] for t in plan.tasks}
        state: dict[str, int] = {}

        def _visit(node: str) -> None:
            st = state.get(node, 0)
            if st == 1:
                raise PlanValidationError("DAG_CYCLE", f"Dependency cycle detected at task '{node}'.")
            if st == 2:
                return
            state[node] = 1
            for dep in graph.get(node, []):
                _visit(dep)
            state[node] = 2

        for tid in ids:
            _visit(tid)
