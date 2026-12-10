"""每日手账生成流水线：统计 → AI/离线叙事 → 封面 → Markdown → 成就。"""
from __future__ import annotations

import datetime
import json
import re
import threading
from pathlib import Path

from ..ai.images import ImageService
from ..ai.llm import LLMClient
from ..ai.offline import compose_journal
from ..ai.sound import SoundService
from ..ai.prompts import JOURNAL_SYSTEM, build_cover_prompt, journal_user_prompt
from ..collectors.weather import WeatherService
from ..context import AppContext
from ..utils import (
    atomic_write_text,
    day_to_date,
    fmt_duration,
    fmt_hm,
    fmt_number,
    get_logger,
    now_ts,
    parse_day,
    today_str,
    truncate,
    weekday_cn,
)
from .achievements import evaluate
from .stats import daily, mood_from_score

logger = get_logger("journal")

AI_TEXT_FIELDS = {
    "title": 40,
    "opening": 400,
    "focus_note": 200,
    "music_note": 200,
    "quote": 120,
    "letter": 160,
}


def _clean(text: str, limit: int = 500) -> str:
    value = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    value = value.lstrip("# ").strip()
    return value[:limit]


def _md_cell(text: str, limit: int = 80) -> str:
    value = _clean(text, limit).replace("\n", " ").replace("|", "\\|")
    return value or "—"


def _quote_block(text: str, meta: str = "") -> str:
    lines = (text or "").strip().splitlines() or [""]
    body = "\n".join("> " + line for line in lines)
    if meta:
        body += f"\n>\n> — {meta}"
    return body


def _blank_narrative(day: str, weather: str) -> dict:
    return {
        "mood_score": 3,
        "mood": "平静",
        "title": "今天，留白",
        "opening": (
            "今天没有采集到太多痕迹。屏幕安静着，或者你只是把时间交给了屏幕之外的世界。"
            "留白也是一页手账，它诚实地记录了一次缺席。"
        ),
        "highlights": ["空白也是一种记录。"],
        "focus_note": "没有专注段也没有关系。休息不是效率的敌人。",
        "music_note": "今天没有音乐的切片，安静本身就是背景音。",
        "quote": "有些日子不需要被填满。",
        "letter": "明天见，哪怕只是打个照面。",
        "tags": ["留白"],
        "image_prompt": "",
        "source": "offline",
    }


def _narrate(ctx: AppContext, stats: dict, job=None) -> tuple[dict, str, str]:
    nickname = str(ctx.config.get("app.nickname", "你") or "你")
    fallback = compose_journal(stats, nickname)
    client = LLMClient(ctx.config)
    if not client.ready():
        return fallback, "offline", ""
    if job is not None:
        try:
            job.set_message("大模型正在写今天的手账…")
        except Exception:
            pass
    ai = client.chat_json(
        JOURNAL_SYSTEM,
        journal_user_prompt(stats, nickname),
        max_tokens=int(ctx.config.get("ai.max_tokens", 2200) or 2200),
    )
    if not isinstance(ai, dict):
        return fallback, "offline", "大模型返回为空或无法解析"
    required = ["title", "opening", "quote", "letter"]
    if not all(isinstance(ai.get(k), str) and ai.get(k, "").strip() for k in required):
        return fallback, "offline", "大模型输出缺少关键字段"

    result = dict(fallback)
    for key, limit in AI_TEXT_FIELDS.items():
        value = ai.get(key)
        if isinstance(value, str) and value.strip():
            result[key] = _clean(value, limit)
    highlights = ai.get("highlights")
    if isinstance(highlights, list):
        cleaned = [_clean(str(item), 140) for item in highlights if str(item).strip()]
        if cleaned:
            result["highlights"] = cleaned[:4]
    tags = ai.get("tags")
    if isinstance(tags, list):
        cleaned_tags = [
            str(tag).strip().lstrip("#")[:12]
            for tag in tags
            if str(tag).strip()
        ]
        if cleaned_tags:
            result["tags"] = list(dict.fromkeys(cleaned_tags))[:6]
    score = ai.get("mood_score")
    try:
        score_value = int(round(float(score)))
        if 1 <= score_value <= 5:
            result["mood_score"] = score_value
            mood = ai.get("mood")
            if isinstance(mood, str) and 0 < len(mood.strip()) <= 8:
                result["mood"] = mood.strip()
            else:
                result["mood"] = mood_from_score(score_value)["label"]
    except Exception:
        pass
    image_prompt = ai.get("image_prompt")
    if isinstance(image_prompt, str) and image_prompt.strip():
        result["image_prompt"] = _clean(image_prompt, 600)
    result["source"] = "llm"
    return result, "llm", ""


