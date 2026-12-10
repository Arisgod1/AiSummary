"""LLM 叙事合并：失败或字段不全时自动保留离线文案。"""
from __future__ import annotations

from typing import Any

from ..ai.llm import LLMClient
from ..context import AppContext
from ..utils import get_logger

logger = get_logger("narrative")


def compose(
    ctx: AppContext,
    *,
    system: str,
    prompt: str,
    fallback: dict,
    required: list[str],
    text_limits: dict[str, int] | None = None,
    list_limits: dict[str, tuple[int, int]] | None = None,
    job=None,
    message: str = "正在生成叙事…",
    max_tokens: int | None = None,
) -> tuple[dict, str, str]:
    client = LLMClient(ctx.config)
    if not client.ready():
        return fallback, "offline", ""
    if job is not None:
        try:
            job.set_message(message)
        except Exception:
            pass
    ai = client.chat_json(
        system,
        prompt,
        max_tokens=max_tokens or int(ctx.config.get("ai.max_tokens", 2200) or 2200),
    )
    if not isinstance(ai, dict):
        return fallback, "offline", "大模型返回为空或无法解析"
    if not all(isinstance(ai.get(k), str) and ai.get(k, "").strip() for k in required):
        return fallback, "offline", "大模型输出缺少关键字段"

    result = dict(fallback)
    for field, limit in (text_limits or {}).items():
        value = ai.get(field)
        if isinstance(value, str) and value.strip():
            result[field] = value.strip()[:limit]
    for field, (limit, max_items) in (list_limits or {}).items():
        value = ai.get(field)
        if isinstance(value, list):
            items = [
                str(item).strip()[:limit]
                for item in value
                if str(item).strip()
            ][:max_items]
            if items:
                result[field] = items
    result["source"] = "llm"
    return result, "llm", ""
