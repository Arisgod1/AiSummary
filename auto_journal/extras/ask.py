"""对话式回顾：有 LLM 时基于数据回答，无 LLM 时用本地规则引擎。"""
from __future__ import annotations

import json

from ..ai.llm import LLMClient
from ..ai.prompts import ASK_SYSTEM, compact_monthly
from ..context import AppContext
from ..report.stats import period
from ..utils import (
    add_days,
    fmt_duration,
    get_logger,
    now_ts,
    today_str,
    truncate,
)

logger = get_logger("ask")


def _offline_answer(stats: dict, question: str, focus_row: dict | None, days: int = 30) -> str:
    q = (question or "").lower()
    days_active = int(stats.get("days_active") or 0)
    music = stats.get("music") or {}
    top_song = music.get("top_song") or {}
    top_artist = music.get("top_artist") or {}
    night_days = int(stats.get("night_owl_days") or 0)
    screenshots = (stats.get("screenshots") or {}).get("count", 0)
    shot_by_day = (stats.get("screenshots") or {}).get("by_day") or {}
    quotes = (stats.get("quotes") or {}).get("count", 0)
    apps = stats.get("apps") or []
    top_app = apps[0].get("app") if apps else "屏幕"
    active_hours = round((stats.get("active_seconds") or 0) / 3600, 1)
    if days_active < 3:
        return (
            f"最近 {days} 天只有 {days_active} 天留下了记录，样本还太少，"
            "我暂时看不出稳定的规律。再让手账安静地记几天，我们再来聊。"
        )

    if any(word in q for word in ("专注", "心流", "最深", "沉下心", "深度")):
        if focus_row:
            return (
                f"近 {days} 天里，最像「深潜」的一次是 {focus_row.get('day')}，"
                f"你在「{focus_row.get('app')}」上累计了 "
                f"{round((focus_row.get('seconds') or 0) / 3600, 1)} 小时。"
                f"那天最长的一段专注有 {stats.get('focus', {}).get('longest', {}).get('minutes', 0)} 分钟。"
            )
        return "这段时间还没有出现超过 2 小时的同一应用专注。可以先从 25 分钟开始。"

    if any(word in q for word in ("熬夜", "晚睡", "几点睡", "作息", "睡眠", "半夜")):
        if night_days:
            return (
                f"近 {days} 天有 {night_days} 天在 23:30 之后还亮着屏。"
                f"你最晚的一次收工时间可以在「洞察」里看到。"
                "夜里的效率也许不错，但睡眠是第二天的地基。"
            )
        return f"近 {days} 天你几乎没有在 23:30 后长时间亮屏，作息很稳。"

    if any(word in q for word in ("歌", "音乐", "听", "战歌", "单曲")):
        if top_song.get("song"):
            artist = f" · {top_song.get('artist')}" if top_song.get("artist") else ""
            extra = f"，最常听的歌手是 {top_artist.get('artist')}。" if top_artist.get("artist") else "。"
            return (
                f"近 {days} 天里，循环冠军是《{top_song.get('song')}》{artist}，"
                f"累计 {fmt_duration(top_song.get('seconds', 0))}。"
                f"一共听了 {music.get('plays', 0)} 段音乐{extra}"
            )
        return "这段时间手账里没有捕捉到音乐播放。安静的房间也算一种配乐。"

    if any(word in q for word in ("截图", "照片", "相册")):
        if screenshots:
            peak_day = max(shot_by_day.items(), key=lambda kv: kv[1])[0] if shot_by_day else ""
            peak = f"，截图最多的是 {peak_day}" if peak_day else ""
            return f"近 {days} 天你留下了 {screenshots} 张截图{peak}。它们像给日子夹的书签。"
        return "这段时间还没有发现新的截图。"

    if any(word in q for word in ("摸鱼", "娱乐", "玩", "放松", "社交")):
        slacking = int(stats.get("slacking_seconds") or 0)
        daily = stats.get("daily") or []
        peak = max(daily, key=lambda d: int(d.get("slacking_seconds") or 0), default=None)
        detail = f"，最松弛的是 {peak.get('day')}" if peak and peak.get("slacking_seconds") else ""
        return (
            f"近 {days} 天娱乐社交一共 {fmt_duration(slacking)}{detail}。"
            "摸鱼不是罪，是大脑在开窗通风。"
        )

    if any(word in q for word in ("打字", "键盘", "按键")):
        return (
            f"近 {days} 天有打字记录的分钟数约为 {stats.get('typing_minutes', 0)} 分钟，"
            f"累计按键 {stats.get('keystrokes', 0)} 次。记得让手腕也休息。"
        )

    if any(word in q for word in ("早起", "早上")):
        early = int(stats.get("early_days") or 0)
        return f"近 {days} 天有 {early} 天在早上 7 点前就开始了活动。早上的时间很贵。"

    if any(word in q for word in ("最忙", "最闲", "哪天")):
        busiest = stats.get("busiest_day") or {}
        quietest = stats.get("quietest_day") or {}
        parts = []
        if busiest.get("day"):
            parts.append(
                f"最忙的是 {busiest['day']}，活跃了 {round((busiest.get('active_seconds') or 0) / 3600, 1)} 小时"
            )
        if quietest.get("day"):
            parts.append(
                f"最闲的是 {quietest['day']}，只有 {round((quietest.get('active_seconds') or 0) / 3600, 1)} 小时"
            )
        return "；".join(parts) + "。" if parts else "还没有足够的数据来判断哪一天最忙。"

    if any(word in q for word in ("坚持", "连续", "记录", "打卡")):
        return (
            f"你目前连续记录了 {stats.get('streak_current', 0)} 天，"
            f"这段时间最长连续 {stats.get('streak_best', 0)} 天。记录本身就是一种在场。"
        )

    if any(word in q for word in ("建议", "怎么办", "改变", "调整")):
        suggestions = (stats.get("mood") or {}).get("avg")
        tip = "每天给自己留一段 25 分钟不被打扰的时间" if not (stats.get("focus") or {}).get("deep_count") else "把最清醒的时段留给最重要的事"
        night_tip = "，并把最晚熄灯时间提前 20 分钟" if night_days >= 5 else ""
        return f"可以从一件小事开始：{tip}{night_tip}。不用一次改变全部。"

    # 默认：总体回顾
    mood_avg = (stats.get("mood") or {}).get("avg")
    song_part = f"，战歌是《{top_song.get('song')}》" if top_song.get("song") else ""
    mood_part = f"，平均心情 {mood_avg}/5" if mood_avg else ""
    return (
        f"近 {days} 天你有 {days_active} 天在场，累计活跃 {active_hours} 小时，"
        f"最常出现的是「{top_app}」{song_part}{mood_part}。"
        f"最长专注 {stats.get('focus', {}).get('longest', {}).get('minutes', 0)} 分钟，"
        f"有 {night_days} 天熬夜。想知道更具体的，可以问我「我最专注的是哪天」。"
    )