def _render_markdown(
    day: str,
    stats: dict,
    narrative: dict,
    cover_rel: str,
    source: str,
    model_label: str,
    image_provider: str,
    sound_rel: str = "",
    sound_title: str = "",
    sound_provider: str = "",
) -> str:
    d = day_to_date(day)
    weather = stats.get("weather_summary") or ""
    date_line = f"{d.year} 年 {d.month} 月 {d.day} 日 · 星期{weekday_cn(day)}"
    if weather:
        date_line += f" · {weather}"
    title = _clean(str(narrative.get("title") or "今天"), 40)
    mood = str(narrative.get("mood") or "平静")[:8]
    mood_score = int(narrative.get("mood_score") or 3)
    tags = [str(t)[:12] for t in (narrative.get("tags") or []) if str(t).strip()][:6]
    if not tags:
        tags = ["日常"]

    typing_text = f"{stats.get('typing_minutes', 0)} 分钟"
    if stats.get("typing_estimated"):
        typing_text = f"约 {stats.get('typing_minutes', 0)} 分钟"
    elif stats.get("keystrokes"):
        typing_text += f"（{fmt_number(stats.get('keystrokes', 0))} 次按键）"

    focus_count = len(stats.get("focus_sessions") or [])
    longest = int(stats.get("longest_focus_minutes") or 0)
    focus_text = (
        f"{focus_count} 段 · 最长 {longest} 分钟" if focus_count else "—"
    )
    music = stats.get("music") or {}
    music_text = (
        f"{music.get('count', 0)} 段 · {music.get('songs_count', 0)} 首"
        if music.get("count")
        else "—"
    )
    private_seconds = int(stats.get("private_seconds") or 0)

    lines: list[str] = []
    lines.append("---")
    lines.append(f"date: {day}")
    lines.append(f"mood: {json.dumps(mood, ensure_ascii=False)}")
    lines.append(f"mood_score: {mood_score}")
    lines.append(f"tags: {json.dumps(tags, ensure_ascii=False)}")
    lines.append(f"weather: {json.dumps(weather, ensure_ascii=False)}")
    lines.append(f"cover: {json.dumps(cover_rel, ensure_ascii=False)}")
    if sound_rel:
        lines.append(f"sound: {json.dumps(sound_rel, ensure_ascii=False)}")
        lines.append(f"sound_title: {json.dumps(sound_title, ensure_ascii=False)}")
    lines.append(f"source: {json.dumps(source, ensure_ascii=False)}")
    lines.append("---")
    lines.append("")
    lines.append(f"# {title}")
    lines.append("")
    lines.append(f"> {date_line}")
    lines.append("")
    if cover_rel:
        lines.append(f"![今日心情插画]({cover_rel})")
        lines.append("")
    if sound_rel:
        title_text = _clean(sound_title or "今天的背景音", 24)
        title_text = title_text.replace("[", "（").replace("]", "）")
        lines.append(f"▶ [今日旋律 · {title_text}]({sound_rel})")
        lines.append("")
    lines.append("## 今日总览")
    lines.append("")
    lines.append("| 指标 | 数据 |")
    lines.append("| --- | --- |")
    lines.append(f"| 活跃时长 | {_md_cell(fmt_duration(stats.get('active_seconds', 0)))} |")
    lines.append(f"| 打字 | {_md_cell(typing_text)} |")
    lines.append(f"| 娱乐社交 | {_md_cell(fmt_duration(stats.get('slacking_seconds', 0)))} |")
    lines.append(f"| 深度专注 | {_md_cell(focus_text)} |")
    lines.append(f"| 应用切换 | {stats.get('context_switches', 0)} 次 |")
    lines.append(f"| 音乐 | {_md_cell(music_text)} |")
    lines.append(f"| 截图 | {stats.get('screenshots', {}).get('count', 0)} 张 |")
    lines.append(f"| 好句 | {stats.get('quotes', {}).get('count', 0)} 条 |")
    lines.append(f"| 心情 | {_md_cell(mood)} · {mood_score}/5 |")
    if private_seconds:
        lines.append(f"| 隐私守护 | {_md_cell(fmt_duration(private_seconds))} |")
    lines.append("")

    opening = _clean(str(narrative.get("opening") or ""), 800)
    if opening:
        lines.append("## 写给你的一天")
        lines.append("")
        lines.append(opening)
        lines.append("")
    highlights = [
        _clean(str(h), 180)
        for h in (narrative.get("highlights") or [])
        if str(h).strip()
    ][:4]
    if highlights:
        lines.append("### 今日高光")
        lines.append("")
        for item in highlights:
            lines.append(f"- {item}")
        lines.append("")
    focus_note = _clean(str(narrative.get("focus_note") or ""), 300)
    music_note = _clean(str(narrative.get("music_note") or ""), 300)
    if focus_note:
        lines.append("### 专注与走神")
        lines.append("")
        lines.append(focus_note)
        lines.append("")
    if music_note:
        lines.append("### 音乐切片")
        lines.append("")
        lines.append(music_note)
        lines.append("")

    categories = stats.get("categories") or []
    if categories:
        lines.append("## 时间去了哪里")
        lines.append("")
        lines.append("| 类别 | 时长 | 占比 |")
        lines.append("| --- | --- | --- |")
        for cat in categories[:8]:
            lines.append(
                f"| {_md_cell(cat.get('category'))} | "
                f"{_md_cell(fmt_duration(cat.get('seconds', 0)))} | "
                f"{round(float(cat.get('share', 0)) * 100)}% |"
            )
        lines.append("")
        apps = stats.get("apps") or []
        if apps:
            lines.append("最常出现的应用：")
            lines.append("")
            for app in apps[:6]:
                lines.append(
                    f"- **{_md_cell(app.get('app'))}** · {_md_cell(app.get('category'))} · "
                    f"{fmt_duration(app.get('seconds', 0))}"
                )
            lines.append("")

    focus_sessions = stats.get("focus_sessions") or []
    if focus_sessions:
        lines.append("## 专注时间线")
        lines.append("")
        for item in focus_sessions[:5]:
            lines.append(
                f"- {item.get('start_hm')} – {item.get('end_hm')} · "
                f"「{_md_cell(item.get('app'))}」 · {item.get('minutes')} 分钟"
            )
        lines.append("")

    shots = stats.get("screenshots") or {}
    if shots.get("count"):
        times = "、".join(item.get("hm", "") for item in (shots.get("items") or [])[:8])
        lines.append("## 屏幕里的小事")
        lines.append("")
        lines.append(f"今天留下了 {shots.get('count', 0)} 张截图。{('时间：' + times) if times else ''}")
        lines.append("")
    quotes = (stats.get("quotes") or {}).get("items") or []
    if quotes:
        lines.append("### 捡到的话")
        lines.append("")
        sorted_quotes = sorted(quotes, key=lambda q: -len(q.get("text") or ""))[:3]
        for quote in sorted_quotes:
            meta = quote.get("hm", "")
            if quote.get("app"):
                meta += f" 从 {quote.get('app')}"
            lines.append(_quote_block(quote.get("text", ""), meta.strip()))
            lines.append("")

    quote = _clean(str(narrative.get("quote") or ""), 120)
    letter = _clean(str(narrative.get("letter") or ""), 200)
    if quote:
        lines.append("## 今日一句")
        lines.append("")
        lines.append(f"> {quote}")
        lines.append("")
    if letter:
        lines.append("## 给明天的你")
        lines.append("")
        lines.append(letter)
        lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(" ".join("#" + tag for tag in tags))
    lines.append("")
    source_text = "大模型" if source == "llm" else "离线叙事"
    if source == "llm" and model_label:
        source_text += f" · {model_label}"
    if image_provider:
        source_text += f" · 封面 {image_provider}"
    if sound_provider:
        source_text += f" · 旋律 {sound_provider}"
    lines.append(
        f"*由浮生手账自动生成 · {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} · {source_text}*"
    )
    lines.append("")
    return "\n".join(lines)


