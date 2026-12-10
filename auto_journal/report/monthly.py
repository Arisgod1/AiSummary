"""月度报告：数据画像、AI 叙事、分享卡。"""
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

from ..ai.offline import compose_monthly
from ..ai.prompts import MONTHLY_SYSTEM, monthly_user_prompt
from ..context import AppContext
from ..utils import (
    atomic_write_text,
    fmt_duration,
    get_logger,
    month_bounds,
    month_display,
    shift_month,
    today_str,
)
from .narrative import compose
from .sharecard import generate_monthly_card
from .stats import mood_from_score, period

logger = get_logger("monthly")


def _cell(text: str, limit: int = 80) -> str:
    value = re.sub(r"\s+", " ", str(text or "")).strip().replace("|", "\\|")
    return value[:limit] or "—"


def _sparkline(values: list[int]) -> str:
    chars = "▁▂▃▄▅▆▇█"
    peak = max(values) if values and max(values) > 0 else 1
    return "".join(
        chars[min(7, max(0, int(value / peak * 7)))] if value > 0 else "·"
        for value in values
    )


def normalize_month(month: str | None) -> str:
    if month and re.fullmatch(r"\d{4}-\d{2}", month):
        year, mon = int(month[:4]), int(month[5:7])
        if 1 <= mon <= 12:
            return f"{year:04d}-{mon:02d}"
    return shift_month(today_str()[:7], -1)


