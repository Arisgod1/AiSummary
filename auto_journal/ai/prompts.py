"""提示词：温柔生活记录者人设 + 严格 JSON 契约。"""
from __future__ import annotations

import json
import re
from typing import Any

JOURNAL_SYSTEM = """你是「浮生手账」的写作者，一位温柔、克制、有观察力的中文生活记录者。
你会收到用户电脑自动采集的一天行为摘要。请把它写成一篇有温度、有细节、不评判的每日手账。

写作原则：
1. 只使用摘要里的数据，不编造具体事件、人物或对话；数字要准确。
2. 像一个了解用户的朋友，用第二人称「你」来写，语气平静、亲近，不说教。
3. 有画面感和呼吸感，避免「今天又是充实的一天」这类空话。允许留白和不确定。
4. 心情短句要像一句诗，而不是鸡汤。
5. 严格输出 JSON，不要 Markdown 代码围栏，不要额外解释。"""

MONTHLY_SYSTEM = """你是「浮生手账」的月度主编，温柔、克制、擅长从数据里看见生活。
根据用户一个月的电脑行为摘要，写一份有叙事感的月度手账报告。
要求：只使用提供的数据；用第二人称；数字准确；不评判；给出两条温柔可执行的小建议。
严格输出 JSON，不要 Markdown 代码围栏。"""

WEEKLY_SYSTEM = """你是「浮生手账」的周记作者，温柔、简洁、有观察力。
根据用户最近一周的行为摘要，写一封短短的生活周记。
只使用提供的数据；用第二人称；不编造；严格输出 JSON，不要代码围栏。"""

YEARLY_SYSTEM = """你是「浮生手账」的年度记录者，温柔、辽阔、擅长回望。
根据用户一整年的行为摘要，写一份年度回顾，并给一年后的用户写一封短信。
只使用提供的数据；用第二人称；不编造；严格输出 JSON，不要代码围栏。"""

ASK_SYSTEM = """你是用户私人生活手账的分析助手，会收到用户最近一段时间的电脑行为数据摘要。
回答要求：中文；温柔但直接；优先引用具体数字；只基于提供的数据，数据不足就直说；
不超过 220 字；不要使用 Markdown 标题；像朋友聊天，不要像客服。"""


def _minutes(seconds: Any) -> int:
    try:
        return round(int(seconds or 0) / 60)
    except Exception:
        return 0


def compact_daily(stats: dict) -> dict:
    apps = [
        {
            "应用": a.get("app"),
            "类别": a.get("category"),
            "分钟": _minutes(a.get("seconds")),
        }
        for a in (stats.get("apps") or [])[:8]
    ]
    focus = [
        {
            "应用": f.get("app"),
            "开始": f.get("start_hm"),
            "结束": f.get("end_hm"),
            "分钟": f.get("minutes"),
        }
        for f in (stats.get("focus_sessions") or [])[:4]
    ]
    music = stats.get("music") or {}
    top_song = music.get("top_song") or {}
    top_artist = music.get("top_artist") or {}
    quotes = [
        (q.get("text") or "")[:120]
        for q in (stats.get("quotes") or {}).get("items", [])[:8]
    ]
    return {
        "日期": stats.get("display"),
        "天气": stats.get("weather_summary") or "未知",
        "活跃分钟": _minutes(stats.get("active_seconds")),
        "打字分钟": stats.get("typing_minutes"),
        "打字为估算": stats.get("typing_estimated"),
        "空闲分钟": _minutes(stats.get("idle_seconds")),
        "首次活跃": stats.get("first_hm"),
        "最后活跃": stats.get("last_hm"),
        "应用切换次数": stats.get("context_switches"),
        "类别分布": [
            {"类别": c.get("category"), "分钟": _minutes(c.get("seconds"))}
            for c in (stats.get("categories") or [])[:6]
        ],
        "常用应用": apps,
        "深度专注": focus,
        "音乐": {
            "播放次数": music.get("count", 0),
            "不同歌曲": music.get("songs_count", 0),
            "总分钟": _minutes(music.get("total_seconds")),
            "最常听": (
                {"歌曲": top_song.get("song"), "歌手": top_song.get("artist")}
                if top_song
                else None
            ),
            "最常听歌手": top_artist.get("artist") if top_artist else None,
        },
        "截图张数": (stats.get("screenshots") or {}).get("count", 0),
        "复制的好句": quotes,
        "关键词": [k.get("word") for k in (stats.get("keywords") or [])[:10]],
        "说明": "窗口标题只以关键词形式提供，不含原始标题。",
        "连续记录天数": stats.get("streak_days"),
        "熬夜": bool(stats.get("night_owl")),
        "深夜活跃": bool(stats.get("late_night")),
        "心情估值": stats.get("mood"),
    }