def _has_data(stats: dict) -> bool:
    return bool(
        stats.get("active_seconds")
        or stats.get("sessions_count")
        or (stats.get("music") or {}).get("count")
        or (stats.get("screenshots") or {}).get("count")
        or (stats.get("quotes") or {}).get("count")
    )


def _apply_desktop_effects(ctx: AppContext, cover_path: str, title: str, quote: str, letter: str) -> None:
    try:
        from ..extras import desktop
    except Exception:
        return
    if bool(ctx.config.get("features.tts", False)):
        desktop.speak_async(
            desktop.journal_speech_text(title, quote, letter), ctx.config.data_dir
        )
    if bool(ctx.config.get("features.wallpaper", False)) and cover_path:
        desktop.apply_wallpaper(cover_path)


def generate(
    ctx: AppContext,
    day: str | None = None,
    *,
    force: bool = False,
    no_image: bool = False,
    job=None,
    desktop_effects: bool = True,
) -> dict:
    day = parse_day(day)
    try:
        return _generate(
            ctx,
            day,
            force=force,
            no_image=no_image,
            job=job,
            desktop_effects=desktop_effects,
        )
    except Exception as exc:
        logger.exception("生成手账失败 %s: %s", day, exc)
        try:
            ctx.db.set_journal_error(day, str(exc))
        except Exception:
            pass
        raise


