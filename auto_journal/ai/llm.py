"""大模型客户端：OpenAI 兼容接口 / Anthropic Messages，失败自动降级。"""
from __future__ import annotations

import json
import uuid
from typing import Any

from ..config import Config
from ..utils import get_logger, http_post_json, parse_json_loose

logger = get_logger("llm")


class LLMClient:
    def __init__(self, config: Config):
        self.config = config

    @property
    def provider(self) -> str:
        return str(self.config.get("ai.provider", "offline")).lower()

    def ready(self) -> bool:
        return self.config.llm_ready()

    def label(self) -> str:
        if not self.ready():
            return "离线叙事"
        if self.provider == "anthropic":
            return f"Anthropic · {self.config.get('ai.model', '')}"
        return f"大模型 · {self.config.get('ai.model', '')}"

    # ------------------------------------------------------------------
    def chat_text(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> str | None:
        if not self.ready():
            return None
        model = str(self.config.get("ai.model", "")).strip()
        max_tokens = int(max_tokens or self.config.get("ai.max_tokens", 2200) or 2200)
        temperature = float(
            temperature
            if temperature is not None
            else self.config.get("ai.temperature", 0.85) or 0.85
        )
        timeout = float(self.config.get("ai.timeout", 90) or 90)

        try:
            if self.provider == "anthropic":
                return self._anthropic(system, user, model, max_tokens, temperature, timeout)
            return self._openai(system, user, model, max_tokens, temperature, timeout)
        except Exception as exc:
            logger.warning("大模型调用失败: %s", exc)
            return None

    def chat_json(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> dict | None:
        text = self.chat_text(
            system, user, max_tokens=max_tokens, temperature=temperature
        )
        if not text:
            return None
        data = parse_json_loose(text)
        if not isinstance(data, dict):
            # 不把模型生成的正文写进日志，避免私人内容落盘
            logger.warning("大模型返回无法解析为 JSON（%d 字符）", len(text))
            return None
        return data

    # ------------------------------------------------------------------
    def tool_chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> dict[str, Any] | None:
        """原生工具调用。返回 {content, tool_calls:[{id,name,arguments}]}。"""
        if not self.ready():
            return None
        model = str(self.config.get("ai.model", "")).strip()
        max_tokens = int(max_tokens or self.config.get("ai.max_tokens", 2200) or 2200)
        temperature = float(
            temperature
            if temperature is not None
            else self.config.get("ai.temperature", 0.85) or 0.85
        )
        timeout = float(self.config.get("ai.timeout", 90) or 90)
        try:
            if self.provider == "anthropic":
                return self._anthropic_tools(
                    messages, tools, model, max_tokens, temperature, timeout
                )
            return self._openai_tools(
                messages, tools, model, max_tokens, temperature, timeout
            )
        except Exception as exc:
            logger.warning("工具调用失败: %s", exc)
            return None

    def _openai_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        model: str,
        max_tokens: int,
        temperature: float,
        timeout: float,
    ) -> dict[str, Any] | None:
        base = str(self.config.get("ai.base_url", "")).strip().rstrip("/")
        if not base:
            return None
        url = base if base.endswith("/chat/completions") else base + "/chat/completions"
        key = str(self.config.get("ai.api_key", "")).strip()
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        payload: dict[str, Any] = {
            "model": model,
            "messages": self._openai_messages(messages),
            "tools": tools,
            "tool_choice": "auto",
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        data, status, error = http_post_json(url, payload, headers=headers, timeout=timeout)
        if not data or status >= 400:
            logger.warning("工具调用 HTTP %s: %s", status, error)
            return None
        try:
            message = data["choices"][0]["message"]
            content = message.get("content") or ""
            if isinstance(content, list):
                content = "".join(
                    part.get("text", "") for part in content if isinstance(part, dict)
                )
            calls = []
            for item in message.get("tool_calls") or []:
                function = item.get("function") or {}
                raw_args = function.get("arguments") or "{}"
                if isinstance(raw_args, dict):
                    args = raw_args
                else:
                    try:
                        args = json.loads(raw_args)
                    except Exception:
                        args = {}
                if not isinstance(args, dict):
                    args = {}
                calls.append(
                    {
                        "id": item.get("id") or uuid.uuid4().hex[:12],
                        "name": str(function.get("name") or ""),
                        "arguments": args,
                    }
                )
            return {"content": str(content or ""), "tool_calls": calls}
        except Exception:
            logger.warning("工具调用响应格式异常")
            return None

    @staticmethod
    def _openai_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for message in messages:
            role = str(message.get("role") or "user")
            if role == "assistant" and message.get("tool_calls"):
                calls = []
                for call in message.get("tool_calls") or []:
                    calls.append(
                        {
                            "id": call.get("id") or uuid.uuid4().hex[:12],
                            "type": "function",
                            "function": {
                                "name": call.get("name") or "",
                                "arguments": json.dumps(
                                    call.get("arguments") or {},
                                    ensure_ascii=False,
                                ),
                            },
                        }
                    )
                out.append(
                    {
                        "role": "assistant",
                        "content": str(message.get("content") or ""),
                        "tool_calls": calls,
                    }
                )
            elif role == "tool":
                out.append(
                    {
                        "role": "tool",
                        "tool_call_id": message.get("tool_call_id") or "",
                        "content": str(message.get("content") or ""),
                    }
                )
            else:
                out.append({"role": role, "content": message.get("content") or ""})
        return out

    def _anthropic_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        model: str,
        max_tokens: int,
        temperature: float,
        timeout: float,
    ) -> dict[str, Any] | None:
        base = str(self.config.get("ai.base_url", "")).strip().rstrip("/")
        if not base or base == "https://api.deepseek.com/v1":
            base = "https://api.anthropic.com"
        if model in ("", "deepseek-chat"):
            model = "claude-sonnet-5-5"
        if base.endswith("/messages"):
            url = base
        elif base.endswith("/v1"):
            url = base + "/messages"
        else:
            url = base + "/v1/messages"
        key = str(self.config.get("ai.api_key", "")).strip()
        system, converted = self._anthropic_messages(messages)
        headers = {
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": model or "claude-sonnet-5-5",
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": converted,
            "tools": [
                {
                    "name": tool.get("name") or "",
                    "description": tool.get("description") or "",
                    "input_schema": tool.get("parameters") or {
                        "type": "object",
                        "properties": {},
                    },
                }
                for tool in tools
            ],
            "tool_choice": {"type": "auto"},
        }
        if system:
            payload["system"] = system
        data, status, error = http_post_json(url, payload, headers=headers, timeout=timeout)
        if not data or status >= 400:
            logger.warning("Anthropic 工具调用 HTTP %s: %s", status, error)
            return None
        try:
            blocks = data.get("content") or []
            text = "".join(
                block.get("text", "")
                for block in blocks
                if isinstance(block, dict) and block.get("type") == "text"
            )
            calls = []
            for block in blocks:
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                args = block.get("input")
                calls.append(
                    {
                        "id": block.get("id") or uuid.uuid4().hex[:12],
                        "name": str(block.get("name") or ""),
                        "arguments": args if isinstance(args, dict) else {},
                    }
                )
            return {"content": text.strip(), "tool_calls": calls}
        except Exception:
            logger.warning("Anthropic 工具响应格式异常")
            return None

    @staticmethod
    def _anthropic_messages(
        messages: list[dict[str, Any]],
    ) -> tuple[str, list[dict[str, Any]]]:
        system_parts: list[str] = []
        converted: list[dict[str, Any]] = []
        index = 0
        while index < len(messages):
            message = messages[index]
            role = str(message.get("role") or "user")
            if role == "system":
                system_parts.append(str(message.get("content") or ""))
                index += 1
                continue
            if role == "user":
                converted.append({"role": "user", "content": message.get("content") or ""})
                index += 1
                continue
            if role == "assistant":
                blocks: list[dict[str, Any]] = []
                content = str(message.get("content") or "").strip()
                if content:
                    blocks.append({"type": "text", "text": content})
                for call in message.get("tool_calls") or []:
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": call.get("id") or uuid.uuid4().hex[:12],
                            "name": call.get("name") or "",
                            "input": call.get("arguments") or {},
                        }
                    )
                converted.append(
                    {"role": "assistant", "content": blocks or [{"type": "text", "text": " "}]}
                )
                index += 1
                continue
            if role == "tool":
                blocks = []
                while index < len(messages) and messages[index].get("role") == "tool":
                    blocks.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": messages[index].get("tool_call_id") or "",
                            "content": str(messages[index].get("content") or ""),
                        }
                    )
                    index += 1
                converted.append({"role": "user", "content": blocks})
                continue
            index += 1

        # Anthropic 希望 user / assistant 交替；合并相邻同角色消息
        merged: list[dict[str, Any]] = []
        for message in converted:
            if merged and merged[-1].get("role") == message.get("role"):
                previous = merged[-1]
                prev_blocks = (
                    previous["content"]
                    if isinstance(previous.get("content"), list)
                    else [{"type": "text", "text": str(previous.get("content") or "")}]
                )
                curr_blocks = (
                    message["content"]
                    if isinstance(message.get("content"), list)
                    else [{"type": "text", "text": str(message.get("content") or "")}]
                )
                previous["content"] = prev_blocks + curr_blocks
            else:
                merged.append(message)
        return "\n\n".join(part for part in system_parts if part), merged

    # ------------------------------------------------------------------
    def _openai(
        self,
        system: str,
        user: str,
        model: str,
        max_tokens: int,
        temperature: float,
        timeout: float,
    ) -> str | None:
        base = str(self.config.get("ai.base_url", "")).strip().rstrip("/")
        if not base:
            return None
        if base.endswith("/chat/completions"):
            url = base
        else:
            url = base + "/chat/completions"
        key = str(self.config.get("ai.api_key", "")).strip()
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        data, status, error = http_post_json(url, payload, headers=headers, timeout=timeout)
        if not data or status >= 400:
            logger.warning("OpenAI 兼容接口错误 HTTP %s: %s", status, error)
            return None
        try:
            content = data["choices"][0]["message"]["content"]
            if isinstance(content, list):
                content = "".join(
                    part.get("text", "") for part in content if isinstance(part, dict)
                )
            return str(content).strip()
        except Exception:
            logger.warning("OpenAI 兼容接口响应格式异常")
            return None

    def _anthropic(
        self,
        system: str,
        user: str,
        model: str,
        max_tokens: int,
        temperature: float,
        timeout: float,
    ) -> str | None:
        base = str(self.config.get("ai.base_url", "")).strip().rstrip("/")
        if not base or base == "https://api.deepseek.com/v1":
            base = "https://api.anthropic.com"
        if model in ("", "deepseek-chat"):
            model = "claude-sonnet-5-5"
        if base.endswith("/messages"):
            url = base
        elif base.endswith("/v1"):
            url = base + "/messages"
        else:
            url = base + "/v1/messages"
        key = str(self.config.get("ai.api_key", "")).strip()
        headers = {
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model or "claude-sonnet-5-5",
            "max_tokens": max_tokens,
            "temperature": temperature,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        data, status, error = http_post_json(url, payload, headers=headers, timeout=timeout)
        if not data or status >= 400:
            logger.warning("Anthropic 接口错误 HTTP %s: %s", status, error)
            return None
        try:
            blocks = data.get("content") or []
            text = "".join(
                block.get("text", "")
                for block in blocks
                if isinstance(block, dict) and block.get("type") == "text"
            )
            return text.strip() or None
        except Exception:
            logger.warning("Anthropic 响应格式异常")
            return None