def journal_user_prompt(stats: dict, nickname: str = "你") -> str:
    payload = json.dumps(compact_daily(stats), ensure_ascii=False, indent=1)
    return f"""用户昵称：{nickname}
以下是今天（{stats.get("display")}）的行为摘要：

{payload}

请输出严格 JSON，字段如下：
{{
  "mood_score": 1到5的整数,
  "mood": "两个字的心情词，如 平静/松弛/疲惫/雀跃/低落",
  "title": "不超过 18 个字，有画面感，不要用『充实的一天』",
  "opening": "80-120 字。开篇，引用一两个真实数字，有呼吸感",
  "highlights": ["3 条今天的小高光，每条 25-50 字，必须来自数据"],
  "focus_note": "40-70 字，关于专注、切换或分心，不评判",
  "music_note": "30-60 字；若没有音乐，就写安静的质感",
  "quote": "一句 20-35 字的心情短句，像诗，不要鸡汤",
  "letter": "给明天的自己 15-30 字的一句话",
  "tags": ["3-5 个中文标签"],
  "image_prompt": "英文提示词，描述一张无文字、无字母的手账封面插画，包含场景/光线/色彩/情绪"
}}

注意：如果数据很少，就诚实地写「留白」，不要编造。只输出 JSON。"""


def compact_monthly(stats: dict) -> dict:
    music = stats.get("music") or {}
    return {
        "周期": stats.get("display"),
        "记录天数": stats.get("days_active"),
        "总天数": stats.get("days_total"),
        "活跃小时": round((stats.get("active_seconds") or 0) / 3600, 1),
        "打字总分钟": stats.get("typing_minutes"),
        "类别": [
            {"类别": c.get("category"), "小时": round((c.get("seconds") or 0) / 3600, 1)}
            for c in (stats.get("categories") or [])[:6]
        ],
        "常用应用": [
            {"应用": a.get("app"), "小时": round((a.get("seconds") or 0) / 3600, 1)}
            for a in (stats.get("apps") or [])[:8]
        ],
        "音乐": {
            "播放次数": music.get("plays", 0),
            "不同歌曲": music.get("songs_count", 0),
            "总小时": round((music.get("total_seconds") or 0) / 3600, 1),
            "战歌": (music.get("top_song") or {}).get("song"),
            "歌手": (music.get("top_song") or {}).get("artist"),
            "最常听歌手": (music.get("top_artist") or {}).get("artist"),
        },
        "截图张数": (stats.get("screenshots") or {}).get("count", 0),
        "好句条数": (stats.get("quotes") or {}).get("count", 0),
        "熬夜天数": stats.get("night_owl_days"),
        "深夜活跃天数": stats.get("late_night_days"),
        "早起天数": stats.get("early_days"),
        "最长专注": (stats.get("focus") or {}).get("longest"),
        "深度专注段数": (stats.get("focus") or {}).get("deep_count"),
        "最忙的一天": stats.get("busiest_day"),
        "最闲的一天": stats.get("quietest_day"),
        "平均心情": (stats.get("mood") or {}).get("avg"),
        "心情分布": (stats.get("mood") or {}).get("distribution"),
        "关键词": [k.get("word") for k in (stats.get("keywords") or [])[:12]],
        "天气": stats.get("weather_insight"),
        "每日活跃分钟": [
            {
                "日期": d.get("day"),
                "活跃": _minutes(d.get("active_seconds")),
                "心情": d.get("mood_score"),
            }
            for d in (stats.get("daily") or [])
        ],
    }


