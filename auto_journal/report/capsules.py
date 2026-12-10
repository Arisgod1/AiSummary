"""时间胶囊：年报写信，一年后开启。"""
from __future__ import annotations

from ..context import AppContext
from ..utils import add_days, get_logger, today_str

logger = get_logger("capsules")


def create(ctx: AppContext, content: str, open_day: str | None = None) -> int:
    if not (content or "").strip():
        return 0
    open_day = open_day or add_days(today_str(), 365)
    capsule_id = ctx.db.add_capsule(open_day, content.strip())
    logger.info("埋下一枚时间胶囊 #%s，将于 %s 开启", capsule_id, open_day)
    return capsule_id


def due(ctx: AppContext, day: str | None = None) -> list[dict]:
    return ctx.db.due_capsules(day or today_str())


def open_capsule(ctx: AppContext, capsule_id: int) -> bool:
    return ctx.db.open_capsule(int(capsule_id))


def list_all(ctx: AppContext) -> list[dict]:
    rows = ctx.db.list_capsules(include_opened=True)
    today = today_str()
    for row in rows:
        open_day = str(row.get("open_day") or "9999-12-31")
        row["is_due"] = bool(not row.get("opened") and open_day <= today)
        row["is_future"] = bool(not row.get("opened") and open_day > today)
    return rows