def answer(ctx: AppContext, question: str, days: int = 30) -> dict:
    question = (question or "").strip()
    if not question:
        question = "最近过得怎么样？"
    days = max(7, min(365, int(days or 30)))
    end = today_str()
    start = add_days(end, -(days - 1))
    stats = period(ctx, start, end, "range", f"近 {days} 天")
    stats["display"] = f"近 {days} 天"

    focus_row = None
    try:
        focus_row = ctx.db.fetch_one(
            """
            SELECT day, app, SUM(seconds) AS seconds FROM window_sessions
            WHERE day BETWEEN ? AND ? AND category IN ('工作','学习') AND is_private=0
            GROUP BY day, app ORDER BY seconds DESC LIMIT 1
            """,
            (start, end),
        )
    except Exception:
        pass

    client = LLMClient(ctx.config)
    mode = "offline"
    text = ""
    if client.ready():
        try:
            context = json.dumps(compact_monthly(stats), ensure_ascii=False)
            prompt = (
                f"以下是用户近 {days} 天的生活数据摘要（JSON）：\n{context}\n\n"
                f"用户的问题：{question}\n"
                "请基于数据用中文回答，不超过 220 字，可以给一点温柔的建议。"
            )
            text = client.chat_text(
                ASK_SYSTEM, prompt, max_tokens=700, temperature=0.6
            ) or ""
            if text.strip():
                mode = "llm"
        except Exception as exc:
            logger.warning("问答 LLM 调用失败，回退本地规则: %s", exc)
    if not text.strip():
        text = _offline_answer(stats, question, focus_row, days)
        mode = "offline"
    return {
        "question": question,
        "answer": truncate(text.strip(), 600, "…"),
        "mode": mode,
        "days": days,
        "generated_ts": now_ts(),
    }
