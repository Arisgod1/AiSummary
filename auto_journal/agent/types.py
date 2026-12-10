"""Agent 内核的共享类型：工具、步骤、权限与运行结果。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

# 工具作用域
READ = "read"
WRITE = "write"
MEDIA = "media"
MEMORY_READ = "memory_read"
MEMORY_WRITE = "memory_write"
NETWORK = "network"

ToolHandler = Callable[[dict[str, Any], Any], Any]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    scopes: frozenset[str]
    handler: ToolHandler
    timeout: float = 60.0

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def anthropic_schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.parameters,
        }


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    raw: str = ""


@dataclass
class AgentStep:
    index: int
    tool: str
    arguments: dict[str, Any]
    status: str
    result: str = ""
    error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "tool": self.tool,
            "arguments": self.arguments,
            "status": self.status,
            "result": self.result,
            "error": self.error,
        }


@dataclass
class AgentResult:
    status: str
    answer: str
    session_id: str
    steps: list[AgentStep] = field(default_factory=list)
    error: str = ""
    mode: str = "assistant"

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "answer": self.answer,
            "session_id": self.session_id,
            "mode": self.mode,
            "error": self.error,
            "steps": [step.as_dict() for step in self.steps],
        }


class AgentPolicy:
    """把配置翻译成可执行的权限判断。"""

    MODES = {"readonly", "assistant", "autonomous"}

    def __init__(
        self,
        mode: str = "assistant",
        *,
        confirm_write: bool = True,
        memory: bool = True,
        max_steps: int = 8,
        max_chars: int = 24000,
        allowed_tools: tuple[str, ...] = (),
    ):
        self.mode = mode if mode in self.MODES else "assistant"
        self.confirm_write = bool(confirm_write)
        self.memory = bool(memory)
        self.max_steps = max(1, min(24, int(max_steps or 8)))
        self.max_chars = max(4000, min(120000, int(max_chars or 24000)))
        self.allowed_tools = tuple(allowed_tools or ())

    @classmethod
    def from_config(cls, config, mode: str | None = None) -> "AgentPolicy":
        raw_tools = config.get("agent.allowed_tools", []) or []
        return cls(
            mode or str(config.get("agent.mode", "assistant")),
            confirm_write=bool(config.get("agent.confirm_write", True)),
            memory=bool(config.get("agent.memory", True)),
            max_steps=int(config.get("agent.max_steps", 8) or 8),
            max_chars=int(config.get("agent.max_chars", 24000) or 24000),
            allowed_tools=tuple(str(item) for item in raw_tools if str(item).strip()),
        )

    def visible(self, tool: ToolSpec) -> bool:
        if self.allowed_tools and tool.name not in self.allowed_tools:
            return False
        return True

    def allows(
        self,
        tool: ToolSpec,
        confirm: Callable[[str, dict[str, Any]], bool] | None = None,
    ) -> tuple[bool, str]:
        scopes = set(tool.scopes)
        if self.mode == "readonly":
            allowed = scopes <= {READ, MEMORY_READ}
            return (allowed, "" if allowed else "只读模式不允许写入或生成媒体")
        if MEMORY_WRITE in scopes and not self.memory:
            return False, "记忆功能已关闭"
        needs_write = bool(scopes & {WRITE, MEDIA})
        if not needs_write:
            return True, ""
        if self.mode == "autonomous":
            return True, ""
        if not self.confirm_write:
            return True, ""
        if confirm is None:
            return False, "该工具会写入本地文件，需要确认"
        return (True, "") if confirm(tool.name, {}) else (False, "用户拒绝了写入")
