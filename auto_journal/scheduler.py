"""调度器：每日手账、天气、月报、周报、年报、提醒与维护。"""
from __future__ import annotations

import datetime
import shutil
import threading
import time
from pathlib import Path
from typing import Callable

from . import winsys
from .collectors.weather import WeatherService
from .context import AppContext
from .report import journal as journal_report
from .report import monthly as monthly_report
from .report import weekly as weekly_report
from .report import yearly as yearly_report
from .utils import (
    add_days,
    get_logger,
    iso_week_label,
    now_ts,
    parse_hhmm,
    shift_month,
    today_str,
)

logger = get_logger("scheduler")


class Scheduler(threading.Thread):
    def __init__(self, ctx: AppContext):
        super().__init__(name="scheduler", daemon=True)
        self.ctx = ctx
        self._stop = threading.Event()
        self._last_actions: list[str] = []
        self._last_heartbeat = 0.0
        self._last_sit = time.time()
        self._attempts: dict[str, float] = {}
        self._caught_up = False

    # ------------------------------------------------------------------
    def stop(self) -> None:
        self._stop.set()
        try:
            self.ctx.db.heartbeat("scheduler", {"state": "stopped"})
        except Exception:
            pass

    def _note(self, text: str) -> None:
        stamp = datetime.datetime.now().strftime("%H:%M")
        self._last_actions.append(f"{stamp} {text}")
        self._last_actions = self._last_actions[-12:]
        logger.info(text)

    # ------------------------------------------------------------------
    def run(self) -> None:
        self.ctx.db.heartbeat("scheduler", {"state": "running"})
        logger.info("调度器启动")
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as exc:
                logger.warning("调度器 tick 异常: %s", exc)
            if time.monotonic() - self._last_heartbeat >= 60:
                self._last_heartbeat = time.monotonic()
                try:
                    self.ctx.db.heartbeat(
                        "scheduler",
                        {
                            "state": "running",
                            "last_actions": self._last_actions[-5:],
                        },
                    )
                except Exception:
                    pass
            self._stop.wait(20)
        logger.info("调度器停止")

    # ------------------------------------------------------------------
    def tick(self) -> None:
        now = datetime.datetime.now()
        day = now.strftime("%Y-%m-%d")
        # 启动早于每日生成时间时，也等到当天 22:00 后再补写，而不是直接放弃
        if not self._caught_up and self._reached(
            str(self.ctx.config.get("schedule.daily_time", "22:00"))
        ):
            self._caught_up = True
            self._catch_up(now, day)
        self._weather(now, day)
        self._daily_journal(now, day)
        self._monthly(now, day)
        self._weekly(now, day)
        self._yearly(now, day)
        self._night_reminder(now, day)
        self._sit_reminder(now)
        self._prune(now, day)

    # ------------------------------------------------------------------
    def _reached(self, hm: str) -> bool:
        now = datetime.datetime.now()
        hh, mm = parse_hhmm(hm, (22, 0))
        target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        return now >= target

    def _throttled(self, key: str, minutes: float = 10) -> bool:
        last = self._attempts.get(key, 0)
        if time.monotonic() - last < minutes * 60:
            return True
        self._attempts[key] = time.monotonic()
        return False

    def _has_activity(self, start_day: str, end_day: str) -> bool:
        try:
            value = self.ctx.db.fetch_value(
                """
                SELECT 1 FROM (
                    SELECT day FROM activity_minutes
                    WHERE day BETWEEN ? AND ?
                    GROUP BY day HAVING SUM(active_seconds)>=60
                    UNION
                    SELECT day FROM window_sessions
                    WHERE day BETWEEN ? AND ? AND seconds>=60
                    UNION
                    SELECT day FROM music_plays
                    WHERE day BETWEEN ? AND ? AND seconds>=60
                    UNION
                    SELECT day FROM screenshots WHERE day BETWEEN ? AND ?
                    UNION
                    SELECT day FROM clipboard_items WHERE day BETWEEN ? AND ?
                ) LIMIT 1
                """,
                (start_day, end_day) * 5,
                0,
            )
            return int(value or 0) > 0
        except Exception:
            return False

    def _catch_up(self, now: datetime.datetime, day: str) -> None:
        """启动时补齐最近三天缺失的手账（仅在当天生成时间之后）。"""
        try:
            if not self._reached(str(self.ctx.config.get("schedule.daily_time", "22:00"))):
                return
            for offset in range(1, 4):
                past_day = add_days(day, -offset)
                existing = self.ctx.db.get_journal(past_day)
                if existing and existing.get("status") == "ok":
                    raw_path = str(existing.get("path") or "")
                    if raw_path and Path(raw_path).is_file():
                        continue
                if not self._has_activity(past_day, past_day):
                    continue
                if self._throttled(f"catchup_{past_day}", 60):
                    continue
                self._note(f"补写 {past_day} 的手账")
                with self.ctx.runtime.journal_lock:
                    result = journal_report.generate(
                        self.ctx, past_day, force=False, desktop_effects=False
                    )
                if result.get("status") in ("ok", "exists"):
                    self.ctx.db.mark_job_run("daily_journal", past_day)
        except Exception as exc:
            logger.warning("补写手账失败: %s", exc)

    def _weather(self, now: datetime.datetime, day: str) -> None:
        try:
            if not self._reached(str(self.ctx.config.get("schedule.weather_time", "08:30"))):
                return
            if self.ctx.db.job_has_run("weather", day):
                return
            if self._throttled("weather_today", 20):
                return
            result = WeatherService(self.ctx).ensure(day)
            if result:
                self.ctx.db.mark_job_run("weather", day)
                self._note("天气已更新")
        except Exception as exc:
            logger.warning("天气任务失败: %s", exc)

    def _agent_daily_enabled(self) -> bool:
        try:
            if not bool(self.ctx.config.get("agent.enabled", True)):
                return False
            if not bool(self.ctx.config.get("agent.autonomous_daily", False)):
                return False
            backend = str(self.ctx.config.get("agent.backend", "builtin")).lower()
            if backend in ("claude-code", "claude_code", "claude"):
                command = str(self.ctx.config.get("agent.claude_command", "claude") or "claude")
                return bool(shutil.which(command))
            return self.ctx.config.llm_ready()
        except Exception:
            return False

    def _notify_journal(self, day: str, title: str = "") -> None:
        """生成完成后推一条系统通知；失败静默。"""
        try:
            if not bool(self.ctx.config.get("features.journal_notify", True)):
                return
            from .extras import desktop

            desktop.notify(
                "今日手账已写好 · 浮生手账",
                f"{title or day}。打开浮生手账，看看今天被记住的样子。",
                self.ctx.config.data_dir,
            )
        except Exception:
            pass

    def _run_agent_daily(self, day: str) -> bool:
        """让本地代理自主完成当天手账；返回是否产出了可用的手账。"""
        from .agent import create_agent

        with_sound = bool(self.ctx.config.get("features.daily_soundtrack", False))
        sound_hint = "，并传入 with_sound=true 生成今日旋律" if with_sound else ""
        task = (
            f"现在是 {day} 的每日手账时间。请自主完成今天的手账：\n"
            f"1. 先调用 get_day_stats 查看 {day} 的真实聚合数据；\n"
            f"2. 调用 daily_ritual 生成 {day} 的文字手账与封面{sound_hint}；\n"
            "3. 检查结果，失败时如实说明，不要编造行为数据；\n"
            "4. 最后用一句温柔的话总结今天。"
        )
        self._note("代理开始自主生成今日手账")
        try:
            with self.ctx.runtime.journal_lock:
                result = create_agent(self.ctx, mode="autonomous").run(
                    task, session_id=f"daily-{day}"
                )
        except Exception as exc:
            logger.warning("代理每日手账失败: %s", exc)
            return False
        row = self.ctx.db.get_journal(day)
        raw_path = str((row or {}).get("path") or "")
        ok = bool(
            row
            and row.get("status") in ("ok", "exists")
            and raw_path
            and Path(raw_path).is_file()
        )
        if ok:
            self._note(f"代理完成今日手账：{(row or {}).get('title', '')}")
            return True
        logger.warning(
            "代理未产出可用手账（status=%s）：%s",
            result.status,
            (result.error or result.answer or "")[:300],
        )
        return False

    def _daily_journal(self, now: datetime.datetime, day: str) -> None:
        try:
            daily_time = str(self.ctx.config.get("schedule.daily_time", "22:00"))
            if not self._reached(daily_time):
                return
            existing = self.ctx.db.get_journal(day)
            if existing and existing.get("status") == "ok":
                path = existing.get("path") or ""
                try:
                    import os

                    if path and os.path.exists(path):
                        self.ctx.db.mark_job_run("daily_journal", day)
                        return
                except Exception:
                    pass
            if not self._has_activity(day, day):
                self._throttled("daily_nodata", 15)
                return
            # 夜间自主模式：先让代理完成文字 / 封面 / 旋律，失败再回退固定流水线
            if self._agent_daily_enabled() and not self.ctx.db.job_has_run(
                "agent_daily", day
            ):
                if not self._throttled("agent_daily_generate", 20):
                    if self._run_agent_daily(day):
                        self.ctx.db.mark_job_run("agent_daily", day)
                        self.ctx.db.mark_job_run("daily_journal", day)
                        row = self.ctx.db.get_journal(day) or {}
                        self._notify_journal(day, str(row.get("title") or ""))
                        return
                    self._note("代理未完成，回退固定流水线")
            if self._throttled("daily_generate", 5):
                return
            self._note("生成今日手账")
            with self.ctx.runtime.journal_lock:
                result = journal_report.generate(self.ctx, day, force=False)
            if result.get("status") in ("ok", "exists"):
                self.ctx.db.mark_job_run("daily_journal", day)
                self._note(f"今日手账完成：{result.get('title', '')}")
                if result.get("status") == "ok":
                    self._notify_journal(day, str(result.get("title") or ""))
            elif result.get("status") == "skipped":
                logger.info("今日手账跳过：%s", result.get("reason"))
        except Exception as exc:
            logger.warning("每日手账任务失败: %s", exc)

    def _monthly(self, now: datetime.datetime, day: str) -> None:
        try:
            try:
                monthly_day = int(self.ctx.config.get("schedule.monthly_day", 1) or 0)
            except (TypeError, ValueError):
                monthly_day = 1
            if monthly_day <= 0 or now.day < monthly_day:
                return
            monthly_time = str(self.ctx.config.get("schedule.monthly_time", "09:00"))
            if not self._reached(monthly_time):
                return
            month = shift_month(day[:7], -1)
            existing = self.ctx.db.get_report("monthly", month)
            if existing:
                raw_path = str(existing.get("path") or "")
                path = Path(raw_path) if raw_path else None
                if path and path.is_file():
                    self.ctx.db.mark_job_run("monthly_report", month)
                    return
            from .utils import month_bounds

            start_day, end_day = month_bounds(month)
            if not self._has_activity(start_day, end_day):
                return
            if self._throttled(f"monthly_{month}", 60):
                return
            self._note(f"生成 {month} 月报")
            with self.ctx.runtime.report_lock:
                result = monthly_report.generate(self.ctx, month, force=False)
            if result.get("status") in ("ok", "exists"):
                self.ctx.db.mark_job_run("monthly_report", month)
                self._note("月报完成")
        except Exception as exc:
            logger.warning("月报任务失败: %s", exc)

    def _weekly(self, now: datetime.datetime, day: str) -> None:
        try:
            if not bool(self.ctx.config.get("schedule.weekly_report", True)):
                return
            weekly_time = str(self.ctx.config.get("schedule.weekly_time", "21:00"))
            if not self._reached(weekly_time):
                return
            weekday = now.weekday()  # 周一 0
            if weekday == 6:
                label = iso_week_label(day)
            elif weekday in (0, 1):
                label = iso_week_label(add_days(day, -7))
            else:
                return
            existing = self.ctx.db.get_report("weekly", label)
            if existing:
                raw_path = str(existing.get("path") or "")
                path = Path(raw_path) if raw_path else None
                if path and path.is_file():
                    self.ctx.db.mark_job_run("weekly_report", label)
                    return
            from .utils import week_from_label

            start_day, end_day = week_from_label(label)
            if not self._has_activity(start_day, end_day):
                return
            if self._throttled(f"weekly_{label}", 120):
                return
            self._note(f"生成 {label} 周报")
            with self.ctx.runtime.report_lock:
                result = weekly_report.generate(self.ctx, label, force=False)
            if result.get("status") in ("ok", "exists"):
                self.ctx.db.mark_job_run("weekly_report", label)
                self._note("周报完成")
        except Exception as exc:
            logger.warning("周报任务失败: %s", exc)

    def _yearly(self, now: datetime.datetime, day: str) -> None:
        try:
            if not bool(self.ctx.config.get("schedule.yearly_report", True)):
                return
            if now.month != 1 or now.day > 10:
                return
            if not self._reached("10:00"):
                return
            year = str(now.year - 1)
            existing = self.ctx.db.get_report("yearly", year)
            if existing:
                raw_path = str(existing.get("path") or "")
                path = Path(raw_path) if raw_path else None
                if path and path.is_file():
                    self.ctx.db.mark_job_run("yearly_report", year)
                    return
            from .utils import year_bounds

            start_day, end_day = year_bounds(now.year - 1)
            if not self._has_activity(start_day, end_day):
                return
            if self._throttled(f"yearly_{year}", 240):
                return
            self._note(f"生成 {year} 年报")
            with self.ctx.runtime.report_lock:
                result = yearly_report.generate(self.ctx, year, force=False)
            if result.get("status") in ("ok", "exists"):
                self.ctx.db.mark_job_run("yearly_report", year)
                self._note("年报与时间胶囊完成")
        except Exception as exc:
            logger.warning("年报任务失败: %s", exc)

    def _night_reminder(self, now: datetime.datetime, day: str) -> None:
        try:
            if not bool(self.ctx.config.get("schedule.night_reminder", True)):
                return
            reminder_time = str(self.ctx.config.get("schedule.night_reminder_time", "23:40"))
            if not self._reached(reminder_time):
                return
            if now.hour < 21:
                return
            if self.ctx.db.job_has_run("night_reminder", day):
                return
            idle = winsys.idle_seconds()
            if idle is None or idle > 300:
                return
            from .extras import desktop

            desktop.notify(
                "夜深了 · 浮生手账",
                "今天的手账已经替你收好。要不要把最后一盏灯留早一点？",
                self.ctx.config.data_dir,
            )
            self.ctx.db.mark_job_run("night_reminder", day)
            self._note("发送熬夜提醒")
        except Exception as exc:
            logger.debug("熬夜提醒失败: %s", exc)

    def _sit_reminder(self, now: datetime.datetime) -> None:
        try:
            minutes = int(self.ctx.config.get("schedule.sit_reminder_minutes", 0) or 0)
            if minutes <= 0 or not (9 <= now.hour < 22):
                return
            if time.time() - self._last_sit < minutes * 60:
                return
            idle = winsys.idle_seconds()
            if idle is None or idle > 180:
                return
            from .extras import desktop

            desktop.notify(
                "起来走两步 · 浮生手账",
                "已经坐了一会儿了。喝口水，看看窗外。",
                self.ctx.config.data_dir,
            )
            self._last_sit = time.time()
            self._note("发送久坐提醒")
        except Exception:
            pass

    def _prune(self, now: datetime.datetime, day: str) -> None:
        try:
            keep_days = int(self.ctx.config.get("storage.keep_days", 0) or 0)
            if keep_days <= 0:
                return
            if now.hour < 3:
                return
            if self.ctx.db.job_has_run("prune", day):
                return
            deleted = self.ctx.db.prune(keep_days)
            self.ctx.db.mark_job_run("prune", day)
            if deleted:
                self._note(f"清理了 {deleted} 条过期采集数据")
        except Exception as exc:
            logger.warning("数据清理失败: %s", exc)
