from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class Step:
    calls: list[ToolCall] = field(default_factory=list)
    text: str = ""
    usage: dict = field(default_factory=dict)


class Planner(Protocol):
    """Decides the next tool calls. The runner executes them and reports back."""

    name: str

    def begin(self, alert_id: str, tools: list[dict]) -> None: ...

    def next(self) -> Step: ...

    def observe(self, call: ToolCall, result: dict) -> None: ...

    def observe_text(self, text: str) -> None: ...
