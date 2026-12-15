"""Tool contract shared by specialists.

Tools are plain async callables registered by name. Specialists decide which
tools to run: there is no free-form tool selection by the model, so every data
access stays inside a controlled flow.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Protocol


class ToolExecutionError(RuntimeError):
    """Raised when a tool cannot be resolved or fails unexpectedly."""


class SpecialistTool(Protocol):
    name: str
    description: str

    async def run(self, **kwargs: Any) -> dict[str, Any]: ...


class ToolRegistry:
    def __init__(self, tools: Iterable[SpecialistTool] = ()) -> None:
        self._tools = {tool.name: tool for tool in tools}

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def names(self) -> list[str]:
        return sorted(self._tools)

    def get(self, name: str) -> SpecialistTool | None:
        return self._tools.get(name)

    async def run(self, name: str, **kwargs: Any) -> dict[str, Any]:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolExecutionError(f"Unknown tool: {name}")
        return await tool.run(**kwargs)