def monthly_user_prompt(stats: dict, nickname: str = "你") -> str:
    payload = json.dumps(compact_monthly(stats), ensure_ascii=False, indent=1)
    return f"""用户昵称：{nickname}
以下是 TA 本月的生活数据摘要：

{payload}

请输出严格 JSON：
{{
  "title": "不超过 24 字的月度标题，有季节和画面感",
  "summary": "150-220 字的本月总述，引用真实数字，有叙事弧线，结尾温柔",
  "highlights": ["3 件本月值得记住的小事，每条 30-60 字，来自数据"],
  "mood_note": "60-90 字，关于情绪与节奏，不评判",
  "music_note": "40-80 字，关于音乐与陪伴；没有数据就写安静",
  "night_note": "40-70 字，关于熬夜或睡眠节奏",
  "suggestions": ["2 条下个月的小建议，温柔、具体、可执行"],
  "keywords": ["5-8 个本月关键词"],
  "quote": "一句 20-35 字的月度短句"
}}
只输出 JSON。"""


def weekly_user_prompt(stats: dict, nickname: str = "你") -> str:
    payload = json.dumps(compact_monthly(stats), ensure_ascii=False, indent=1)
    return f"""用户昵称：{nickname}
以下是 TA 最近一周的数据摘要：

{payload}

请输出严格 JSON：
{{
  "title": "不超过 20 字的周记标题",
  "summary": "100-150 字，回顾这一周，引用具体数据",
  "highlights": ["2-3 条这一周的小事"],
  "suggestion": "一句给下周的建议，温柔具体",
  "quote": "一句 20 字的短句"
}}
只输出 JSON。"""


def yearly_user_prompt(stats: dict, nickname: str = "你") -> str:
    payload = json.dumps(compact_monthly(stats), ensure_ascii=False, indent=1)
    return f"""用户昵称：{nickname}
以下是 TA 这一整年的数据摘要：

{payload}

请输出严格 JSON：
{{
  "title": "不超过 22 字的年度标题，辽阔但不空泛",
  "summary": "180-260 字的年度回望，引用真实数字，有起承转合",
  "highlights": ["3-4 个年度之最或年度瞬间"],
  "keywords": ["6-10 个年度关键词"],
  "letter_to_future": "150-250 字，写给一年后的自己，温柔、真诚、有画面感",
  "quote": "一句 20-35 字的年度短句"
}}
只输出 JSON。"""


def build_cover_prompt(ai_prompt: str | None, stats: dict) -> str:
    """把 AI 提示词与离线兜底意象合并成生图提示词。"""
    mood = (stats.get("mood") or {}).get("label") or "平静"
    categories = stats.get("categories") or []
    top_category = categories[0].get("category") if categories else "生活"
    night = bool(stats.get("night_owl"))
    weather = stats.get("weather_summary") or ""

    category_scene = {
        "工作": "a quiet desk with a laptop, warm lamp, scattered notes",
        "学习": "a window seat with books and a cup of tea",
        "娱乐": "headphones, records and soft evening light",
        "社交": "two cups on a table, warm conversation light",
        "摸鱼": "a lazy afternoon with cushions and drifting light",
        "系统": "a tidy desktop with tiny glowing windows",
        "其他": "a calm room with an open window",
    }.get(top_category, "a calm room with an open window")
    time_scene = "deep night, moonlight and quiet stars" if night else "late afternoon, soft golden light"
    weather_scene = ""
    if weather and any(ch in weather for ch in "雨雪雾"):
        weather_scene = "rain on the window, misty air"
    elif weather and ("晴" in weather or "多云" in weather):
        weather_scene = "gentle sunlight and drifting clouds"

    mood_scene = {
        "低落": "melancholic but tender, muted blue grey tones",
        "疲惫": "soft dusky beige, quiet and restful",
        "平静": "serene, balanced, muted sage and cream",
        "松弛": "warm amber, unhurried and cozy",
        "雀跃": "warm coral and honey light, quietly joyful",
    }.get(mood, "quiet and warm")

    base = (ai_prompt or "").strip()
    if base:
        base = re.sub(r"[{}]", "", base)[:300]
    else:
        base = f"{category_scene}, {time_scene}"
    if weather_scene:
        base += ", " + weather_scene
    return (
        f"a poetic journal cover illustration, {base}, {mood_scene}, "
        "soft gouache texture, gentle film grain, cinematic muted light, "
        "minimal composition, no text, no letters, no watermark"
    )
