"""离线叙事引擎：没有 API Key、断网或模型失败时，也能写出完整手账。"""
from __future__ import annotations

import random
from typing import Any

from ..utils import fmt_duration, pick, stable_seed

NIGHT_TITLES = [
    "夜色替你把一天收好",
    "当城市安静下来",
    "深夜的灯，替你守了一会儿",
    "在月亮升起之前",
    "把今天轻轻放进夜里",
]

RAIN_TITLES = [
    "雨声是今天的背景音",
    "窗外的雨，替时间打了拍子",
    "潮湿的一天，也有干燥的心事",
    "听雨的人，把日子过得很慢",
]

FOCUS_TITLES = [
    "把时间酿成了一件件小事",
    "在专注里，世界安静了一会儿",
    "今天也有好好生活",
    "认真过的一天会发光",
    "把注意力交给值得的事",
]

LEISURE_TITLES = [
    "允许自己慢一点的一天",
    "摸鱼也是生活的留白",
    "松弛不是浪费",
    "今天，风往舒服的方向吹",
]

DEFAULT_TITLES = [
    "普通的一天，也值得被记住",
    "日子没有声音，但留下了纹理",
    "一天就这样过去了",
    "把零散的今天收进一页纸里",
    "时间经过你，留下了一点光",
]

OPENINGS = [
    "今天你有 {active} 处在活跃状态，从 {first} 一直亮到 {last}。{weather}",
    "如果把今天摊开，大约是 {active} 的长度。{weather}",
    "今天的第一束注意力出现在 {first}，最后一次在 {last}。中间隔着 {active} 的认真与走神。",
    "这一天悄悄过去了：{active} 的活跃时间，{switches} 次应用切换。{weather}",
    "给今天量一把尺子，大约是 {active}。{weather}",
]

QUOTES = [
    "时间不是被用掉的，是被你认真看过的。",
    "生活不是待办清单，是一次次呼吸。",
    "把今天轻轻放下，明天再拾起来。",
    "你已经走得比想象中更远了。",
    "愿今晚的梦，比窗外的风更轻。",
    "注意力去哪里，生活就在哪里生长。",
    "慢一点，也是在往前走。",
    "所有认真度过的分钟，都会留下回声。",
    "允许自己有没做完的事。",
    "日常的褶皱里，藏着小小的光。",
    "今天没有白过，你只是没有记账。",
    "把屏幕关掉之后，世界还在。",
    "你不是效率的机器，你是生活本身。",
    "风会记得每一片叶子的方向。",
    "有些答案，要等睡眠来给。",
    "把心放回身体里，再开始明天。",
    "不被打断的时间，是给自己的礼物。",
    "生活不必时时高光，有时只需要在场。",
    "今天的你，已经足够完整。",
    "把喜欢的事，留给有余力的自己。",
    "世界很吵，但你可以有自己的节奏。",
    "偶尔走神，是大脑在开窗通风。",
]

LETTERS = [
    "明天也要记得吃饭、喝水、抬头看看窗外。",
    "明天给专注留一段不被打扰的时间。",
    "明天挑一件最小的事做完，就很好。",
    "明天，试着把最后一盏灯留早一点。",
    "明天把今天捡到的那句话，读给自己听。",
    "明天记得让手腕和眼睛都休息一会儿。",
    "明天不必更努力，只要更在场一点。",
    "明天如果累了，就把节奏调慢一格。",
]

MONTH_NAMES = [
    "一月",
    "二月",
    "三月",
    "四月",
    "五月",
    "六月",
    "七月",
    "八月",
    "九月",
    "十月",
    "十一月",
    "十二月",
]


def _minutes(seconds: Any) -> int:
    try:
        return max(0, round(int(seconds or 0) / 60))
    except Exception:
        return 0


def _hours(seconds: Any) -> str:
    return fmt_duration(seconds)


def _mood_label(score: Any) -> str:
    try:
        value = int(round(float(score)))
    except Exception:
        value = 3
    return {1: "低落", 2: "疲惫", 3: "平静", 4: "松弛", 5: "雀跃"}.get(value, "平静")


def _has_rain(stats: dict) -> bool:
    summary = stats.get("weather_summary") or ""
    return any(ch in summary for ch in "雨雪雾")


