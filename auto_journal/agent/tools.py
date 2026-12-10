"""Agent 工具集：所有能力都通过受控函数暴露，模型不直接碰文件系统。"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..ai.images import ImageService
from ..ai.sound import SoundService
from ..context import AppContext
from ..report import journal as journal_report
from ..report import monthly as monthly_report
from ..report import weekly as weekly_report
from ..report import yearly as yearly_report
from ..report.stats import daily as daily_stats
from ..utils import add_days, iso_week_label, parse_day, shift_month, today_str
from .context import compact_stats
from .types import (
    MEDIA,
    MEMORY_READ,
    MEMORY_WRITE,
    READ,
    WRITE,
    ToolSpec,
)


@dataclass
class ToolContext:
    ctx: AppContext
    store: Any
    job: Any = None


def _day(value: Any) -> str:
    return parse_day(str(value or "").strip() or None)


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _json_safe(value: Any, limit: int = 6000) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    try:
        text = json.dumps(value, ensure_ascii=False)
    except Exception:
        text = str(value)
    if len(text) > limit:
        return text[:limit] + "…"
    return value


def _journal_card(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "day": row.get("day"),
        "title": row.get("title"),
        "mood": row.get("mood"),
        "mood_score": row.get("mood_score"),
        "summary": row.get("summary"),
        "tags": row.get("tags") or [],
        "cover": bool(row.get("cover")),
        "status": row.get("status"),
    }


# ---------------------------------------------------------------------------
# 只读工具
# ---------------------------------------------------------------------------
def day_stats(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    day = _day(args.get("day"))
    stats = daily_stats(tool.ctx, day)
    return compact_stats(stats)


def list_journals(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    limit = _clamp_int(args.get("limit"), 1, 60, 10)
    rows = tool.ctx.db.list_journals(limit=limit)
    return {"count": len(rows), "journals": [_journal_card(row) for row in rows]}


def read_journal(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    day = _day(args.get("day"))
    row = tool.ctx.db.get_journal(day)
    if not row:
        return {"day": day, "found": False, "text": ""}
    path = Path(str(row.get("path") or ""))
    text = ""
    try:
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    if not text:
        text = f"# {row.get('title') or '无题'}\n\n{row.get('summary') or ''}"
    return {
        "day": day,
        "found": True,
        "title": row.get("title"),
        "mood": row.get("mood"),
        "mood_score": row.get("mood_score"),
        "text": text[:9000],
    }


def search_journals(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    query = str(args.get("query") or "").strip()[:80]
    limit = _clamp_int(args.get("limit"), 1, 30, 8)
    if not query:
        return {"query": "", "items": []}
    like = f"%{query}%"
    journal_rows = tool.ctx.db.fetch_all(
        """
        SELECT day, title, summary, mood, mood_score FROM journals
        WHERE title LIKE ? OR summary LIKE ? OR tags LIKE ?
        ORDER BY day DESC LIMIT ?
        """,
        (like, like, like, limit),
    )
    quote_rows = tool.ctx.db.fetch_all(
        """
        SELECT day, text, app FROM clipboard_items
        WHERE text LIKE ? ORDER BY ts DESC LIMIT ?
        """,
        (like, limit),
    )
    items = [
        {
            "kind": "journal",
            "day": row.get("day"),
            "text": f"{row.get('title') or ''} · {row.get('summary') or ''}"[:600],
            "mood_score": row.get("mood_score"),
        }
        for row in journal_rows
    ]
    items += [
        {
            "kind": "quote",
            "day": row.get("day"),
            "text": str(row.get("text") or "")[:500],
            "app": row.get("app"),
        }
        for row in quote_rows
    ]
    return {"query": query, "items": items[:limit]}


def top_music(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    days = _clamp_int(args.get("days"), 1, 365, 7)
    end = today_str()
    start = add_days(end, -(days - 1))
    rows = tool.ctx.db.fetch_all(
        """
        SELECT song, artist, COUNT(*) AS plays, SUM(seconds) AS seconds
        FROM music_plays
        WHERE day BETWEEN ? AND ? AND song<>''
        GROUP BY song, artist
        ORDER BY seconds DESC LIMIT 12
        """,
        (start, end),
    )
    return {
        "start": start,
        "end": end,
        "songs": [
            {
                "song": row.get("song"),
                "artist": row.get("artist"),
                "plays": row.get("plays"),
                "minutes": round(float(row.get("seconds") or 0) / 60),
            }
            for row in rows
        ],
    }


def get_weather(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    day = _day(args.get("day"))
    row = tool.ctx.db.get_weather(day)
    if not row:
        return {"day": day, "found": False}
    payload = row.get("payload") or {}
    current = payload.get("current") or {}
    return {
        "day": day,
        "found": True,
        "summary": row.get("summary") or "",
        "temp_max": row.get("temp_max"),
        "temp_min": row.get("temp_min"),
        "code": row.get("code"),
        "current": {
            "temperature": current.get("temperature"),
            "apparent": current.get("apparent"),
            "humidity": current.get("humidity"),
            "is_day": current.get("is_day"),
        },
    }


def recall(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    query = str(args.get("query") or "").strip()
    limit = _clamp_int(args.get("limit"), 1, 30, 8)
    rows = tool.store.search_memory(query, limit=limit)
    return {
        "query": query,
        "memories": [
            {
                "kind": row.get("kind"),
                "text": row.get("text"),
                "tags": row.get("tags"),
                "importance": row.get("importance"),
            }
            for row in rows
        ],
    }


def system_status(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    ctx = tool.ctx
    counts = ctx.db.counts()
    return {
        "date": today_str(),
        "llm_ready": ctx.config.llm_ready(),
        "image_provider": ctx.config.image_ready(),
        "soundtrack": bool(ctx.config.get("features.daily_soundtrack", False)),
        "counts": counts,
        "web": {
            "host": ctx.config.get("web.host", "127.0.0.1"),
            "port": ctx.config.get("web.port", 8765),
        },
    }


def list_capsules(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    today = today_str()
    rows = tool.ctx.db.fetch_all(
        "SELECT id, created_ts, open_day, content, opened FROM capsules "
        "ORDER BY open_day ASC LIMIT ?",
        (_clamp_int(args.get("limit"), 1, 30, 10),),
    )
    items = []
    for row in rows:
        due = str(row.get("open_day") or "") <= today
        items.append(
            {
                "id": row.get("id"),
                "open_day": row.get("open_day"),
                "opened": bool(row.get("opened")),
                "due": due,
                "content": (row.get("content") or "")[:800] if due else "（未到期）",
            }
        )
    return {"capsules": items}


# ---------------------------------------------------------------------------
# 写入 / 媒体工具
# ---------------------------------------------------------------------------
def generate_journal(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    day = _day(args.get("day"))
    result = journal_report.generate(
        tool.ctx,
        day,
        force=bool(args.get("force", False)),
        desktop_effects=False,
    )
    return {
        "status": result.get("status"),
        "day": day,
        "title": result.get("title"),
        "mood": result.get("mood"),
        "mood_score": result.get("mood_score"),
        "path": result.get("path"),
        "cover": result.get("cover"),
        "cover_provider": result.get("cover_provider"),
        "sound": result.get("sound"),
        "sound_provider": result.get("sound_provider"),
        "reason": result.get("reason") if result.get("status") == "skipped" else "",
    }


def generate_cover(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    day = _day(args.get("day"))
    stats = daily_stats(tool.ctx, day)
    result = ImageService(tool.ctx).generate(
        day, "", stats=stats, force=bool(args.get("force", False))
    )
    return {
        "day": day,
        "path": result.get("path"),
        "rel": result.get("rel"),
        "provider": result.get("provider"),
        "error": result.get("error"),
    }


def generate_soundtrack(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    day = _day(args.get("day"))
    stats = daily_stats(tool.ctx, day)
    result = SoundService(tool.ctx).generate(
        day, stats, force=bool(args.get("force", False))
    )
    return {
        "day": day,
        "path": result.get("path"),
        "rel": result.get("rel"),
        "provider": result.get("provider"),
        "title": result.get("title"),
        "error": result.get("error"),
    }


def generate_report(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    kind = str(args.get("kind") or "monthly").lower()
    period = str(args.get("period") or "").strip()
    force = bool(args.get("force", False))
    today = today_str()
    if kind == "monthly":
        period = period or shift_month(today[:7], -1)
        result = monthly_report.generate(tool.ctx, period, force=force)
    elif kind == "weekly":
        period = period or iso_week_label(today)
        result = weekly_report.generate(tool.ctx, period, force=force)
    elif kind == "yearly":
        period = period or str(int(today[:4]) - 1)
        result = yearly_report.generate(tool.ctx, period, force=force)
    else:
        return {"error": "kind 只能是 monthly / weekly / yearly"}
    return {
        "kind": kind,
        "period": period,
        "status": result.get("status"),
        "path": result.get("path"),
        "reason": result.get("reason") if result.get("status") == "skipped" else "",
    }


def daily_ritual(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    """一次完成当天的文字 + 封面 +（可选）旋律。"""
    day = _day(args.get("day"))
    journal = generate_journal({"day": day, "force": args.get("force", False)}, tool)
    sound = None
    if bool(args.get("with_sound", False)) and not journal.get("sound"):
        sound = generate_soundtrack({"day": day, "force": False}, tool)
    return {"journal": journal, "sound": sound}


def remember(args: dict[str, Any], tool: ToolContext) -> dict[str, Any]:
    text = str(args.get("text") or "").strip()
    kind = str(args.get("kind") or "fact").strip()
    tags = str(args.get("tags") or "").strip()
    importance = _clamp_int(args.get("importance"), 1, 5, 3)
    row = tool.store.remember(text, kind=kind, tags=tags, importance=importance)
    return {
        "id": row.get("id"),
        "text": row.get("text"),
        "kind": row.get("kind"),
        "importance": row.get("importance"),
    }


# ---------------------------------------------------------------------------
# 注册表
# ---------------------------------------------------------------------------
_OBJECT = {"type": "object", "additionalProperties": False}
_DAY_PARAM = {"type": "string", "description": "YYYY-MM-DD，省略则为今天"}


def _schema(properties: dict[str, Any] | None = None, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": properties or {},
        "required": required or [],
        "additionalProperties": False,
    }


def build_registry() -> dict[str, ToolSpec]:
    return {
        "get_day_stats": ToolSpec(
            name="get_day_stats",
            description="读取某一天的聚合统计：活跃、打字、应用、音乐、专注、截图、好句、心情、天气。",
            parameters=_schema({"day": _DAY_PARAM}),
            scopes=frozenset({READ}),
            handler=day_stats,
        ),
        "list_journals": ToolSpec(
            name="list_journals",
            description="列出最近的手账卡片，含标题、心情与摘要。",
            parameters=_schema(
                {"limit": {"type": "integer", "minimum": 1, "maximum": 60}}
            ),
            scopes=frozenset({READ}),
            handler=list_journals,
        ),
        "read_journal": ToolSpec(
            name="read_journal",
            description="读取某一天手账的 Markdown 原文。",
            parameters=_schema({"day": _DAY_PARAM}),
            scopes=frozenset({READ}),
            handler=read_journal,
        ),
        "search_journals": ToolSpec(
            name="search_journals",
            description="在手账标题 / 摘要 / 标签与剪贴板好句中搜索关键词。",
            parameters=_schema(
                {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 30},
                },
                ["query"],
            ),
            scopes=frozenset({READ}),
            handler=search_journals,
        ),
        "top_music": ToolSpec(
            name="top_music",
            description="统计最近 N 天最常听的歌曲与歌手。",
            parameters=_schema(
                {"days": {"type": "integer", "minimum": 1, "maximum": 365}}
            ),
            scopes=frozenset({READ}),
            handler=top_music,
        ),
        "get_weather": ToolSpec(
            name="get_weather",
            description="读取某天已记录的天气摘要。",
            parameters=_schema({"day": _DAY_PARAM}),
            scopes=frozenset({READ}),
            handler=get_weather,
        ),
        "recall": ToolSpec(
            name="recall",
            description="从长期记忆中检索与关键词相关的偏好、习惯或事实。",
            parameters=_schema(
                {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 30},
                }
            ),
            scopes=frozenset({MEMORY_READ}),
            handler=recall,
        ),
        "system_status": ToolSpec(
            name="system_status",
            description="查看本机手账的配置、数据量与模型 / 封面就绪状态。",
            parameters=_schema(),
            scopes=frozenset({READ}),
            handler=system_status,
        ),
        "list_capsules": ToolSpec(
            name="list_capsules",
            description="列出时间胶囊；未到期的只显示日期，不显示内容。",
            parameters=_schema(
                {"limit": {"type": "integer", "minimum": 1, "maximum": 30}}
            ),
            scopes=frozenset({READ}),
            handler=list_capsules,
        ),
        "generate_journal": ToolSpec(
            name="generate_journal",
            description="生成 / 重写某天的手账（包含封面，可能包含旋律，取决于设置）。",
            parameters=_schema(
                {
                    "day": _DAY_PARAM,
                    "force": {"type": "boolean", "description": "是否重写已有手账"},
                }
            ),
            scopes=frozenset({WRITE, MEDIA}),
            handler=generate_journal,
        ),
        "generate_cover": ToolSpec(
            name="generate_cover",
            description="为某天生成 / 重绘心情封面。",
            parameters=_schema(
                {
                    "day": _DAY_PARAM,
                    "force": {"type": "boolean"},
                }
            ),
            scopes=frozenset({WRITE, MEDIA}),
            handler=generate_cover,
        ),
        "generate_soundtrack": ToolSpec(
            name="generate_soundtrack",
            description="为某天生成 / 重写环境音乐 WAV。",
            parameters=_schema(
                {
                    "day": _DAY_PARAM,
                    "force": {"type": "boolean"},
                }
            ),
            scopes=frozenset({WRITE, MEDIA}),
            handler=generate_soundtrack,
        ),
        "generate_report": ToolSpec(
            name="generate_report",
            description="生成月报 / 周报 / 年报。",
            parameters=_schema(
                {
                    "kind": {
                        "type": "string",
                        "enum": ["monthly", "weekly", "yearly"],
                    },
                    "period": {
                        "type": "string",
                        "description": "monthly: YYYY-MM；weekly: YYYY-Www；yearly: YYYY",
                    },
                    "force": {"type": "boolean"},
                },
                ["kind"],
            ),
            scopes=frozenset({WRITE}),
            handler=generate_report,
        ),
        "daily_ritual": ToolSpec(
            name="daily_ritual",
            description="一次完成某天的文字手账、封面与可选环境音乐。",
            parameters=_schema(
                {
                    "day": _DAY_PARAM,
                    "force": {"type": "boolean"},
                    "with_sound": {"type": "boolean"},
                }
            ),
            scopes=frozenset({WRITE, MEDIA}),
            handler=daily_ritual,
        ),
        "remember": ToolSpec(
            name="remember",
            description="把一条长期有用的偏好 / 习惯 / 目标写入本地记忆。不要记录一次性数据。",
            parameters=_schema(
                {
                    "text": {"type": "string"},
                    "kind": {
                        "type": "string",
                        "enum": ["preference", "habit", "goal", "fact", "person"],
                    },
                    "tags": {"type": "string"},
                    "importance": {"type": "integer", "minimum": 1, "maximum": 5},
                },
                ["text"],
            ),
            scopes=frozenset({MEMORY_WRITE}),
            handler=remember,
        ),
    }
