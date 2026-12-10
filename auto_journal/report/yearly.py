"""年度回顾：十二个月、年度之最、给一年后的自己（时间胶囊）。"""
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

from ..ai.offline import compose_yearly
from ..ai.prompts import YEARLY_SYSTEM, yearly_user_prompt
from ..context import AppContext
from ..utils import (
    add_days,
    atomic_write_text,
    fmt_duration,
    get_logger,
    now_ts,
    today_str,
    year_bounds,
)
from . import capsules
from .narrative import compose
from .stats import mood_from_score, period

logger = get_logger("yearly")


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


def normalize_year(year: str | int | None) -> int:
    try:
        value = int(str(year)[:4])
        if 2000 <= value <= 2100:
            return value
    except Exception:
        pass
    return int(today_str()[:4]) - 1


def _render(
    year: int, stats: dict, narrative: dict, source: str, capsule: bool = False
) -> str:
    display = f"{year} 年度回顾"
    mood = mood_from_score((stats.get("mood") or {}).get("avg") or 3)
    days_active = int(stats.get("days_active") or 0)
    days_total = int(stats.get("days_total") or 0)
    daily = stats.get("daily") or []
    by_month = [0] * 12
    for item in daily:
        try:
            month_index = int(str(item.get("day"))[5:7]) - 1
            by_month[month_index] += round(int(item.get("active_seconds") or 0) / 60)
        except Exception:
            continue
    longest = (stats.get("focus") or {}).get("longest") or {}
    music = stats.get("music") or {}
    top_song = music.get("top_song") or {}
    highlights = [str(h).strip() for h in (narrative.get("highlights") or []) if str(h).strip()]
    keywords = [str(k).lstrip("#") for k in (narrative.get("keywords") or []) if str(k).strip()]
    letter = str(narrative.get("letter_to_future") or "").strip()
    quote = str(narrative.get("quote") or "").strip()
    busiest = stats.get("busiest_day") or {}

    lines = [
        "---",
        "kind: yearly",
        f"period: {year}",
        f"mood_score: {mood['score']}",
        f"source: {json.dumps(source, ensure_ascii=False)}",
        "---",
        "",
        f"# {narrative.get('title') or display}",
        "",
        f"> {display} · {days_total} 天里有 {days_active} 天在场 · 平均心情「{mood['label']}」",
        "",
    ]
    summary = str(narrative.get("summary") or "").strip()
    if summary:
        lines += [summary, ""]
    if highlights:
        lines += ["## 年度三件事", ""]
        for item in highlights[:4]:
            lines.append(f"- {item}")
        lines.append("")
    lines += [
        "## 年度数据",
        "",
        "| 指标 | 数据 |",
        "| --- | --- |",
        f"| 活跃时长 | {round(int(stats.get('active_seconds') or 0) / 3600, 1)} 小时 |",
        f"| 在场天数 | {days_active} / {days_total} 天 |",
        f"| 打字 | {stats.get('typing_minutes', 0)} 分钟 |",
        f"| 最长专注 | {longest.get('minutes', 0)} 分钟 · {_cell(longest.get('app', '—'))} |",
        f"| 音乐 | {music.get('plays', 0)} 段 · {music.get('songs_count', 0)} 首 |",
        f"| 截图 | {(stats.get('screenshots') or {}).get('count', 0)} 张 |",
        f"| 好句 | {(stats.get('quotes') or {}).get('count', 0)} 条 |",
        f"| 熬夜天数 | {stats.get('night_owl_days', 0)} 天 |",
        "",
    ]
    if busiest.get("day"):
        lines.append(
            f"> 最忙的一天是 {busiest['day']}，活跃了 {round(busiest.get('active_seconds', 0) / 3600, 1)} 小时。"
        )
        lines.append("")
    if top_song.get("song"):
        artist = f" · {top_song.get('artist')}" if top_song.get("artist") else ""
        lines.append(f"> 年度战歌：《{_cell(top_song.get('song'), 60)}》{artist}")
        lines.append("")
    lines += [
        "## 十二个月的呼吸",
        "",
        f"`{_sparkline(by_month)}`",
        "",
        "> 从左到右：1 月 → 12 月",
        "",
    ]
    if keywords:
        lines += ["## 年度关键词", "", " · ".join(keywords), ""]
    if letter:
        lines += ["## 写给一年后的你", ""]
        for paragraph in letter.split("\n\n"):
            paragraph = paragraph.strip()
            if paragraph:
                lines.append(paragraph)
                lines.append("")
        if capsule:
            lines.append("> 这封信已被封存为时间胶囊，将在一年后开启。")
            lines.append("")
    if quote:
        lines += ["## 年度一句", "", f"> {quote}", ""]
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
    year: str | int | None = None,
    *,
    force: bool = False,
    job=None,
) -> dict:
    year_value = normalize_year(year)
    label = str(year_value)
    existing = ctx.db.get_report("yearly", label)
    if existing and not force:
        raw_path = str(existing.get("path") or "")
        path = Path(raw_path) if raw_path else None
        if path and path.is_file():
            return {
                "status": "exists",
                "kind": "yearly",
                "period": label,
                "path": str(path),
                "source": (existing.get("extra") or {}).get("source", ""),
            }
    start_day, end_day = year_bounds(year_value)
    if job is not None:
        try:
            job.set_message(f"正在回望 {year_value} 年…")
        except Exception:
            pass
    stats = period(ctx, start_day, end_day, "yearly", label)
    if int(stats.get("days_active") or 0) == 0 and not force:
        return {
            "status": "skipped",
            "kind": "yearly",
            "period": label,
            "reason": "这一年还没有足够的数据。",
        }
    nickname = str(ctx.config.get("app.nickname", "你") or "你")
    fallback = compose_yearly(stats, nickname)
    narrative, source, note = compose(
        ctx,
        system=YEARLY_SYSTEM,
        prompt=yearly_user_prompt(stats, nickname),
        fallback=fallback,
        required=["title", "summary", "quote", "letter_to_future"],
        text_limits={
            "title": 60,
            "summary": 900,
            "letter_to_future": 1400,
            "quote": 160,
        },
        list_limits={
            "highlights": (220, 4),
            "keywords": (20, 10),
        },
        job=job,
        message="大模型正在写年度回顾与时间胶囊…",
        max_tokens=2600,
    )
    if note:
        logger.info("年报使用离线叙事：%s", note)

    capsule_id = 0
    capsule_open_day = ""
    letter = str(narrative.get("letter_to_future") or "").strip()
    if letter and bool(ctx.config.get("features.time_capsule", True)):
        meta_key = f"capsule_report.{label}"
        meta = ctx.db.meta_get(meta_key)
        if meta:
            # 重新生成年报时沿用已经封存的那枚胶囊，避免重复创建或丢掉入口
            try:
                capsule_id = int(meta.get("id") or 0)
            except (TypeError, ValueError):
                capsule_id = 0
            capsule_open_day = str(meta.get("open_day") or "")
        else:
            capsule_open_day = add_days(today_str(), 365)
            capsule_id = capsules.create(ctx, letter, capsule_open_day)
            if capsule_id:
                ctx.db.meta_set(
                    meta_key,
                    {
                        "id": capsule_id,
                        "open_day": capsule_open_day,
                        "created_ts": now_ts(),
                    },
                )

    markdown = _render(year_value, stats, narrative, source, capsule=bool(capsule_id))
    path = ctx.config.reports_dir / f"{label}-yearly.md"
    atomic_write_text(path, markdown)

    extra = {
        "title": str(narrative.get("title") or ""),
        "source": source,
        "model": str(ctx.config.get("ai.model", "")) if source == "llm" else "",
        "llm_note": note,
        "summary": str(narrative.get("summary") or ""),
        "highlights": narrative.get("highlights") or [],
        "keywords": narrative.get("keywords") or [],
        "capsule_id": capsule_id,
        "capsule_open_day": capsule_open_day,
        "stats": {
            "active_seconds": stats.get("active_seconds"),
            "days_active": stats.get("days_active"),
            "days_total": stats.get("days_total"),
        },
    }
    ctx.db.upsert_report(
        kind="yearly",
        period=label,
        path=str(path),
        mood_score=mood_from_score((stats.get("mood") or {}).get("avg") or 3)["score"],
        data=extra,
    )
    return {
        "status": "ok",
        "kind": "yearly",
        "period": label,
        "path": str(path),
        "capsule_id": capsule_id,
        "capsule_open_day": capsule_open_day,
        "source": source,
    }