def _pick_title(stats: dict, rng: random.Random) -> str:
    if stats.get("night_owl"):
        pool = NIGHT_TITLES
    elif _has_rain(stats):
        pool = RAIN_TITLES
    elif int(stats.get("longest_focus_minutes") or 0) >= 25:
        pool = FOCUS_TITLES
    elif (stats.get("slacking_seconds") or 0) > (stats.get("active_seconds") or 0) * 0.45:
        pool = LEISURE_TITLES
    else:
        pool = DEFAULT_TITLES
    return rng.choice(pool)


def _opening(stats: dict, rng: random.Random) -> str:
    template = rng.choice(OPENINGS)
    weather = stats.get("weather_summary") or ""
    weather_clause = f"窗外是{weather}。" if weather else ""
    first = stats.get("first_hm") or "--:--"
    last = stats.get("last_hm") or "--:--"
    return template.format(
        active=_hours(stats.get("active_seconds")),
        first=first,
        last=last,
        switches=stats.get("context_switches", 0),
        weather=weather_clause,
    ).strip()


def _highlights(stats: dict) -> list[str]:
    focus = stats.get("focus_sessions") or []
    music = stats.get("music") or {}
    top_song = music.get("top_song") or {}
    quotes = (stats.get("quotes") or {}).get("items") or []
    shots = (stats.get("screenshots") or {}).get("count", 0)
    apps = stats.get("apps") or []
    candidates: list[str] = []

    if focus:
        first = focus[0]
        candidates.append(
            f"在「{first.get('app')}」里连续沉了 {first.get('minutes')} 分钟，"
            f"那是今天最安静的一段深潜。"
        )
    if top_song and top_song.get("song"):
        artist = top_song.get("artist") or ""
        artist_part = f"{artist} 的" if artist else ""
        candidates.append(
            f"{artist_part}《{top_song.get('song')}》被循环了 "
            f"{top_song.get('plays', 1)} 次，替今天铺了一层底色。"
        )
    if quotes:
        longest = max(quotes, key=lambda q: len(q.get("text") or ""))
        text = (longest.get("text") or "").replace("\n", " ")
        if len(text) > 60:
            text = text[:59] + "…"
        candidates.append(f"捡到一句喜欢的话：「{text}」，像是在给今天做注脚。")
    if shots:
        candidates.append(f"留下了 {shots} 张截图，像给今天夹了几枚书签。")
    if apps:
        top = apps[0]
        candidates.append(
            f"和「{top.get('app')}」一起待了 {_hours(top.get('seconds'))}，"
            f"它参与了今天的大部分。"
        )
    if not candidates:
        candidates.append("今天也如常发生了很多小事，只是它们没有留下声音。")
    return candidates[:3]


def _focus_note(stats: dict) -> str:
    longest = int(stats.get("longest_focus_minutes") or 0)
    focus = stats.get("focus_sessions") or []
    switches = int(stats.get("context_switches") or 0)
    if focus and longest >= 25:
        return (
            f"最长的一段专注发生在「{focus[0].get('app')}」，{longest} 分钟。"
            f"专注不是一直绷紧，而是愿意一次次回来。"
        )
    if switches >= 30:
        return (
            f"今天切换了 {switches} 次应用。注意力像风，来回吹也没关系，"
            f"重要的是你还在场。"
        )
    return "今天没有特别长的专注段。碎片也是生活的一种质地，不必为此抱歉。"


def _music_note(stats: dict) -> str:
    music = stats.get("music") or {}
    top = music.get("top_song") or {}
    count = int(music.get("count") or 0)
    if top and top.get("song"):
        artist = top.get("artist") or ""
        artist_part = f" · {artist}" if artist else ""
        return (
            f"循环最多的是《{top.get('song')}》{artist_part}，"
            f"累计 {_hours(top.get('seconds'))}。音乐把今天缝得更软了一点。"
        )
    if count:
        return f"今天听了 {count} 段音乐。旋律经过的时候，时间好像慢了一点。"
    return "今天没有开音乐。安静也有安静的密度。"


