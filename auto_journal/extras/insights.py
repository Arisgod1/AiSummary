"""数据洞察：星期规律、天气相关性、个人纪录、关键词云。"""
from __future__ import annotations

import datetime
from collections import defaultdict

from ..context import AppContext
from ..report.stats import period
from ..utils import (
    add_days,
    day_to_date,
    fmt_duration,
    get_logger,
    today_str,
)

logger = get_logger("insights")

WEEKDAY_LABELS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _best_streak(db, start_day: str = "", end_day: str = "") -> tuple[int, str]:
    try:
        rows = db.fetch_all(
            """
            SELECT day FROM activity_minutes
            WHERE day BETWEEN ? AND ?
            GROUP BY day HAVING SUM(active_seconds)>=60
            ORDER BY day
            """,
            (start_day, end_day),
        )
        days = [r["day"] for r in rows if r.get("day")]
        best, best_end, current, prev = 0, "", 0, None
        for day in days:
            d = day_to_date(day)
            if prev is not None and (d - prev).days == 1:
                current += 1
            else:
                current = 1
            if current > best:
                best, best_end = current, day
            prev = d
        return best, best_end
    except Exception:
        return 0, ""


def build(ctx: AppContext, days: int = 30) -> dict:
    days = max(7, min(365, int(days or 30)))
    end = today_str()
    start = add_days(end, -(days - 1))
    stats = period(ctx, start, end, "range", f"近 {days} 天")
    daily = stats.get("daily") or []

    weekday_buckets: dict[int, dict] = {
        i: {"active": 0, "slacking": 0, "mood": [], "count": 0}
        for i in range(7)
    }
    for item in daily:
        try:
            index = day_to_date(item["day"]).weekday()
        except Exception:
            continue
        bucket = weekday_buckets[index]
        bucket["count"] += 1
        bucket["active"] += int(item.get("active_seconds") or 0)
        bucket["slacking"] += int(item.get("slacking_seconds") or 0)
        if item.get("mood_score"):
            bucket["mood"].append(int(item["mood_score"]))
    weekday = []
    for index in range(7):
        bucket = weekday_buckets[index]
        count = max(1, bucket["count"])
        weekday.append(
            {
                "label": WEEKDAY_LABELS[index],
                "active_minutes": round(bucket["active"] / count / 60),
                "slacking_minutes": round(bucket["slacking"] / count / 60),
                "mood": round(sum(bucket["mood"]) / len(bucket["mood"]), 2)
                if bucket["mood"]
                else None,
                "days": bucket["count"],
            }
        )

    music = stats.get("music") or {}
    categories = stats.get("categories") or []
    dominant = categories[0] if categories else None
    avg_active = (
        round((stats.get("active_seconds") or 0) / max(1, stats.get("days_active") or 1) / 60)
    )

    records: list[dict] = []
    db = ctx.db
    try:
        row = db.fetch_one(
            """
            SELECT day, SUM(active_seconds) AS seconds FROM activity_minutes
            WHERE day BETWEEN ? AND ?
            GROUP BY day ORDER BY seconds DESC LIMIT 1
            """,
            (start, end),
        )
        if row:
            records.append(
                {
                    "icon": "🔥",
                    "label": "最忙的一天",
                    "value": row["day"],
                    "detail": f"活跃 {round((row['seconds'] or 0) / 3600, 1)} 小时",
                }
            )
    except Exception:
        pass
    try:
        row = db.fetch_one(
            """
            SELECT day, app, SUM(seconds) AS seconds FROM window_sessions
            WHERE category IN ('工作','学习') AND is_private=0 AND day BETWEEN ? AND ?
            GROUP BY day, app ORDER BY seconds DESC LIMIT 1
            """,
            (start, end),
        )
        if row:
            records.append(
                {
                    "icon": "🌊",
                    "label": "最长单应用专注",
                    "value": row["app"] or "—",
                    "detail": f"{row['day']} · {round((row['seconds'] or 0) / 3600, 1)} 小时",
                }
            )
    except Exception:
        pass
    try:
        row = db.fetch_one(
            """
            SELECT day, COUNT(*) AS n FROM screenshots
            WHERE day BETWEEN ? AND ?
            GROUP BY day ORDER BY n DESC LIMIT 1
            """,
            (start, end),
        )
        if row:
            records.append(
                {
                    "icon": "🖼️",
                    "label": "截图最多的一天",
                    "value": row["day"],
                    "detail": f"{row['n']} 张",
                }
            )
    except Exception:
        pass
    try:
        row = db.fetch_one(
            """
            SELECT day, SUM(seconds) AS seconds FROM music_plays
            WHERE day BETWEEN ? AND ?
            GROUP BY day ORDER BY seconds DESC LIMIT 1
            """,
            (start, end),
        )
        if row:
            records.append(
                {
                    "icon": "🎧",
                    "label": "音乐最多的一天",
                    "value": row["day"],
                    "detail": fmt_duration(row["seconds"] or 0),
                }
            )
    except Exception:
        pass
    try:
        row = db.fetch_one(
            """
            SELECT day, MAX(minute) AS minute FROM activity_minutes
            WHERE active_seconds>0 AND day BETWEEN ? AND ?
            GROUP BY day ORDER BY minute DESC LIMIT 1
            """,
            (start, end),
        )
        if row:
            hm = datetime.datetime.fromtimestamp(int(row["minute"])).strftime("%H:%M")
            records.append(
                {
                    "icon": "🦉",
                    "label": "最晚收工",
                    "value": row["day"],
                    "detail": f"最后一次活跃 {hm}",
                }
            )
    except Exception:
        pass
    try:
        best_streak, best_end = _best_streak(db, start, end)
        if best_streak:
            records.append(
                {
                    "icon": "🌱",
                    "label": "最长连续记录",
                    "value": f"{best_streak} 天",
                    "detail": f"截至 {best_end}" if best_end else "",
                }
            )
    except Exception:
        pass

    # 关键词：统计词 + AI 标签
    keyword_counts: defaultdict[str, int] = defaultdict(int)
    for item in stats.get("keywords") or []:
        keyword_counts[item.get("word", "")] += int(item.get("count") or 1)
    for item in stats.get("tags") or []:
        keyword_counts[item.get("tag", "")] += int(item.get("count") or 1) * 2
    keyword_counts.pop("", None)
    keywords = [
        {"word": word, "count": count}
        for word, count in sorted(keyword_counts.items(), key=lambda kv: -kv[1])[:24]
    ]

    return {
        "range": {"start": start, "end": end, "days": days},
        "summary": {
            "active_hours": round((stats.get("active_seconds") or 0) / 3600, 1),
            "avg_active_minutes": avg_active,
            "days_active": stats.get("days_active"),
            "days_total": stats.get("days_total"),
            "typing_minutes": stats.get("typing_minutes"),
            "slacking_hours": round((stats.get("slacking_seconds") or 0) / 3600, 1),
            "night_owl_days": stats.get("night_owl_days"),
            "mood_avg": (stats.get("mood") or {}).get("avg"),
            "dominant_category": dominant.get("category") if dominant else None,
            "streak_current": stats.get("streak_current"),
            "streak_best": stats.get("streak_best"),
            "music_plays": music.get("plays", 0),
            "screenshots": (stats.get("screenshots") or {}).get("count", 0),
            "quotes": (stats.get("quotes") or {}).get("count", 0),
        },
        "weekday": weekday,
        "trend": [
            {
                "day": item.get("day"),
                "active_minutes": round(int(item.get("active_seconds") or 0) / 60),
                "slacking_minutes": round(int(item.get("slacking_seconds") or 0) / 60),
                "mood_score": item.get("mood_score"),
                "music_minutes": round(int(item.get("music_seconds") or 0) / 60),
            }
            for item in daily
        ],
        "categories": categories,
        "weather": stats.get("weather_insight") or {},
        "records": records,
        "keywords": keywords,
        "music": {
            "top": music.get("top") or [],
            "top_artist": music.get("top_artist"),
            "total_seconds": music.get("total_seconds", 0),
            "songs_count": music.get("songs_count", 0),
        },
        "mood_series": (stats.get("mood") or {}).get("series") or [],
    }