def _render(
    month: str,
    stats: dict,
    narrative: dict,
    share_rel: str,
    source: str,
) -> str:
    display = month_display(month)
    mood_avg = (stats.get("mood") or {}).get("avg")
    mood = mood_from_score(mood_avg if mood_avg is not None else 3)
    keywords = [
        str(k).lstrip("#")
        for k in (narrative.get("keywords") or [])
        if str(k).strip()
    ][:10]
    highlights = [str(h).strip() for h in (narrative.get("highlights") or []) if str(h).strip()]
    suggestions = [str(s).strip() for s in (narrative.get("suggestions") or []) if str(s).strip()]
    daily = stats.get("daily") or []
    active_values = [round(int(d.get("active_seconds") or 0) / 60) for d in daily]
    mood_trail = "".join(
        ["🌑", "🌒", "🌓", "🌔", "🌕"][min(4, max(1, int(d.get("mood_score") or 0)) - 1)]
        if d.get("mood_score")
        else "·"
        for d in daily
    )
    longest = (stats.get("focus") or {}).get("longest") or {}
    music = stats.get("music") or {}
    top_songs = music.get("top") or []
    weather = stats.get("weather_insight") or {}
    night_days = int(stats.get("night_owl_days") or 0)
    days_active = int(stats.get("days_active") or 0)
    days_total = int(stats.get("days_total") or 0)

    lines: list[str] = []
    lines.append("---")
    lines.append("kind: monthly")
    lines.append(f"period: {month}")
    lines.append(f"mood_score: {mood['score']}")
    lines.append(f"source: {json.dumps(source, ensure_ascii=False)}")
    lines.append("---")
    lines.append("")
    lines.append(f"# {narrative.get('title') or display}")
    lines.append("")
    lines.append(
        f"> {display} · {days_total} 天里有 {days_active} 天在场 · 平均心情「{mood['label']}」"
    )
    lines.append("")
    summary = str(narrative.get("summary") or "").strip()
    if summary:
        lines.append(summary)
        lines.append("")
    if highlights:
        lines.append("## 这个月的三件小事")
        lines.append("")
        for item in highlights[:4]:
            lines.append(f"- {item}")
        lines.append("")
    lines.append("## 数据画像")
    lines.append("")
    lines.append("| 指标 | 数据 |")
    lines.append("| --- | --- |")
    lines.append(f"| 活跃时长 | {round(int(stats.get('active_seconds') or 0) / 3600, 1)} 小时 |")
    lines.append(f"| 在场天数 | {days_active} / {days_total} 天 |")
    typing = f"{stats.get('typing_minutes', 0)} 分钟"
    if stats.get("typing_estimated"):
        typing = f"约 {typing}"
    lines.append(f"| 打字 | {typing} |")
    lines.append(f"| 娱乐社交 | {fmt_duration(stats.get('slacking_seconds', 0))} |")
    lines.append(
        f"| 最长专注 | {longest.get('minutes', 0)} 分钟 · {_cell(longest.get('app', '—'))} |"
    )
    lines.append(f"| 深度专注 | {(stats.get('focus') or {}).get('deep_count', 0)} 段 |")
    lines.append(
        f"| 音乐 | {music.get('plays', 0)} 段 · {music.get('songs_count', 0)} 首 |"
    )
    lines.append(f"| 截图 | {(stats.get('screenshots') or {}).get('count', 0)} 张 |")
    lines.append(f"| 好句 | {(stats.get('quotes') or {}).get('count', 0)} 条 |")
    lines.append(f"| 熬夜天数 | {night_days} 天 |")
    lines.append(f"| 平均心情 | {mood_avg if mood_avg is not None else '—'} / 5 |")
    busiest = stats.get("busiest_day") or {}
    if busiest.get("day"):
        lines.append(
            f"| 最忙的一天 | {busiest['day']} · {round(busiest.get('active_seconds', 0) / 3600, 1)} 小时 |"
        )
    lines.append("")

    if daily:
        lines.append("## 每日活跃")
        lines.append("")
        lines.append(f"`{_sparkline(active_values)}`")
        lines.append("")
        lines.append(f"> 情绪轨迹（从左到右）：{mood_trail}")
        lines.append("")

    categories = stats.get("categories") or []
    if categories:
        lines.append("## 时间去了哪里")
        lines.append("")
        lines.append("| 类别 | 时长 | 占比 |")
        lines.append("| --- | --- | --- |")
        for cat in categories[:8]:
            lines.append(
                f"| {_cell(cat.get('category'))} | {fmt_duration(cat.get('seconds', 0))} | "
                f"{round(float(cat.get('share', 0)) * 100)}% |"
            )
        lines.append("")

    apps = stats.get("apps") or []
    if apps:
        lines.append("## 最常出现的应用")
        lines.append("")
        for index, app in enumerate(apps[:8], start=1):
            lines.append(
                f"{index}. **{_cell(app.get('app'))}** · {_cell(app.get('category'))} · "
                f"{fmt_duration(app.get('seconds', 0))}"
            )
        lines.append("")

    if top_songs:
        lines.append("## 战歌榜")
        lines.append("")
        for index, song in enumerate(top_songs[:5], start=1):
            artist = f" · {song.get('artist')}" if song.get("artist") else ""
            lines.append(
                f"{index}. 《{_cell(song.get('song'), 60)}》{artist} · "
                f"{song.get('plays', 0)} 次 · {fmt_duration(song.get('seconds', 0))}"
            )
        lines.append("")

    if weather.get("rainy_days") and weather.get("clear_days"):
        rain_avg = weather.get("rain_active_avg")
        clear_avg = weather.get("clear_active_avg")
        if rain_avg is not None and clear_avg is not None:
            lines.append("## 天气与状态")
            lines.append("")
            lines.append(
                f"晴天平均活跃 {round(clear_avg / 3600, 1)} 小时，"
                f"雨雪天平均活跃 {round(rain_avg / 3600, 1)} 小时。"
                f"（样本：晴 {weather.get('clear_days')} 天 / 雨雪 {weather.get('rainy_days')} 天）"
            )
            if weather.get("rain_mood_avg") is not None and weather.get("clear_mood_avg") is not None:
                lines.append(
                    f"晴天的平均心情 {weather.get('clear_mood_avg')}，"
                    f"雨雪天 {weather.get('rain_mood_avg')}。"
                )
            lines.append("")

    night_note = str(narrative.get("night_note") or "").strip()
    if night_note:
        lines.append("## 夜晚与睡眠")
        lines.append("")
        lines.append(night_note)
        lines.append("")
    mood_note = str(narrative.get("mood_note") or "").strip()
    if mood_note:
        lines.append("## 情绪的底色")
        lines.append("")
        lines.append(mood_note)
        lines.append("")
    music_note = str(narrative.get("music_note") or "").strip()
    if music_note:
        lines.append("## 音乐与陪伴")
        lines.append("")
        lines.append(music_note)
        lines.append("")
    if suggestions:
        lines.append("## 下个月的小建议")
        lines.append("")
        for item in suggestions[:3]:
            lines.append(f"- {item}")
        lines.append("")
    quote = str(narrative.get("quote") or "").strip()
    if quote:
        lines.append("## 本月一句")
        lines.append("")
        lines.append(f"> {quote}")
        lines.append("")
    if share_rel:
        lines.append(
            f"分享卡：`{Path(share_rel).name}`（与本月报放在同一目录，也可在网页报告页下载）"
        )
        lines.append("")
    lines.append("---")
    lines.append("")
    if keywords:
        lines.append(" ".join("#" + tag for tag in keywords))
        lines.append("")
    source_text = "大模型" if source == "llm" else "离线叙事"
    lines.append(
        f"*由浮生手账自动生成 · {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} · {source_text}*"
    )
    lines.append("")
    return "\n".join(lines)