def compose_journal(
    stats: dict, nickname: str = "你", seed: int | None = None
) -> dict:
    seed = seed if seed is not None else stable_seed(stats.get("day"), "journal")
    rng = random.Random(seed)
    mood = stats.get("mood") or {"score": 3, "label": "平静", "color": "#87a58f"}
    title = _pick_title(stats, rng)
    opening = _opening(stats, rng)
    highlights = _highlights(stats)
    tags: list[str] = []
    categories = stats.get("categories") or []
    if categories:
        tags.append(categories[0].get("category") or "日常")
    if int(stats.get("longest_focus_minutes") or 0) >= 25:
        tags.append("专注")
    if stats.get("night_owl"):
        tags.append("夜猫子")
    if int((stats.get("music") or {}).get("count") or 0) >= 3:
        tags.append("音乐")
    if int((stats.get("screenshots") or {}).get("count") or 0) >= 3:
        tags.append("截图")
    if int((stats.get("quotes") or {}).get("count") or 0) >= 2:
        tags.append("好句")
    if int(stats.get("active_seconds") or 0) < 1800:
        tags.append("留白")
    if stats.get("early_bird"):
        tags.append("早起")
    tags = list(dict.fromkeys([t for t in tags if t]))[:5] or ["留白"]

    return {
        "mood_score": int(mood.get("score") or 3),
        "mood": mood.get("label") or "平静",
        "title": title,
        "opening": opening,
        "highlights": highlights,
        "focus_note": _focus_note(stats),
        "music_note": _music_note(stats),
        "quote": rng.choice(QUOTES),
        "letter": rng.choice(LETTERS),
        "tags": tags,
        # 由生成器结合当日心情/天气统一拼装完整提示词，避免重复前缀
        "image_prompt": "",
        "source": "offline",
    }


