"""轻量 Agent Runtime：上下文 → 工具调用 → 权限校验 → 记忆 / 审计。

设计借鉴 ReAct / OpenAI tool calling，但不依赖 LangChain、AutoGen 等重框架。
模型只看到工具 schema；真正执行的是本文件里的白名单函数。
"""
from __future__ import annotations

import json
from typing import Any, Callable

from ..ai.llm import LLMClient
from ..context import AppContext
from ..utils import get_logger, truncate
from .context import build_system_prompt, trim_messages
from .store import AgentStore
from .tools import ToolContext, build_registry
from .types import (
    MEDIA,
    MEMORY_WRITE,
    WRITE,
    AgentPolicy,
    AgentResult,
    AgentStep,
    ToolSpec,
)

logger = get_logger("agent")

ConfirmFn = Callable[[str, dict[str, Any]], bool]


class AgentRuntime:
    def __init__(
        self,
        ctx: AppContext,
        *,
        mode: str | None = None,
        confirm: ConfirmFn | None = None,
        job: Any = None,
    ):
        self.ctx = ctx
        self.policy = AgentPolicy.from_config(ctx.config, mode)
        self.confirm = confirm
        self.job = job
        self.store = AgentStore(ctx.db)
        self.registry = build_registry()
        self.llm = LLMClient(ctx.config)

    # ------------------------------------------------------------------
    def _available_tools(self) -> list[ToolSpec]:
        result: list[ToolSpec] = []
        for tool in self.registry.values():
            if not self.policy.visible(tool):
                continue
            scopes = set(tool.scopes)
            if self.policy.mode == "readonly" and scopes & {
                WRITE,
                MEDIA,
                MEMORY_WRITE,
            }:
                continue
            if (
                self.policy.mode == "assistant"
                and self.policy.confirm_write
                and self.confirm is None
                and scopes & {WRITE, MEDIA}
            ):
                # 没有确认通道时，不把写入工具暴露给模型，避免空转
                continue
            if not self.policy.memory and MEMORY_WRITE in scopes:
                continue
            result.append(tool)
        return result

    def _memories(self, task: str) -> list[dict[str, Any]]:
        try:
            matches = self.store.search_memory(task, limit=8)
        except Exception:
            matches = []
        if len(matches) < 4:
            try:
                recent = self.store.recent_memory(limit=6)
            except Exception:
                recent = []
            seen = {str(item.get("text") or "") for item in matches}
            for item in recent:
                text = str(item.get("text") or "")
                if text and text not in seen:
                    matches.append(item)
                    seen.add(text)
        return matches[:10]

    def _note(self, text: str) -> None:
        if self.job is not None:
            try:
                self.job.set_message(text)
            except Exception:
                pass

    def _execute(self, name: str, arguments: dict[str, Any], index: int) -> tuple[AgentStep, str]:
        tool = self.registry.get(name)
        if tool is None:
            step = AgentStep(index, name, arguments, "error", error="未知工具")
            return step, json.dumps({"error": f"未知工具：{name}"}, ensure_ascii=False)
        if not self.policy.visible(tool):
            step = AgentStep(index, name, arguments, "error", error="工具未启用")
            return step, json.dumps({"error": "工具未启用"}, ensure_ascii=False)

        def confirm_with_args(tool_name: str, _: dict[str, Any]) -> bool:
            if self.confirm is None:
                return False
            return bool(self.confirm(tool_name, arguments))

        allowed, reason = self.policy.allows(tool, confirm=confirm_with_args)
        if not allowed:
            step = AgentStep(index, name, arguments, "denied", error=reason)
            return step, json.dumps({"error": reason}, ensure_ascii=False)

        self._note(f"调用工具：{name}")
        try:
            result = tool.handler(arguments, ToolContext(self.ctx, self.store, self.job))
        except Exception as exc:
            logger.warning("工具 %s 执行失败: %s", name, exc)
            step = AgentStep(index, name, arguments, "error", error=str(exc)[:500])
            return step, json.dumps({"error": str(exc)[:500]}, ensure_ascii=False)

        try:
            body = json.dumps(result, ensure_ascii=False)
        except Exception:
            body = json.dumps({"result": str(result)}, ensure_ascii=False)
        preview = truncate(body, 220)
        step = AgentStep(index, name, arguments, "ok", result=preview)
        return step, truncate(body, 7000)

    # ------------------------------------------------------------------
    def run(
        self,
        task: str,
        *,
        session_id: str | None = None,
    ) -> AgentResult:
        task = (task or "").strip()[:4000]
        if not task:
            return AgentResult("error", "", session_id or "", error="任务不能为空", mode=self.policy.mode)
        if not self.llm.ready():
            return AgentResult(
                "error",
                "",
                session_id or "",
                error="还没有配置文本大模型。请先在设置里填写，再使用 Agent。",
                mode=self.policy.mode,
            )

        try:
            self.store.init()
            sid = self.store.ensure_session(task, session_id)
        except Exception as exc:
            logger.warning("Agent 会话初始化失败: %s", exc)
            return AgentResult("error", "", session_id or "", error=str(exc), mode=self.policy.mode)

        tools = self._available_tools()
        memories = self._memories(task)
        system = build_system_prompt(self.ctx.config, self.policy, memories, tools)
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        try:
            for item in self.store.messages(sid, limit=12):
                role = str(item.get("role") or "user")
                if role in ("user", "assistant"):
                    messages.append({"role": role, "content": str(item.get("content") or "")})
        except Exception:
            pass
        messages.append({"role": "user", "content": task})

        steps: list[AgentStep] = []
        final = ""
        status = "ok"
        error = ""
        self._note("代理正在阅读上下文…")
        try:
            for index in range(self.policy.max_steps):
                messages = trim_messages(messages, self.policy.max_chars)
                response = self.llm.tool_chat(
                    messages,
                    [tool.openai_schema() for tool in tools],
                    max_tokens=int(self.ctx.config.get("agent.max_tokens", 1600) or 1600),
                )
                if not isinstance(response, dict):
                    status = "error"
                    error = "大模型没有返回可用的工具调用结果"
                    break
                calls = response.get("tool_calls") or []
                content = str(response.get("content") or "").strip()
                if not calls:
                    final = content
                    if not final:
                        status = "error"
                        error = "大模型没有给出最终回答"
                    break

                messages.append(
                    {
                        "role": "assistant",
                        "content": content,
                        "tool_calls": [
                            {
                                "id": call.get("id") or f"call_{index}_{pos}",
                                "name": call.get("name") or "",
                                "arguments": call.get("arguments") or {},
                            }
                            for pos, call in enumerate(calls)
                        ],
                    }
                )
                for pos, call in enumerate(calls):
                    name = str(call.get("name") or "")
                    arguments = call.get("arguments")
                    if not isinstance(arguments, dict):
                        arguments = {}
                    step, body = self._execute(name, arguments, len(steps) + 1)
                    steps.append(step)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.get("id") or f"call_{index}_{pos}",
                            "name": name,
                            "content": body,
                        }
                    )
            else:
                status = "max_steps"
                final = "这次调用达到了最大工具步数。可以让我继续，或者把任务拆小一点。"
        except Exception as exc:
            logger.warning("Agent 运行失败: %s", exc)
            status = "error"
            error = str(exc)[:500]

        try:
            self.store.append_message(sid, "user", task)
            self.store.append_message(sid, "assistant", final or error)
            self.store.log_run(
                session_id=sid,
                task=task,
                mode=self.policy.mode,
                status=status,
                answer=final,
                steps=[step.as_dict() for step in steps],
                error=error,
            )
        except Exception as exc:
            logger.warning("Agent 审计写入失败: %s", exc)

        return AgentResult(
            status=status,
            answer=final,
            session_id=sid,
            steps=steps,
            error=error,
            mode=self.policy.mode,
        )
