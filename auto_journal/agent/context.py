"""Agent 上下文：系统人设、记忆注入、工具列表与窗口裁剪。"""
from __future__ import annotations

import datetime
from typing import Any

from .types import AgentPolicy, ToolSpec

SYSTEM = """你是「浮生手账」的本地生活代理，名字叫“浮生”。
你不是聊天机器人，而是一个能真正调用工具、读写记忆、生成手账与媒体的小助手。

工作原则：
1. 先用工具看数据，再下结论。不要编造用户没有的统计。
2. 涉及日期时，默认今天；用户说“最近”通常指最近 7 天，“这个月”指当月。
3. 写入手账、封面、音频、报告之前，确认用户意图；如果权限不允许，就说明原因并给出只读建议。
4. 只把长期有用的事实写进记忆：称呼偏好、长期目标、反复出现的习惯、明确说“记住”的事。
   不要记一次性数据、不要记密码、Key、身份证、完整聊天内容。
5. 回答用中文，温柔、具体、有数字；不要堆砌工具日志。
6. 工具返回的是本机聚合数据；不要向用户展示工具 JSON 原文。
7. 你只能通过提供的工具行动，不能执行 shell，不能访问网络，不能读写工具范围之外的文件。
"""


def _fmt_memories(memories: list[dict[str, Any]]) -> str:
    if not memories:
        return "（还没有长期记忆）"
    lines = []
    for item in memories:
        kind = item.get("kind") or "fact"
        text = str(item.get("text") or "").strip()
        if text:
            lines.append(f"- [{kind}] {text}")
    return "\n".join(lines) if lines else "（还没有长期记忆）"


def build_system_prompt(
    config,
    policy: AgentPolicy,
    memories: list[dict[str, Any]],
    tools: list[ToolSpec],
) -> str:
    nickname = str(config.get("app.nickname", "你") or "你")
    city = str(config.get("user.city", "") or "")
    today = datetime.date.today().isoformat()
    mode_text = {
        "readonly": "只读：不能写文件、不能生成媒体",
        "assistant": "助手：可以读取；写入 / 生成媒体需要用户确认",
        "autonomous": "自主：可以在权限内直接写入与生成媒体",
    }.get(policy.mode, policy.mode)
    tool_lines = "\n".join(
        f"- {tool.name}：{tool.description}" for tool in tools
    )
    return f"""{SYSTEM}

当前信息：
- 今天：{today}
- 用户称呼：{nickname}
- 城市：{city or '未设置'}
- 权限模式：{mode_text}
- 最大工具步数：{policy.max_steps}

长期记忆：
{_fmt_memories(memories)}

可用工具：
{tool_lines}

请根据用户任务自主决定调用哪些工具。一次可以调用一个或多个工具；
拿到足够信息后，用自然语言给出最终回答，不要输出 JSON 或工具调用格式。"""


def trim_messages(messages: list[dict[str, Any]], max_chars: int) -> list[dict[str, Any]]:
    """保留 system 与最近消息，粗略控制上下文字符数。"""
    if not messages:
        return messages
    system = messages[0] if messages[0].get("role") == "system" else None
    rest = messages[1:] if system else messages[:]
    budget = max(2000, int(max_chars or 24000))
    if system:
        budget -= len(str(system.get("content") or ""))
    kept: list[dict[str, Any]] = []
    used = 0
    for message in reversed(rest):
        size = len(str(message.get("content") or "")) + len(
            str(message.get("tool_calls") or "")
        )
        if kept and used + size > budget:
            break
        kept.append(message)
        used += size
    kept.reverse()
    # 裁剪后不要以 tool / assistant(tool_calls) 开头，避免缺少配对的工具结果
    while kept and kept[0].get("role") != "user":
        kept.pop(0)
    return ([system] if system else []) + kept


def compact_stats(stats: dict[str, Any]) -> dict[str, Any]:
    """给代理看的日统计，去掉原始窗口标题与内部字段。"""
    music = stats.get("music") or {}
    top_song = music.get("top_song") or {}
    focus_sessions = stats.get("focus_sessions") or []
    return {
        "date": stats.get("date") or stats.get("day") or "",
        "active_minutes": round(float(stats.get("active_seconds") or 0) / 60),
        "typing_minutes": stats.get("typing_minutes") or 0,
        "typing_estimated": bool(stats.get("typing_estimated")),
        "slacking_minutes": round(float(stats.get("slacking_seconds") or 0) / 60),
        "context_switches": stats.get("context_switches") or 0,
        "first_hm": stats.get("first_hm") or "",
        "last_hm": stats.get("last_hm") or "",
        "night_owl": bool(stats.get("night_owl")),
        "late_night": bool(stats.get("late_night")),
        "mood": stats.get("mood") or {},
        "weather": stats.get("weather_summary") or "",
        "categories": [
            {
                "name": item.get("category"),
                "minutes": round(float(item.get("seconds") or 0) / 60),
                "share": round(float(item.get("share") or 0), 3),
            }
            for item in (stats.get("categories") or [])[:8]
        ],
        "apps": [
            {
                "name": item.get("app"),
                "category": item.get("category"),
                "minutes": round(float(item.get("seconds") or 0) / 60),
            }
            for item in (stats.get("apps") or [])[:8]
        ],
        "music": {
            "sessions": music.get("count") or 0,
            "songs": music.get("songs_count") or 0,
            "top_song": top_song.get("song") or "",
            "top_artist": top_song.get("artist") or "",
        },
        "focus": {
            "sessions": len(focus_sessions),
            "longest_minutes": stats.get("longest_focus_minutes") or 0,
            "deep_sessions": sum(
                1 for item in focus_sessions if int(item.get("minutes") or 0) >= 25
            ),
        },
        "screenshots": (stats.get("screenshots") or {}).get("count") or 0,
        "quotes": (stats.get("quotes") or {}).get("count") or 0,
        "keywords": [
            (item.get("word") if isinstance(item, dict) else str(item))
            for item in (stats.get("keywords") or [])[:12]
        ],
    }
