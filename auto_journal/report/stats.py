"""统计引擎：日、周、月、年聚合，心情估值，连续记录。"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from ..categories import CATEGORY_COLORS
from ..context import AppContext
from ..extras.keywords import extract_keywords
from ..utils import (
    add_days,
    clamp,
    date_range,
    day_display,
    fmt_hm,
    month_bounds,
    month_display,
    safe_int,
    ts_to_day,
    weekday_cn,
    year_bounds,
)

WORK_CATEGORIES = {"工作", "学习"}
LEISURE_CATEGORIES = {"娱乐", "摸鱼", "社交"}

MOOD_SCALE = {
    1: ("低落", "#7d8a93"),
    2: ("疲惫", "#9a8f7a"),
    3: ("平静", "#87a58f"),
    4: ("松弛", "#d6a15f"),
    5: ("雀跃", "#e07a5f"),
}

RAIN_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}
SNOW_CODES = {71, 73, 75, 77, 85, 86}


def mood_from_score(score: float | int | None) -> dict:
    try:
        value = int(round(float(score)))
    except Exception:
        value = 3
    value = int(clamp(value, 1, 5))
    label, color = MOOD_SCALE[value]
    return {"score": value, "label": label, "color": color}


def estimate_mood(
    *,
    active_seconds: int,
    typing_minutes: int,
    longest_focus_minutes: int,
    slacking_seconds: int,
    session_seconds: int,
    music_count: int,
    screenshots: int,
    night_owl: bool,
    late_night: bool,
) -> dict:
    if active_seconds < 600:
        return mood_from_score(3)
    score = 3.0
    if active_seconds >= 2 * 3600:
        score += 0.2
    if active_seconds >= 4 * 3600:
        score += 0.5
    if active_seconds >= 7 * 3600:
        score += 0.3
    if longest_focus_minutes >= 25:
        score += 0.3
    if longest_focus_minutes >= 60:
        score += 0.35
    if music_count >= 5:
        score += 0.3
    if screenshots >= 5:
        score += 0.1
    if typing_minutes > 240:
        score -= 0.2
    if session_seconds > 0 and slacking_seconds / session_seconds > 0.55:
        score += 0.1  # 松弛不是坏事
    if night_owl:
        score -= 0.55
    if late_night:
        score -= 0.3
    return mood_from_score(score)


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _category_list(totals: dict[str, int]) -> list[dict]:
    total = sum(totals.values())
    result = []
    for category, seconds in sorted(totals.items(), key=lambda kv: -kv[1]):
        if seconds <= 0:
            continue
        result.append(
            {
                "category": category,
                "seconds": int(seconds),
                "share": round(seconds / total, 4) if total else 0,
                "color": CATEGORY_COLORS.get(category, "#9a958c"),
            }
        )
    return result


def _focus_runs(sessions: list[dict], min_seconds: int = 600) -> list[dict]:
    runs: list[dict] = []
    current: dict | None = None
    for s in sessions:
        category = s.get("category") or ""
        if category not in WORK_CATEGORIES:
            if current:
                runs.append(current)
                current = None
            continue
        if (
            current
            and s.get("app") == current["app"]
            and int(s.get("start_ts", 0)) - current["end_ts"] <= 300
        ):
            current["end_ts"] = max(current["end_ts"], int(s.get("end_ts", 0)))
            current["seconds"] += int(s.get("seconds", 0))
            current["sessions"] += 1
        else:
            if current:
                runs.append(current)
            current = {
                "app": s.get("app") or "未知应用",
                "category": category,
                "start_ts": int(s.get("start_ts", 0)),
                "end_ts": int(s.get("end_ts", 0)),
                "seconds": int(s.get("seconds", 0)),
                "sessions": 1,
                "title": s.get("title") or "",
            }
    if current:
        runs.append(current)

    result = []
    for run in runs:
        if run["seconds"] < min_seconds:
            continue
        result.append(
            {
                "app": run["app"],
                "category": run["category"],
                "start_ts": run["start_ts"],
                "end_ts": run["end_ts"],
                "start_hm": fmt_hm(run["start_ts"]),
                "end_hm": fmt_hm(run["end_ts"]),
                "minutes": round(run["seconds"] / 60),
                "title": (run["title"] or "")[:120],
                "color": CATEGORY_COLORS.get(run["category"], "#9a958c"),
            }
        )
    result.sort(key=lambda r: -r["minutes"])
    return result


def _recorded_days(db, end_day: str, lookback: int = 400) -> set[str]:
    rows = db.fetch_all(
        """
        SELECT day FROM activity_minutes
        WHERE day<=?
        GROUP BY day HAVING SUM(active_seconds)>=60
        ORDER BY day DESC LIMIT ?
        """,
        (end_day, lookback),
    )
    return {r["day"] for r in rows}


def streak_days(ctx: AppContext, day: str) -> int:
    days = _recorded_days(ctx.db, day)
    start = day if day in days else add_days(day, -1)
    if start not in days:
        return 0
    count = 0
    cursor = start
    while cursor in days:
        count += 1
        cursor = add_days(cursor, -1)
    return count


def _keyboard_available(ctx: AppContext, keys: int) -> bool:
    if keys > 0:
        return True
    heartbeat = ctx.db.heartbeats().get("activity", {})
    return bool(heartbeat.get("keyboard", False))


# ---------------------------------------------------------------------------
# 日统计
# ---------------------------------------------------------------------------
def daily(ctx: AppContext, day: str) -> dict:
    db = ctx.db
    rows = db.activity_for_day(day)
    active = sum(int(r.get("active_seconds") or 0) for r in rows)
    idle = sum(int(r.get("idle_seconds") or 0) for r in rows)
    keys = sum(int(r.get("keystrokes") or 0) for r in rows)
    typing_minutes = sum(1 for r in rows if int(r.get("keystrokes") or 0) > 0)
    keyboard_ok = _keyboard_available(ctx, keys)
    typing_estimated = False
    if not keyboard_ok and active > 0:
        typing_minutes = active // 60
        typing_estimated = True

    hourly = [0] * 48
    late_night_seconds = 0
    active_rows = [r for r in rows if int(r.get("active_seconds") or 0) > 0]
    first_minute = None
    last_minute = None
    for r in rows:
        minute = int(r["minute"])
        dt = datetime.fromtimestamp(minute)
        slot = dt.hour * 2 + (1 if dt.minute >= 30 else 0)
        value = int(r.get("active_seconds") or 0)
        hourly[slot] += value
        if value > 0:
            first_minute = minute if first_minute is None else min(first_minute, minute)
            last_minute = minute if last_minute is None else max(last_minute, minute)
        if dt.hour < 5:
            late_night_seconds += value

    sessions = db.sessions_for_day(day)
    app_map: dict[str, dict] = {}
    cat_totals: defaultdict[str, int] = defaultdict(int)
    session_seconds = 0
    for s in sessions:
        seconds = int(s.get("seconds") or 0)
        if seconds <= 0:
            continue
        session_seconds += seconds
        category = s.get("category") or "其他"
        cat_totals[category] += seconds
        app_name = s.get("app") or "未知应用"
        item = app_map.setdefault(
            app_name,
            {
                "app": app_name,
                "exe": s.get("exe") or "",
                "category": category,
                "seconds": 0,
                "sessions": 0,
                "title": "",
                "category_seconds": defaultdict(int),
            },
        )
        item["seconds"] += seconds
        item["sessions"] += 1
        item["category_seconds"][category] += seconds
        if s.get("title"):
            item["title"] = s["title"]

    apps = []
    for item in app_map.values():
        item["category"] = max(item.pop("category_seconds").items(), key=lambda kv: kv[1])[0]
        item["share"] = round(item["seconds"] / session_seconds, 4) if session_seconds else 0
        apps.append(item)
    apps.sort(key=lambda x: -x["seconds"])

    switches = 0
    previous_app = None
    for s in sessions:
        app_name = s.get("app") or ""
        if previous_app is not None and app_name != previous_app:
            switches += 1
        previous_app = app_name

    focus_all = _focus_runs(sessions)
    focus_top = focus_all[:6]
    longest_focus = max((f["minutes"] for f in focus_all), default=0)

    plays_raw = db.music_for_day(day)
    music_groups: dict[tuple[str, str], dict] = {}
    music_total = 0
    for p in plays_raw:
        seconds = int(p.get("seconds") or 0)
        music_total += seconds
        song = p.get("song") or ""
        artist = p.get("artist") or ""
        if not song:
            continue
        item = music_groups.setdefault(
            (song, artist), {"song": song, "artist": artist, "seconds": 0, "plays": 0}
        )
        item["seconds"] += seconds
        item["plays"] += 1
    top_song = max(music_groups.values(), key=lambda x: x["seconds"], default=None)
    artist_seconds: defaultdict[str, int] = defaultdict(int)
    for p in plays_raw:
        if p.get("artist"):
            artist_seconds[p["artist"]] += int(p.get("seconds") or 0)
    top_artist = None
    if artist_seconds:
        name = max(artist_seconds.items(), key=lambda kv: kv[1])[0]
        top_artist = {"artist": name, "seconds": artist_seconds[name]}

    shots = db.screenshots_for_day(day)
    quotes = db.clipboard_for_day(day)
    private_seconds = int(
        db.fetch_value(
            "SELECT COALESCE(SUM(seconds),0) FROM window_sessions WHERE day=? AND is_private=1",
            (day,),
            0,
        )
        or 0
    )
    weather = db.get_weather(day)
    weather_summary = (weather or {}).get("summary", "") if weather else ""

    title_texts = [
        s.get("title", "")
        for s in sorted(sessions, key=lambda x: -int(x.get("seconds") or 0))[:400]
        if s.get("title")
    ]
    keywords = extract_keywords(title_texts, top=12)

    first_ts = first_minute
    last_ts = (last_minute + 60) if last_minute is not None else None
    if first_ts is None and sessions:
        first_ts = min(int(s["start_ts"]) for s in sessions)
        last_ts = max(int(s["end_ts"]) for s in sessions)

    night_owl = False
    late_night = False
    early_bird = False
    if last_ts:
        last_dt = datetime.fromtimestamp(last_ts)
        night_owl = (last_dt.hour == 23 and last_dt.minute >= 30) or last_dt.hour < 5
        late_night = late_night_seconds >= 1800 or last_dt.hour < 5
    if first_ts:
        early_bird = datetime.fromtimestamp(first_ts).hour < 7

    work_seconds = sum(cat_totals.get(c, 0) for c in WORK_CATEGORIES)
    slacking_seconds = sum(cat_totals.get(c, 0) for c in LEISURE_CATEGORIES)
    study_seconds = cat_totals.get("学习", 0)
    mood = estimate_mood(
        active_seconds=active,
        typing_minutes=typing_minutes,
        longest_focus_minutes=longest_focus,
        slacking_seconds=slacking_seconds,
        session_seconds=session_seconds,
        music_count=len(plays_raw),
        screenshots=len(shots),
        night_owl=night_owl,
        late_night=late_night,
    )

    recorded_30 = len(db.active_days_between(add_days(day, -29), day))
    return {
        "day": day,
        "display": day_display(day),
        "weekday": weekday_cn(day),
        "weather": weather,
        "weather_summary": weather_summary,
        "active_seconds": active,
        "idle_seconds": idle,
        "typing_minutes": typing_minutes,
        "typing_estimated": typing_estimated,
        "keystrokes": keys,
        "private_seconds": private_seconds,
        "session_seconds": session_seconds,
        "first_ts": first_ts,
        "last_ts": last_ts,
        "first_hm": fmt_hm(first_ts),
        "last_hm": fmt_hm(last_ts),
        "night_owl": night_owl,
        "late_night": late_night,
        "late_night_seconds": late_night_seconds,
        "early_bird": early_bird,
        "hourly": hourly,
        "apps": apps[:12],
        "categories": _category_list(dict(cat_totals)),
        "work_seconds": work_seconds,
        "study_seconds": study_seconds,
        "slacking_seconds": slacking_seconds,
        "productive_seconds": work_seconds + study_seconds,
        "focus_sessions": focus_top,
        "longest_focus_minutes": longest_focus,
        "context_switches": switches,
        "sessions_count": len(sessions),
        "music": {
            "count": len(plays_raw),
            "songs_count": len(music_groups),
            "total_seconds": music_total,
            "top_song": top_song,
            "top_artist": top_artist,
            "plays": [
                {
                    "song": p.get("song", ""),
                    "artist": p.get("artist", ""),
                    "app": p.get("app", ""),
                    "seconds": int(p.get("seconds") or 0),
                    "start_hm": fmt_hm(p.get("start_ts")),
                }
                for p in plays_raw[-30:]
            ],
        },
        "screenshots": {
            "count": len(shots),
            "items": [
                {
                    "id": s["id"],
                    "path": s["path"],
                    "ts": s["ts"],
                    "hm": fmt_hm(s["ts"]),
                }
                for s in shots[:24]
            ],
        },
        "quotes": {
            "count": len(quotes),
            "items": [
                {
                    "id": q["id"],
                    "text": q["text"],
                    "ts": q["ts"],
                    "hm": fmt_hm(q["ts"]),
                    "app": q.get("app", ""),
                    "title": q.get("title", ""),
                }
                for q in quotes[:50]
            ],
        },
        "keywords": keywords,
        "streak_days": streak_days(ctx, day),
        "recorded_days_30": recorded_30,
        "mood": mood,
    }


# ---------------------------------------------------------------------------
# 区间统计
# ---------------------------------------------------------------------------
def _daily_activity_map(ctx: AppContext, start_day: str, end_day: str) -> dict[str, dict]:
    rows = ctx.db.fetch_all(
        """
        SELECT day,
               SUM(active_seconds) AS active_seconds,
               SUM(idle_seconds) AS idle_seconds,
               SUM(keystrokes) AS keystrokes,
               SUM(CASE WHEN keystrokes>0 THEN 1 ELSE 0 END) AS typing_minutes
        FROM activity_minutes
        WHERE day BETWEEN ? AND ?
        GROUP BY day ORDER BY day
        """,
        (start_day, end_day),
    )
    return {r["day"]: r for r in rows}


def daily_series(ctx: AppContext, start_day: str, end_day: str) -> list[dict]:
    """轻量逐日序列，用于趋势图。"""
    db = ctx.db
    activity = _daily_activity_map(ctx, start_day, end_day)
    cat_rows = db.fetch_all(
        """
        SELECT day, category, SUM(seconds) AS seconds
        FROM window_sessions WHERE day BETWEEN ? AND ? AND is_private=0
        GROUP BY day, category
        """,
        (start_day, end_day),
    )
    cat_by_day: defaultdict[str, dict] = defaultdict(lambda: defaultdict(int))
    for r in cat_rows:
        cat_by_day[r["day"]][r["category"]] += int(r["seconds"] or 0)
    shots = db.screenshots_by_day_between(start_day, end_day)
    quotes = db.clipboard_by_day_between(start_day, end_day)
    music_rows = db.fetch_all(
        """
        SELECT day, SUM(seconds) AS seconds FROM music_plays
        WHERE day BETWEEN ? AND ? GROUP BY day
        """,
        (start_day, end_day),
    )
    music_by_day = {r["day"]: int(r["seconds"] or 0) for r in music_rows}
    journals = {j["day"]: j for j in db.journals_between(start_day, end_day)}

    series = []
    for day in date_range(start_day, end_day):
        a = activity.get(day, {})
        leisure = sum(
            cat_by_day[day].get(c, 0) for c in LEISURE_CATEGORIES
        ) if day in cat_by_day else 0
        journal = journals.get(day)
        series.append(
            {
                "day": day,
                "active_seconds": int(a.get("active_seconds") or 0),
                "idle_seconds": int(a.get("idle_seconds") or 0),
                "typing_minutes": int(a.get("typing_minutes") or 0),
                "keystrokes": int(a.get("keystrokes") or 0),
                "slacking_seconds": int(leisure),
                "screenshots": int(shots.get(day, 0)),
                "quotes": int(quotes.get(day, 0)),
                "music_seconds": int(music_by_day.get(day, 0)),
                "mood_score": journal.get("mood_score") if journal else None,
                "mood": journal.get("mood") if journal else "",
                "has_journal": bool(journal),
            }
        )
    return series


def period(
    ctx: AppContext,
    start_day: str,
    end_day: str,
    kind: str = "monthly",
    period_key: str = "",
) -> dict:
    db = ctx.db
    days = date_range(start_day, end_day)
    activity = _daily_activity_map(ctx, start_day, end_day)
    active_days = {d for d, r in activity.items() if int(r.get("active_seconds") or 0) >= 60}
    active_seconds = sum(int(r.get("active_seconds") or 0) for r in activity.values())
    idle_seconds = sum(int(r.get("idle_seconds") or 0) for r in activity.values())
    keys = sum(int(r.get("keystrokes") or 0) for r in activity.values())
    typing_minutes = sum(int(r.get("typing_minutes") or 0) for r in activity.values())
    keyboard_ok = _keyboard_available(ctx, keys)
    typing_estimated = False
    if not keyboard_ok and active_seconds > 0:
        typing_minutes = active_seconds // 60
        typing_estimated = True

    cat_rows = db.fetch_all(
        """
        SELECT category, SUM(seconds) AS seconds, COUNT(*) AS sessions
        FROM window_sessions WHERE day BETWEEN ? AND ? AND is_private=0
        GROUP BY category ORDER BY seconds DESC
        """,
        (start_day, end_day),
    )
    cat_totals = {r["category"] or "其他": int(r["seconds"] or 0) for r in cat_rows}
    categories = _category_list(cat_totals)
    work_seconds = sum(cat_totals.get(c, 0) for c in WORK_CATEGORIES)
    slacking_seconds = sum(cat_totals.get(c, 0) for c in LEISURE_CATEGORIES)
    study_seconds = cat_totals.get("学习", 0)
    session_seconds = sum(cat_totals.values())

    app_rows = db.app_totals_between(start_day, end_day, limit=18)
    apps = []
    for r in app_rows:
        seconds = int(r.get("seconds") or 0)
        apps.append(
            {
                "app": r.get("app") or "未知应用",
                "exe": r.get("exe") or "",
                "category": r.get("category") or "其他",
                "seconds": seconds,
                "sessions": int(r.get("sessions") or 0),
                "share": round(seconds / session_seconds, 4) if session_seconds else 0,
                "color": CATEGORY_COLORS.get(r.get("category") or "", "#9a958c"),
            }
        )

    music_total = int(
        db.fetch_value(
            "SELECT COALESCE(SUM(seconds),0) FROM music_plays WHERE day BETWEEN ? AND ?",
            (start_day, end_day),
            0,
        )
        or 0
    )
    music_plays = int(
        db.fetch_value(
            "SELECT COUNT(*) FROM music_plays WHERE day BETWEEN ? AND ?",
            (start_day, end_day),
            0,
        )
        or 0
    )
    music_songs = int(
        db.fetch_value(
            "SELECT COUNT(DISTINCT song) FROM music_plays WHERE day BETWEEN ? AND ?",
            (start_day, end_day),
            0,
        )
        or 0
    )
    music_top = db.music_top_between(start_day, end_day, limit=10)
    top_artist_row = db.fetch_one(
        """
        SELECT artist, SUM(seconds) AS seconds FROM music_plays
        WHERE day BETWEEN ? AND ? AND artist!=''
        GROUP BY artist ORDER BY seconds DESC LIMIT 1
        """,
        (start_day, end_day),
    )
    music_totals_for_song = [
        {
            "song": r.get("song") or "",
            "artist": r.get("artist") or "",
            "app": r.get("app") or "",
            "seconds": int(r.get("seconds") or 0),
            "plays": int(r.get("plays") or 0),
        }
        for r in music_top
    ]
    top_song = music_totals_for_song[0] if music_totals_for_song else None

    shots_by_day = db.screenshots_by_day_between(start_day, end_day)
    quotes_by_day = db.clipboard_by_day_between(start_day, end_day)
    screenshot_count = sum(shots_by_day.values())
    quote_count = sum(quotes_by_day.values())

    journals = db.journals_between(start_day, end_day)
    journal_by_day = {j["day"]: j for j in journals}
    mood_scores = [int(j.get("mood_score") or 0) for j in journals if j.get("mood_score")]
    mood_avg = round(sum(mood_scores) / len(mood_scores), 2) if mood_scores else None
    mood_distribution: Counter[int] = Counter(mood_scores)
    tags_counter: Counter[str] = Counter()
    for j in journals:
        for tag in j.get("tags") or []:
            tags_counter[str(tag)] += 1

    night_rows = db.fetch_all(
        """
        SELECT day,
               MIN(CASE WHEN active_seconds>0 THEN minute END) AS first_minute,
               MAX(CASE WHEN active_seconds>0 THEN minute END) AS last_minute,
               SUM(CASE WHEN CAST(strftime('%H', minute, 'unixepoch','localtime') AS INTEGER) < 5
                        THEN active_seconds ELSE 0 END) AS late_seconds
        FROM activity_minutes WHERE day BETWEEN ? AND ? GROUP BY day
        """,
        (start_day, end_day),
    )
    night_owl_days = 0
    late_night_days = 0
    early_days = 0
    for r in night_rows:
        if not r.get("last_minute"):
            continue
        last_dt = datetime.fromtimestamp(int(r["last_minute"]))
        late_seconds = int(r.get("late_seconds") or 0)
        if (
            (last_dt.hour == 23 and last_dt.minute >= 30)
            or last_dt.hour < 5
            or late_seconds >= 1800
        ):
            night_owl_days += 1
        if late_seconds >= 1800 or last_dt.hour < 5:
            late_night_days += 1
        first_dt = datetime.fromtimestamp(int(r["first_minute"]))
        if first_dt.hour < 7:
            early_days += 1

    focus_rows = db.fetch_all(
        """
        SELECT * FROM window_sessions
        WHERE day BETWEEN ? AND ? AND is_private=0 AND category IN ('工作','学习')
        ORDER BY start_ts
        """,
        (start_day, end_day),
    )
    focus_runs = _focus_runs(focus_rows)
    longest_focus = focus_runs[0] if focus_runs else None
    deep_count = len([f for f in focus_runs if f["minutes"] >= 25])

    busiest = max(
        (
            {"day": d, "active_seconds": int(r.get("active_seconds") or 0)}
            for d, r in activity.items()
            if int(r.get("active_seconds") or 0) > 0
        ),
        key=lambda x: x["active_seconds"],
        default=None,
    )
    quietest = min(
        (
            {"day": d, "active_seconds": int(r.get("active_seconds") or 0)}
            for d, r in activity.items()
            if int(r.get("active_seconds") or 0) >= 60
        ),
        key=lambda x: x["active_seconds"],
        default=None,
    )

    cat_day_rows = db.fetch_all(
        """
        SELECT day, category, SUM(seconds) AS seconds FROM window_sessions
        WHERE day BETWEEN ? AND ? AND is_private=0 GROUP BY day, category
        """,
        (start_day, end_day),
    )
    cat_by_day: defaultdict[str, dict] = defaultdict(lambda: defaultdict(int))
    for r in cat_day_rows:
        cat_by_day[r["day"]][r["category"]] += int(r["seconds"] or 0)
    music_day_rows = db.fetch_all(
        "SELECT day, SUM(seconds) AS seconds FROM music_plays WHERE day BETWEEN ? AND ? GROUP BY day",
        (start_day, end_day),
    )
    music_by_day = {r["day"]: int(r["seconds"] or 0) for r in music_day_rows}

    daily = []
    for d in days:
        a = activity.get(d, {})
        leisure = sum(cat_by_day[d].get(c, 0) for c in LEISURE_CATEGORIES) if d in cat_by_day else 0
        j = journal_by_day.get(d)
        daily.append(
            {
                "day": d,
                "active_seconds": int(a.get("active_seconds") or 0),
                "typing_minutes": int(a.get("typing_minutes") or 0),
                "slacking_seconds": int(leisure),
                "screenshots": int(shots_by_day.get(d, 0)),
                "quotes": int(quotes_by_day.get(d, 0)),
                "music_seconds": int(music_by_day.get(d, 0)),
                "mood_score": (j.get("mood_score") if j else None),
                "mood": (j.get("mood") if j else ""),
                "has_journal": bool(j),
            }
        )

    # 关键词：标题 + 好句
    title_rows = db.fetch_all(
        """
        SELECT title FROM window_sessions
        WHERE day BETWEEN ? AND ? AND is_private=0 AND title!=''
        ORDER BY seconds DESC LIMIT 4000
        """,
        (start_day, end_day),
    )
    quote_rows = db.clipboard_between(start_day, end_day, limit=300)
    texts = [r["title"] for r in title_rows if r.get("title")]
    texts += [(r.get("text") or "")[:60] for r in quote_rows if r.get("text")]
    keywords = extract_keywords(texts, top=18)

    weather_rows = db.fetch_all(
        "SELECT day, code, summary FROM weather WHERE day BETWEEN ? AND ?",
        (start_day, end_day),
    )
    weather_by_day = {r["day"]: r for r in weather_rows}
    rain_days = [
        d for d, w in weather_by_day.items() if int(w.get("code") or 0) in RAIN_CODES | SNOW_CODES
    ]
    clear_days = [
        d for d, w in weather_by_day.items() if int(w.get("code") or 0) in {0, 1, 2}
    ]

    def _avg(values: list[int]) -> int | None:
        return round(sum(values) / len(values)) if values else None

    rain_active = _avg(
        [int(activity[d].get("active_seconds") or 0) for d in rain_days if d in active_days]
    )
    clear_active = _avg(
        [int(activity[d].get("active_seconds") or 0) for d in clear_days if d in active_days]
    )
    rain_moods = [
        int(journal_by_day[d].get("mood_score") or 0)
        for d in rain_days
        if d in journal_by_day and journal_by_day[d].get("mood_score")
    ]
    clear_moods = [
        int(journal_by_day[d].get("mood_score") or 0)
        for d in clear_days
        if d in journal_by_day and journal_by_day[d].get("mood_score")
    ]
    weather_insight = {
        "rainy_days": len(rain_days),
        "clear_days": len(clear_days),
        "rain_active_avg": rain_active,
        "clear_active_avg": clear_active,
        "rain_mood_avg": round(sum(rain_moods) / len(rain_moods), 2) if rain_moods else None,
        "clear_mood_avg": round(sum(clear_moods) / len(clear_moods), 2) if clear_moods else None,
    }

    private_seconds = int(
        db.fetch_value(
            "SELECT COALESCE(SUM(seconds),0) FROM window_sessions WHERE day BETWEEN ? AND ? AND is_private=1",
            (start_day, end_day),
            0,
        )
        or 0
    )

    # 连续记录
    best_streak = 0
    current = 0
    for d in days:
        if d in active_days:
            current += 1
            best_streak = max(best_streak, current)
        else:
            current = 0

    display = period_key
    if kind == "monthly":
        display = month_display(period_key or start_day[:7])
    elif kind == "yearly":
        display = f"{period_key or start_day[:4]} 年"
    elif kind == "weekly":
        display = f"第 {period_key.split('-W')[-1].lstrip('0') if '-W' in period_key else ''} 周"

    return {
        "kind": kind,
        "period": period_key,
        "start_day": start_day,
        "end_day": end_day,
        "display": display,
        "days_total": len(days),
        "days_active": len(active_days),
        "active_seconds": active_seconds,
        "idle_seconds": idle_seconds,
        "typing_minutes": typing_minutes,
        "typing_estimated": typing_estimated,
        "keystrokes": keys,
        "private_seconds": private_seconds,
        "session_seconds": session_seconds,
        "categories": categories,
        "work_seconds": work_seconds,
        "study_seconds": study_seconds,
        "slacking_seconds": slacking_seconds,
        "productive_seconds": work_seconds + study_seconds,
        "apps": apps,
        "music": {
            "total_seconds": music_total,
            "plays": music_plays,
            "songs_count": music_songs,
            "top": music_totals_for_song,
            "top_song": top_song,
            "top_artist": (
                {"artist": top_artist_row["artist"], "seconds": int(top_artist_row["seconds"] or 0)}
                if top_artist_row
                else None
            ),
        },
        "screenshots": {"count": screenshot_count, "by_day": shots_by_day},
        "quotes": {"count": quote_count, "by_day": quotes_by_day},
        "night_owl_days": night_owl_days,
        "late_night_days": late_night_days,
        "early_days": early_days,
        "focus": {
            "longest": longest_focus,
            "deep_count": deep_count,
            "top": focus_runs[:6],
        },
        "busiest_day": busiest,
        "quietest_day": quietest,
        "mood": {
            "avg": mood_avg,
            "count": len(mood_scores),
            "distribution": {str(k): v for k, v in sorted(mood_distribution.items())},
            "series": [
                {
                    "day": j["day"],
                    "score": j.get("mood_score"),
                    "mood": j.get("mood"),
                }
                for j in journals
            ],
        },
        "daily": daily,
        "keywords": keywords,
        "tags": [{"tag": k, "count": v} for k, v in tags_counter.most_common(12)],
        "weather_insight": weather_insight,
        "streak_best": best_streak,
        "streak_current": streak_days(ctx, end_day),
        "session_count": sum(int(r.get("sessions") or 0) for r in cat_rows),
    }


# ---------------------------------------------------------------------------
# 年热力图
# ---------------------------------------------------------------------------
def heatmap(ctx: AppContext, year: int) -> dict:
    start, end = year_bounds(year)
    activity = _daily_activity_map(ctx, start, end)
    journals = {j["day"]: j for j in ctx.db.journals_between(start, end)}
    days = {}
    for day in date_range(start, end):
        a = activity.get(day, {})
        j = journals.get(day)
        days[day] = {
            "active_seconds": int(a.get("active_seconds") or 0),
            "typing_minutes": int(a.get("typing_minutes") or 0),
            "mood_score": j.get("mood_score") if j else None,
            "mood": j.get("mood") if j else "",
            "has_journal": bool(j),
        }
    return {"year": year, "days": days}