# ---------------------------------------------------------------------------
# 月报 / 周报 / 年报
# ---------------------------------------------------------------------------
def compose_monthly(
    stats: dict, nickname: str = "你", seed: int | None = None
) -> dict:
    period = stats.get("period") or ""
    month_name = ""
    try:
        month_name = MONTH_NAMES[int(period[5:7]) - 1]
    except Exception:
        month_name = "这个月"
    seed = seed if seed is not None else stable_seed(period, "monthly")
    rng = random.Random(seed)
    apps = stats.get("apps") or []
    music = stats.get("music") or {}
    top_song = music.get("top_song") or {}
    mood_avg = (stats.get("mood") or {}).get("avg")
    night_days = int(stats.get("night_owl_days") or 0)
    active_hours = round((stats.get("active_seconds") or 0) / 3600, 1)
    days_active = int(stats.get("days_active") or 0)

    top_app = apps[0].get("app") if apps else "屏幕"
    summary_parts = [
        f"{month_name}，你有 {days_active} 天出现在电脑前，活跃时间累计 {active_hours} 小时。",
    ]
    if apps:
        summary_parts.append(
            f"「{top_app}」是陪你最久的应用，占了 {_hours(apps[0].get('seconds'))}。"
        )
    if top_song and top_song.get("song"):
        artist = f" · {top_song.get('artist')}" if top_song.get("artist") else ""
        summary_parts.append(f"《{top_song.get('song')}》{artist} 是循环最多的歌。")
    if night_days:
        summary_parts.append(f"有 {night_days} 天，你在 23:30 之后还亮着屏。")
    summary_parts.append("日子不是被统计出来的，是被你一天天过出来的。")
    summary = "".join(summary_parts)

    highlights: list[str] = []
    busiest = stats.get("busiest_day") or {}
    if busiest.get("day"):
        highlights.append(
            f"最忙的一天是 {busiest['day']}，活跃了 {round(busiest.get('active_seconds', 0) / 3600, 1)} 小时。"
        )
    longest = (stats.get("focus") or {}).get("longest") or {}
    if longest.get("app"):
        highlights.append(
            f"最长的一段深潜发生在「{longest.get('app')}」，"
            f"{longest.get('minutes')} 分钟，从 {longest.get('start_hm')} 到 {longest.get('end_hm')}。"
        )
    if top_song and top_song.get("song"):
        highlights.append(
            f"战歌是《{top_song.get('song')}》，一共听了 {top_song.get('plays', 0)} 次。"
        )
    if (stats.get("screenshots") or {}).get("count"):
        highlights.append(f"相册里多了 {stats['screenshots']['count']} 张截图。")
    if (stats.get("quotes") or {}).get("count"):
        highlights.append(f"收集了 {stats['quotes']['count']} 句生活里捡到的话。")
    if not highlights:
        highlights.append("这个月安静得像一页留白，也是一种过法。")

    if mood_avg and mood_avg >= 4.2:
        mood_note = "这个月的情绪底色偏亮，松弛和雀跃的时候不少。请记住这些轻盈的感觉。"
    elif mood_avg and mood_avg >= 3.4:
        mood_note = "情绪大多停在平静一带。平静不是没有波澜，是你能接住波澜。"
    elif mood_avg:
        mood_note = "有些日子沉一点，手账把它们也收好了。低落不需要被立刻修好。"
    else:
        mood_note = "这个月的心情样本还不多。下一次记录，也是一种照顾自己的方式。"

    if top_song and top_song.get("song"):
        music_note = (
            f"《{top_song.get('song')}》陪了你 {_hours(top_song.get('seconds'))}。"
            f"有些歌不是为了听，是为了让房间不那么空。"
        )
    else:
        music_note = "这个月听歌不多。安静的房间，也装得下很多心事。"

    if night_days:
        night_note = (
            f"有 {night_days} 天的灯亮过了午夜。夜里的效率也许很高，"
            f"但睡眠是第二天的地基。"
        )
    else:
        night_note = "这个月你把夜晚还给了睡眠，做得很好。"

    suggestions: list[str] = []
    if night_days >= 5:
        suggestions.append("下个月试着把最晚熄灯时间提前 20 分钟，不用一步到位。")
    if stats.get("typing_minutes") and stats["typing_minutes"] > 3000:
        suggestions.append("给手腕留几次离开键盘的空白，每小时站起来一次。")
    if (stats.get("screenshots") or {}).get("count", 0) >= 20:
        suggestions.append("偶尔翻翻截图，它们比你记得更多。")
    if not (stats.get("focus") or {}).get("deep_count"):
        suggestions.append("每周挑两段 25 分钟，只做一件事，看看会发生什么。")
    suggestions = suggestions[:2] or [
        "继续保持记录，也允许自己偶尔缺席。",
        "下个月给自己安排一件与屏幕无关的小事。",
    ]

    keyword_items = [k.get("word") for k in (stats.get("keywords") or [])[:8] if k.get("word")]
    if not keyword_items:
        keyword_items = [top_app, month_name, "日常", "记录"]
    keywords = list(dict.fromkeys(keyword_items))[:8]

    return {
        "title": f"{month_name}，{rng.choice(['把日子过成了一条缓缓发光的河', '风把时间吹成了纹理', '生活有了具体的形状', '把零散的星光收进一页'])}",
        "summary": summary,
        "highlights": highlights[:4],
        "mood_note": mood_note,
        "music_note": music_note,
        "night_note": night_note,
        "suggestions": suggestions,
        "keywords": keywords,
        "quote": rng.choice(QUOTES),
        "source": "offline",
    }


def compose_weekly(
    stats: dict, nickname: str = "你", seed: int | None = None
) -> dict:
    seed = seed if seed is not None else stable_seed(stats.get("period"), "weekly")
    rng = random.Random(seed)
    apps = stats.get("apps") or []
    top_app = apps[0].get("app") if apps else "屏幕"
    active_hours = round((stats.get("active_seconds") or 0) / 3600, 1)
    days_active = int(stats.get("days_active") or 0)
    longest = (stats.get("focus") or {}).get("longest") or {}
    top_song = (stats.get("music") or {}).get("top_song") or {}
    summary = (
        f"这一周你有 {days_active} 天亮着屏，活跃了 {active_hours} 小时。"
        f"「{top_app}」陪你最久。"
    )
    if longest.get("app"):
        summary += f"最安静的一段专注，是在「{longest.get('app')}」里待了 {longest.get('minutes')} 分钟。"
    if top_song.get("song"):
        summary += f"耳边循环的是《{top_song.get('song')}》。"
    highlights = []
    if longest.get("app"):
        highlights.append(
            f"{longest.get('start_hm')} 到 {longest.get('end_hm')}，你在「{longest.get('app')}」里没有被打断。"
        )
    if top_song.get("song"):
        highlights.append(f"《{top_song.get('song')}》成了这一周的战歌。")
    if (stats.get("screenshots") or {}).get("count"):
        highlights.append(f"留下了 {stats['screenshots']['count']} 张截图。")
    if not highlights:
        highlights.append("这一周安静地过去了，没有大事，也是一种安稳。")
    night_days = int(stats.get("night_owl_days") or 0)
    suggestion = (
        "下周试着给睡眠留一点余地，夜晚不是无限续杯的。"
        if night_days >= 3
        else "下周给专注留两段不被打扰的 25 分钟。"
    )
    return {
        "title": rng.choice(["这一周，时间有了褶皱", "一周的光，落在小事上", "把这一周轻轻折好"]),
        "summary": summary,
        "highlights": highlights[:3],
        "suggestion": suggestion,
        "quote": rng.choice(QUOTES),
        "source": "offline",
    }