def _generate(
    ctx: AppContext,
    day: str,
    *,
    force: bool,
    no_image: bool,
    job,
    desktop_effects: bool,
) -> dict:
    existing = ctx.db.get_journal(day)
    if existing and existing.get("status") == "ok" and not force:
        raw_path = str(existing.get("path") or "")
        path = Path(raw_path) if raw_path else None
        if path and path.is_file():
            return {
                "status": "exists",
                "day": day,
                "path": str(path),
                "cover": existing.get("cover", ""),
                "title": existing.get("title", ""),
                "mood": existing.get("mood", ""),
                "source": (existing.get("extra") or {}).get("source", ""),
                "achievements": [],
            }

    if job is not None:
        try:
            job.set_message("正在读取今天的生活数据…")
        except Exception:
            pass

    # 天气先入库，统计时才能带上。补写过去的日子不再抓「今天」的天气。
    if day == today_str():
        try:
            WeatherService(ctx).ensure(day)
        except Exception as exc:
            logger.debug("天气补抓失败: %s", exc)

    stats = daily(ctx, day)
    empty_day = not _has_data(stats)
    if empty_day and not force:
        return {
            "status": "skipped",
            "day": day,
            "reason": "今天还没有采集到活动数据，等你有了一点痕迹再来写。",
            "achievements": [],
        }

    if empty_day:
        narrative = _blank_narrative(day, stats.get("weather_summary") or "")
        source = "offline"
        note = ""
    else:
        narrative, source, note = _narrate(ctx, stats, job)

    mood_score = int(narrative.get("mood_score") or 3)
    mood_info = mood_from_score(mood_score)
    image_stats = dict(stats)
    image_stats["mood"] = {
        "score": mood_score,
        "label": narrative.get("mood") or mood_info["label"],
        "color": mood_info["color"],
    }

    cover_rel = ""
    cover_provider = ""
    cover_path = ""
    image_error = ""
    if not no_image:
        if job is not None:
            try:
                job.set_message("正在画今天的心情封面…")
            except Exception:
                pass
        try:
            image_service = ImageService(ctx)
            prompt = build_cover_prompt(narrative.get("image_prompt"), image_stats)
            cover = image_service.generate(day, prompt, stats=image_stats, force=False)
            cover_rel = cover.get("rel", "")
            cover_provider = cover.get("provider", "")
            cover_path = cover.get("path", "")
            image_error = cover.get("error", "")
        except Exception as exc:
            logger.warning("封面生成失败，使用无封面模式: %s", exc)
            image_error = str(exc)

    sound_rel = ""
    sound_provider = ""
    sound_title = ""
    sound_error = ""
    if bool(ctx.config.get("features.daily_soundtrack", False)):
        if job is not None:
            try:
                job.set_message("正在写今天的旋律…")
            except Exception:
                pass
        try:
            sound = SoundService(ctx).generate(day, image_stats, force=False)
            sound_rel = sound.get("rel", "")
            sound_provider = sound.get("provider", "")
            sound_title = sound.get("title", "")
            sound_error = sound.get("error", "")
        except Exception as exc:
            logger.warning("环境音乐生成失败: %s", exc)
            sound_error = str(exc)

    markdown = _render_markdown(
        day,
        stats,
        narrative,
        cover_rel,
        source,
        str(ctx.config.get("ai.model", "")) if source == "llm" else "",
        cover_provider,
        sound_rel,
        sound_title,
        sound_provider,
    )
    path = ctx.config.journal_dir / f"{day}.md"
    atomic_write_text(path, markdown)

    summary = truncate(_clean(str(narrative.get("opening") or ""), 300), 160)
    extra = {
        "source": source,
        "model": str(ctx.config.get("ai.model", "")) if source == "llm" else "",
        "cover_provider": cover_provider,
        "image_error": image_error[:300],
        "sound": sound_rel,
        "sound_title": sound_title,
        "sound_provider": sound_provider,
        "sound_error": sound_error[:300],
        "llm_note": note,
        "quote": str(narrative.get("quote") or ""),
        "letter": str(narrative.get("letter") or ""),
        "generated_ts": now_ts(),
        "stats": {
            "active_seconds": stats.get("active_seconds"),
            "typing_minutes": stats.get("typing_minutes"),
            "typing_estimated": stats.get("typing_estimated"),
            "slacking_seconds": stats.get("slacking_seconds"),
            "longest_focus_minutes": stats.get("longest_focus_minutes"),
            "context_switches": stats.get("context_switches"),
            "music_count": (stats.get("music") or {}).get("count"),
            "screenshots": (stats.get("screenshots") or {}).get("count"),
            "quotes": (stats.get("quotes") or {}).get("count"),
            "night_owl": stats.get("night_owl"),
            "weather": stats.get("weather_summary"),
        },
    }
    ctx.db.upsert_journal(
        day=day,
        path=str(path),
        cover=cover_rel,
        title=str(narrative.get("title") or ""),
        mood=str(narrative.get("mood") or mood_info["label"]),
        mood_score=mood_score,
        summary=summary,
        tags=list(narrative.get("tags") or []),
        data=extra,
        status="ok",
    )

    new_badges: list[dict] = []
    if bool(ctx.config.get("features.achievements", True)):
        try:
            new_badges = evaluate(ctx, day)
        except Exception as exc:
            logger.warning("成就结算失败: %s", exc)

    if desktop_effects:
        try:
            _apply_desktop_effects(
                ctx,
                cover_path,
                str(narrative.get("title") or ""),
                str(narrative.get("quote") or ""),
                str(narrative.get("letter") or ""),
            )
        except Exception:
            pass

    if job is not None:
        try:
            job.set_message("手账写好了")
        except Exception:
            pass

    return {
        "status": "ok",
        "day": day,
        "path": str(path),
        "cover": cover_rel,
        "title": str(narrative.get("title") or ""),
        "mood": str(narrative.get("mood") or mood_info["label"]),
        "mood_score": mood_score,
        "source": source,
        "cover_provider": cover_provider,
        "image_error": image_error,
        "sound": sound_rel,
        "sound_title": sound_title,
        "sound_provider": sound_provider,
        "sound_error": sound_error,
        "achievements": new_badges,
    }