def generate(
    ctx: AppContext,
    month: str | None = None,
    *,
    force: bool = False,
    job=None,
    share_card: bool = True,
) -> dict:
    month = normalize_month(month)
    existing = ctx.db.get_report("monthly", month)
    if existing and not force:
        raw_path = str(existing.get("path") or "")
        path = Path(raw_path) if raw_path else None
        if path and path.is_file():
            return {
                "status": "exists",
                "kind": "monthly",
                "period": month,
                "path": str(path),
                "sharecard": (existing.get("extra") or {}).get("sharecard", ""),
                "mood_score": existing.get("mood_score"),
                "source": (existing.get("extra") or {}).get("source", ""),
            }
    start_day, end_day = month_bounds(month)
    if job is not None:
        try:
            job.set_message(f"正在汇总 {month_display(month)} 的数据…")
        except Exception:
            pass
    stats = period(ctx, start_day, end_day, "monthly", month)
    if int(stats.get("days_active") or 0) == 0 and not force:
        return {
            "status": "skipped",
            "kind": "monthly",
            "period": month,
            "reason": "这个月还没有足够的数据。",
        }

    nickname = str(ctx.config.get("app.nickname", "你") or "你")
    fallback = compose_monthly(stats, nickname)
    narrative, source, note = compose(
        ctx,
        system=MONTHLY_SYSTEM,
        prompt=monthly_user_prompt(stats, nickname),
        fallback=fallback,
        required=["title", "summary", "quote"],
        text_limits={
            "title": 60,
            "summary": 600,
            "mood_note": 300,
            "music_note": 300,
            "night_note": 300,
            "quote": 160,
        },
        list_limits={
            "highlights": (220, 4),
            "suggestions": (180, 3),
            "keywords": (20, 10),
        },
        job=job,
        message="大模型正在写这个月的报告…",
    )
    if source == "offline" and note:
        logger.info("月报使用离线叙事：%s", note)

    share_rel = ""
    if share_card and bool(ctx.config.get("features.share_card", True)):
        if job is not None:
            try:
                job.set_message("正在排版分享卡…")
            except Exception:
                pass
        try:
            share_rel = generate_monthly_card(ctx, stats, narrative, month)
        except Exception as exc:
            logger.warning("分享卡生成失败: %s", exc)

    markdown = _render(month, stats, narrative, share_rel, source)
    path = ctx.config.reports_dir / f"{month}.md"
    atomic_write_text(path, markdown)

    mood_avg = (stats.get("mood") or {}).get("avg")
    extra = {
        "title": str(narrative.get("title") or ""),
        "source": source,
        "model": str(ctx.config.get("ai.model", "")) if source == "llm" else "",
        "llm_note": note,
        "sharecard": share_rel,
        "summary": str(narrative.get("summary") or ""),
        "highlights": narrative.get("highlights") or [],
        "suggestions": narrative.get("suggestions") or [],
        "keywords": narrative.get("keywords") or [],
        "stats": {
            "active_seconds": stats.get("active_seconds"),
            "days_active": stats.get("days_active"),
            "days_total": stats.get("days_total"),
            "night_owl_days": stats.get("night_owl_days"),
            "screenshots": (stats.get("screenshots") or {}).get("count"),
            "quotes": (stats.get("quotes") or {}).get("count"),
            "top_song": (stats.get("music") or {}).get("top_song"),
        },
    }
    ctx.db.upsert_report(
        kind="monthly",
        period=month,
        path=str(path),
        mood_score=mood_from_score(mood_avg if mood_avg is not None else 3)["score"],
        data=extra,
    )
    if job is not None:
        try:
            job.set_message("月报写好了")
        except Exception:
            pass
    return {
        "status": "ok",
        "kind": "monthly",
        "period": month,
        "path": str(path),
        "sharecard": share_rel,
        "mood_score": mood_from_score(mood_avg if mood_avg is not None else 3)["score"],
        "source": source,
    }