def compose_yearly(
    stats: dict, nickname: str = "你", seed: int | None = None
) -> dict:
    year = (stats.get("period") or "")[:4] or "这一年"
    seed = seed if seed is not None else stable_seed(stats.get("period"), "yearly")
    rng = random.Random(seed)
    apps = stats.get("apps") or []
    top_app = apps[0].get("app") if apps else "屏幕"
    active_hours = round((stats.get("active_seconds") or 0) / 3600, 1)
    days_active = int(stats.get("days_active") or 0)
    top_song = (stats.get("music") or {}).get("top_song") or {}
    screenshots = (stats.get("screenshots") or {}).get("count", 0)

    summary = (
        f"{year}，你有 {days_active} 天在屏幕前出现，活跃时间累计约 {active_hours} 小时。"
        f"「{top_app}」是这一年的老地方。"
    )
    if top_song.get("song"):
        summary += f"如果这一年有背景音乐，大概是《{top_song.get('song')}》。"
    summary += "时间没有消失，它只是换了一种方式留在你身上。"

    highlights: list[str] = []
    busiest = stats.get("busiest_day") or {}
    if busiest.get("day"):
        highlights.append(
            f"最忙的一天是 {busiest['day']}，活跃了 {round(busiest.get('active_seconds', 0) / 3600, 1)} 小时。"
        )
    longest = (stats.get("focus") or {}).get("longest") or {}
    if longest.get("app"):
        highlights.append(
            f"最长的一次专注在「{longest.get('app')}」，{longest.get('minutes')} 分钟。"
        )
    if screenshots:
        highlights.append(f"这一年，你留下了 {screenshots} 张截图。")
    if stats.get("night_owl_days"):
        highlights.append(f"有 {stats['night_owl_days']} 天，你把灯留到了深夜。")
    if not highlights:
        highlights.append("这一年安静地流过去了，像一条不声张的河。")

    keywords = [
        k.get("word") for k in (stats.get("keywords") or [])[:10] if k.get("word")
    ] or [top_app, year, "记录", "生活"]
    keywords = list(dict.fromkeys(keywords))[:10]

    letter = (
        f"一年后的你，读到这封信时，{year} 已经变成了旧照片。\n\n"
        f"这一年的你，在屏幕前亮了 {active_hours} 小时，"
        f"把很多注意力交给了「{top_app}」，也把一些夜晚交给了音乐和未完成的事。"
        f"如果那时的你过得顺利，请记得这一年的耐心；"
        f"如果那时的你有些疲惫，也没关系，你已经在很多个普通的日子里撑过来了。\n\n"
        f"希望你还保留着一点好奇心，还会为一首歌停下来，"
        f"还会抬头看看窗外。慢一点也没关系，生活不会因为你走得慢就消失。"
    )
    return {
        "title": rng.choice(["这一年，时间在你身上留下纹理", "把一年写成一张薄薄的纸", "日子辽阔，你也在其中"]),
        "summary": summary,
        "highlights": highlights[:4],
        "keywords": keywords,
        "letter_to_future": letter,
        "quote": rng.choice(QUOTES),
        "source": "offline",
    }
