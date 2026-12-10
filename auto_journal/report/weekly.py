"""周报：一周生活切片 + 给下周的一句话。"""
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

from ..ai.offline import compose_weekly
from ..ai.prompts import WEEKLY_SYSTEM, weekly_user_prompt
from ..context import AppContext
from ..utils import (
    atomic_write_text,
    fmt_duration,
    get_logger,
    iso_week_label,
    today_str,
    week_from_label,
)
from .narrative import compose
from .stats import mood_from_score, period

logger = get_logger("weekly")


def _sparkline(values: list[int]) -> str:
    chars = "▁▂▃▄▅▆▇█"
    peak = max(values) if values and max(values) > 0 else 1
    return "".join(
        chars[min(7, max(0, int(value / peak * 7)))] if value > 0 else "·"
        for value in values
    )


def _cell(text: str, limit: int = 80) -> str:
    value = re.sub(r"\s+", " ", str(text or "")).strip().replace("|", "\\|")
    return value[:limit] or "—"


def normalize_week(label: str | None) -> str:
    if label and re.fullmatch(r"\d{4}-W\d{2}", label):
        try:
            year_part, week_part = label.split("-W")
            datetime.date.fromisocalendar(int(year_part), int(week_part), 1)
            return label
        except Exception:
            pass
    return iso_week_label(today_str())


def _render(label: str, stats: dict, narrative: dict, source: str) -> str:
    year_part, week_part = label.split("-W")
    display = f"{year_part} 年 · 第 {int(week_part)} 周"
    start_day = stats.get("start_day", "")
    end_day = stats.get("end_day", "")
    range_text = f"{start_day[5:].replace('-', '/')} – {end_day[5:].replace('-', '/')}"
    days_active = int(stats.get("days_active") or 0)
    mood = mood_from_score((stats.get("mood") or {}).get("avg") or 3)
    daily = stats.get("daily") or []
    spark = _sparkline([round(int(d.get("active_seconds") or 0) / 60) for d in daily])
    longest = (stats.get("focus") or {}).get("longest") or {}
    highlights = [str(h).strip() for h in (narrative.get("highlights") or []) if str(h).strip()]
    suggestion = str(narrative.get("suggestion") or "").strip()
    quote = str(narrative.get("quote") or "").strip()

    lines = [
        "---",
        "kind: weekly",
        f"period: {label}",
        f"mood_score: {mood['score']}",
        f"source: {json.dumps(source, ensure_ascii=False)}",
        "---",
        "",
        f"# {narrative.get('title') or display}",
        "",
        f"> {display} · {range_text} · {days_active} 天在场",
        "",
    ]
    summary = str(narrative.get("summary") or "").strip()
    if summary:
        lines += [summary, ""]
    if highlights:
        lines += ["## 本周高光", ""]
        for item in highlights[:3]:
            lines.append(f"- {item}")
        lines.append("")
    lines += [
        "## 这一周的数据",
        "",
        "| 指标 | 数据 |",
        "| --- | --- |",
        f"| 活跃时长 | {round(int(stats.get('active_seconds') or 0) / 3600, 1)} 小时 |",
        f"| 打字 | {stats.get('typing_minutes', 0)} 分钟 |",
        f"| 娱乐社交 | {fmt_duration(stats.get('slacking_seconds', 0))} |",
        f"| 最长专注 | {longest.get('minutes', 0)} 分钟 · {_cell(longest.get('app', '—'))} |",
        f"| 音乐 | {(stats.get('music') or {}).get('plays', 0)} 段 |",
        f"| 截图 | {(stats.get('screenshots') or {}).get('count', 0)} 张 |",
        f"| 熬夜天数 | {stats.get('night_owl_days', 0)} 天 |",
        "",
        "## 每日活跃",
        "",
        f"`{spark}`",
        "",
    ]
    if quote:
        lines += ["## 本周一句", "", f"> {quote}", ""]
    if suggestion:
        lines += ["## 给下周", "", suggestion, ""]
    lines += [
        "---",
        "",
        f"*由浮生手账自动生成 · {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} · "
        f"{'大模型' if source == 'llm' else '离线叙事'}*",
        "",
    ]
    return "\n".join(lines)


def generate(
    ctx: AppContext,
    week: str | None = None,
    *,
    force: bool = False,
    job=None,
) -> dict:
    label = normalize_week(week)
    existing = ctx.db.get_report("weekly", label)
    if existing and not force:
        raw_path = str(existing.get("path") or "")
        path = Path(raw_path) if raw_path else None
        if path and path.is_file():
            return {
                "status": "exists",
                "kind": "weekly",
                "period": label,
                "path": str(path),
                "source": (existing.get("extra") or {}).get("source", ""),
            }
    start_day, end_day = week_from_label(label)
    if job is not None:
        try:
            job.set_message(f"正在回顾 {label} 这一周…")
        except Exception:
            pass
    stats = period(ctx, start_day, end_day, "weekly", label)
    if int(stats.get("days_active") or 0) == 0 and not force:
        return {
            "status": "skipped",
            "kind": "weekly",
            "period": label,
            "reason": "这一周还没有足够的数据。",
        }
    nickname = str(ctx.config.get("app.nickname", "你") or "你")
    fallback = compose_weekly(stats, nickname)
    narrative, source, note = compose(
        ctx,
        system=WEEKLY_SYSTEM,
        prompt=weekly_user_prompt(stats, nickname),
        fallback=fallback,
        required=["title", "summary", "quote"],
        text_limits={
            "title": 50,
            "summary": 500,
            "suggestion": 200,
            "quote": 120,
        },
        list_limits={"highlights": (180, 3)},
        job=job,
        message="大模型正在写这一周的周记…",
        max_tokens=1200,
    )
    if note:
        logger.info("周报使用离线叙事：%s", note)
    markdown = _render(label, stats, narrative, source)
    path = ctx.config.reports_dir / f"{label}.md"
    atomic_write_text(path, markdown)
    extra = {
        "title": str(narrative.get("title") or ""),
        "source": source,
        "model": str(ctx.config.get("ai.model", "")) if source == "llm" else "",
        "llm_note": note,
        "summary": str(narrative.get("summary") or ""),
        "highlights": narrative.get("highlights") or [],
        "suggestion": narrative.get("suggestion") or "",
        "quote": narrative.get("quote") or "",
        "stats": {
            "active_seconds": stats.get("active_seconds"),
            "days_active": stats.get("days_active"),
            "night_owl_days": stats.get("night_owl_days"),
        },
    }
    ctx.db.upsert_report(
        kind="weekly",
        period=label,
        path=str(path),
        mood_score=mood_from_score((stats.get("mood") or {}).get("avg") or 3)["score"],
        data=extra,
    )
    return {
        "status": "ok",
        "kind": "weekly",
        "period": label,
        "path": str(path),
        "source": source,
    }
