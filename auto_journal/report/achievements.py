"""成就系统：基于累计数据的 17 枚徽章与进度。"""
from __future__ import annotations

from ..context import AppContext
from ..utils import get_logger, today_str
from .stats import streak_days

logger = get_logger("achievements")

BADGES: list[dict] = [
    {
        "code": "first_journal",
        "name": "第一页",
        "desc": "生成第一篇手账",
        "icon": "📖",
        "group": "里程碑",
        "metric": "total_journals",
        "target": 1,
        "unit": "篇",
        "divisor": 1,
    },
    {
        "code": "streak_7",
        "name": "七日之约",
        "desc": "连续记录 7 天",
        "icon": "🌱",
        "group": "连续性",
        "metric": "streak",
        "target": 7,
        "unit": "天",
        "divisor": 1,
    },
    {
        "code": "streak_30",
        "name": "月度在场",
        "desc": "连续记录 30 天",
        "icon": "🌙",
        "group": "连续性",
        "metric": "streak",
        "target": 30,
        "unit": "天",
        "divisor": 1,
    },
    {
        "code": "streak_100",
        "name": "百日成书",
        "desc": "连续记录 100 天",
        "icon": "📚",
        "group": "连续性",
        "metric": "streak",
        "target": 100,
        "unit": "天",
        "divisor": 1,
    },
    {
        "code": "early_bird",
        "name": "早鸟",
        "desc": "5 天在早上 7 点前开始活动",
        "icon": "🐦",
        "group": "作息",
        "metric": "early_days",
        "target": 5,
        "unit": "天",
        "divisor": 1,
    },
    {
        "code": "night_owl",
        "name": "夜猫子",
        "desc": "5 天在 23:30 后仍然活跃",
        "icon": "🦉",
        "group": "作息",
        "metric": "night_days",
        "target": 5,
        "unit": "天",
        "divisor": 1,
    },
    {
        "code": "focus_master",
        "name": "深潜者",
        "desc": "单日同一工作应用累计超过 2 小时",
        "icon": "🌊",
        "group": "专注",
        "metric": "focus_master",
        "target": 1,
        "unit": "次",
        "divisor": 1,
    },
    {
        "code": "deep_diver",
        "name": "一万小时之前",
        "desc": "累计工作学习 100 小时",
        "icon": "🧭",
        "group": "专注",
        "metric": "productive_seconds",
        "target": 100 * 3600,
        "unit": "小时",
        "divisor": 3600,
    },
    {
        "code": "music_lover",
        "name": "耳机常客",
        "desc": "累计播放 100 段音乐",
        "icon": "🎧",
        "group": "生活",
        "metric": "music_plays",
        "target": 100,
        "unit": "段",
        "divisor": 1,
    },
    {
        "code": "screenshot_collector",
        "name": "截图收藏家",
        "desc": "累计发现 100 张截图",
        "icon": "🖼️",
        "group": "生活",
        "metric": "screenshots",
        "target": 100,
        "unit": "张",
        "divisor": 1,
    },
    {
        "code": "quote_hunter",
        "name": "金句猎人",
        "desc": "累计收集 50 条好句",
        "icon": "✒️",
        "group": "生活",
        "metric": "quotes",
        "target": 50,
        "unit": "条",
        "divisor": 1,
    },
    {
        "code": "full_month",
        "name": "全勤月",
        "desc": "某个自然月活跃 28 天以上",
        "icon": "🗓️",
        "group": "里程碑",
        "metric": "full_month",
        "target": 1,
        "unit": "月",
        "divisor": 1,
    },
    {
        "code": "thousand_keys",
        "name": "指尖风暴",
        "desc": "单日按键 5000 次以上",
        "icon": "⌨️",
        "group": "专注",
        "metric": "max_keys_day",
        "target": 5000,
        "unit": "次",
        "divisor": 1,
    },
    {
        "code": "rain_walker",
        "name": "雨中散步",
        "desc": "5 个雨雪天仍在认真使用电脑",
        "icon": "🌧️",
        "group": "生活",
        "metric": "rain_days",
        "target": 5,
        "unit": "天",
        "divisor": 1,
    },
    {
        "code": "slacker",
        "name": "松弛冠军",
        "desc": "单日娱乐社交超过 2 小时",
        "icon": "🛋️",
        "group": "生活",
        "metric": "max_slack_day",
        "target": 2 * 3600,
        "unit": "小时",
        "divisor": 3600,
    },
    {
        "code": "poet",
        "name": "诗人",
        "desc": "写下 10 篇手账",
        "icon": "🪶",
        "group": "里程碑",
        "metric": "total_journals",
        "target": 10,
        "unit": "篇",
        "divisor": 1,
    },
    {
        "code": "capsule_keeper",
        "name": "时间旅人",
        "desc": "开启一枚时间胶囊",
        "icon": "🕰️",
        "group": "里程碑",
        "metric": "capsule_opened",
        "target": 1,
        "unit": "枚",
        "divisor": 1,
    },
]

