"""Static allow-listed tool registry with immutable R0-R3 risk tags."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from app.schemas import RiskLevel

ToolHandler = Callable[[dict[str, Any]], Awaitable[Any]]


@dataclass(frozen=True)
class ToolDef:
    name: str
    risk: RiskLevel
    description: str
    handler: ToolHandler
    untrusted_output: bool = False


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolDef] = {}

    def register(self, tool: ToolDef) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> ToolDef | None:
        return self._tools.get(name)

    def risk_map(self) -> dict[str, RiskLevel]:
        return {name: t.risk for name, t in self._tools.items()}

    def untrusted_set(self) -> set[str]:
        return {name for name, t in self._tools.items() if t.untrusted_output}

    def list_public(self) -> list[dict[str, str]]:
        return [
            {
                "name": t.name,
                "risk": t.risk.value,
                "description": t.description,
                "untrusted": "yes" if t.untrusted_output else "no",
            }
            for t in sorted(self._tools.values(), key=lambda x: x.name)
        ]