RAIN_CODES = (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 71, 73, 75, 77, 80, 81, 82, 85, 86, 95, 96, 99)


def _safe_value(db, sql: str, params=(), default=0):
    try:
        value = db.fetch_value(sql, params, default)
        return value if value is not None else default
    except Exception:
        return default


def _metrics(ctx: AppContext, day: str) -> dict:
    db = ctx.db
    streak = streak_days(ctx, day)
    total_journals = int(_safe_value(db, "SELECT COUNT(*) FROM journals WHERE status='ok'", default=0) or 0)
    early_days = int(
        _safe_value(
            db,
            """
            SELECT COUNT(*) FROM (
                SELECT day, MIN(CASE WHEN active_seconds>0 THEN minute END) AS m
                FROM activity_minutes
                GROUP BY day HAVING SUM(active_seconds)>=60
            )
            WHERE CAST(strftime('%H', m, 'unixepoch','localtime') AS INTEGER) < 7
            """,
            default=0,
        )
        or 0
    )
    night_days = int(
        _safe_value(
            db,
            """
            SELECT COUNT(*) FROM (
                SELECT day, MAX(CASE WHEN active_seconds>0 THEN minute END) AS lm,
                       SUM(CASE WHEN CAST(strftime('%H', minute, 'unixepoch','localtime') AS INTEGER) < 5
                                THEN active_seconds ELSE 0 END) AS late
                FROM activity_minutes
                GROUP BY day HAVING SUM(active_seconds)>=60
            )
            WHERE late>=1800
               OR strftime('%H:%M', lm, 'unixepoch','localtime') >= '23:30'
               OR CAST(strftime('%H', lm, 'unixepoch','localtime') AS INTEGER) < 5
            """,
            default=0,
        )
        or 0
    )
    focus_master = int(
        _safe_value(
            db,
            """
            SELECT COUNT(*) FROM (
                SELECT day, app, SUM(seconds) AS s FROM window_sessions
                WHERE category IN ('工作','学习') AND is_private=0
                GROUP BY day, app HAVING s>=7200
            )
            """,
            default=0,
        )
        or 0
    )
    productive_seconds = int(
        _safe_value(
            db,
            """
            SELECT COALESCE(SUM(seconds),0) FROM window_sessions
            WHERE category IN ('工作','学习') AND is_private=0
            """,
            default=0,
        )
        or 0
    )
    music_plays = int(
        _safe_value(db, "SELECT COUNT(*) FROM music_plays", default=0) or 0
    )
    screenshots = int(
        _safe_value(db, "SELECT COUNT(*) FROM screenshots", default=0) or 0
    )
    quotes = int(
        _safe_value(db, "SELECT COUNT(*) FROM clipboard_items", default=0) or 0
    )
    full_month = int(
        _safe_value(
            db,
            """
            SELECT COUNT(*) FROM (
                SELECT substr(day,1,7) AS m, COUNT(*) AS d FROM (
                    SELECT day FROM activity_minutes
                    GROUP BY day HAVING SUM(active_seconds)>=60
                ) GROUP BY m HAVING d>=28
            )
            """,
            default=0,
        )
        or 0
    )
    max_keys_day = int(
        _safe_value(
            db,
            """
            SELECT COALESCE(MAX(total),0) FROM (
                SELECT day, SUM(keystrokes) AS total FROM activity_minutes GROUP BY day
            )
            """,
            default=0,
        )
        or 0
    )
    placeholders = ",".join("?" * len(RAIN_CODES))
    rain_days = int(
        _safe_value(
            db,
            f"""
            SELECT COUNT(*) FROM (
                SELECT day FROM activity_minutes
                GROUP BY day HAVING SUM(active_seconds)>=60
            ) a JOIN weather w ON a.day=w.day
            WHERE w.code IN ({placeholders})
            """,
            RAIN_CODES,
            default=0,
        )
        or 0
    )
    max_slack_day = int(
        _safe_value(
            db,
            """
            SELECT COALESCE(MAX(total),0) FROM (
                SELECT day, SUM(seconds) AS total FROM window_sessions
                WHERE category IN ('娱乐','摸鱼','社交') AND is_private=0
                GROUP BY day
            )
            """,
            default=0,
        )
        or 0
    )
    capsule_opened = int(
        _safe_value(db, "SELECT COUNT(*) FROM capsules WHERE opened=1", default=0) or 0
    )
    return {
        "streak": streak,
        "total_journals": total_journals,
        "early_days": early_days,
        "night_days": night_days,
        "focus_master": focus_master,
        "productive_seconds": productive_seconds,
        "music_plays": music_plays,
        "screenshots": screenshots,
        "quotes": quotes,
        "full_month": full_month,
        "max_keys_day": max_keys_day,
        "rain_days": rain_days,
        "max_slack_day": max_slack_day,
        "capsule_opened": capsule_opened,
    }


def list_badges(ctx: AppContext, day: str | None = None) -> list[dict]:
    day = day or today_str()
    earned = ctx.db.get_achievements()
    metrics = _metrics(ctx, day)
    result = []
    for badge in BADGES:
        metric_value = int(metrics.get(badge["metric"], 0) or 0)
        target = int(badge["target"])
        record = earned.get(badge["code"])
        current = min(metric_value, target) if target > 0 else metric_value
        percent = min(100, round(current / target * 100)) if target > 0 else 0
        result.append(
            {
                **badge,
                "earned": record is not None,
                "earned_ts": record.get("earned_ts") if record else None,
                "current": metric_value,
                "progress": percent,
                "current_display": round(metric_value / badge["divisor"], 1)
                if badge["divisor"] != 1
                else metric_value,
                "target_display": round(target / badge["divisor"], 1)
                if badge["divisor"] != 1
                else target,
            }
        )
    return result


def evaluate(ctx: AppContext, day: str | None = None) -> list[dict]:
    """结算新徽章，返回本次新获得的徽章。"""
    day = day or today_str()
    earned = ctx.db.get_achievements()
    metrics = _metrics(ctx, day)
    new_badges: list[dict] = []
    for badge in BADGES:
        if badge["code"] in earned:
            continue
        value = int(metrics.get(badge["metric"], 0) or 0)
        if value >= int(badge["target"]):
            if ctx.db.earn_achievement(
                badge["code"], {"value": value, "day": day}
            ):
                new_badges.append(
                    {
                        "code": badge["code"],
                        "name": badge["name"],
                        "icon": badge["icon"],
                        "desc": badge["desc"],
                    }
                )
    if new_badges:
        logger.info("解锁新徽章：%s", "、".join(b["name"] for b in new_badges))
    return new_badges
