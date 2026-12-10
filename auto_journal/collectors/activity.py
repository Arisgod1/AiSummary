"""活跃 / 空闲 / 按键计数采集器。"""
from __future__ import annotations

import time
from collections import defaultdict

from .. import winsys
from ..utils import now_ts, ts_to_day
from .base import BaseCollector


class ActivityCollector(BaseCollector):
    key = "activity"
    display_name = "活跃度"
    interval_config = "collect.activity_interval"
    default_interval = 5.0
    windows_only = True

    def on_start(self) -> None:
        self._last_mono = time.monotonic()
        self._last_flush = time.monotonic()
        self._buffer: dict[int, list[int]] = defaultdict(lambda: [0, 0, 0])
        self._keyboard: winsys.KeyboardCounter | None = None
        self._last_idle: float | None = None
        if bool(self.ctx.config.get("collect.keyboard_counter", True)):
            counter = winsys.KeyboardCounter()
            counter.start()
            self._keyboard = counter
        self._typing_minutes = 0

    def tick(self) -> None:
        now_mono = time.monotonic()
        dt = now_mono - self._last_mono
        self._last_mono = now_mono
        if dt <= 0 or dt > 120:  # 休眠 / 长时间挂起不计入
            return
        idle = winsys.idle_seconds()
        if idle is None:
            return
        self._last_idle = idle
        threshold = float(self.ctx.config.get("collect.idle_threshold", 90) or 90)
        active = idle <= threshold
        minute = int(time.time()) // 60 * 60
        bucket = self._buffer[minute]
        if active:
            bucket[0] += int(round(dt))
        else:
            bucket[1] += int(round(dt))
        keys = self._keyboard.drain() if self._keyboard else 0
        if keys:
            bucket[2] += keys
            self._typing_minutes += 1

        if time.monotonic() - self._last_flush >= 30:
            self.flush()

        self.ctx.runtime.status.set(
            self.key,
            "running",
            name=self.display_name,
            active=active,
            idle_seconds=round(idle, 1),
            keyboard=self._keyboard.available if self._keyboard else False,
        )

    def flush(self) -> None:
        if not self._buffer:
            self._last_flush = time.monotonic()
            return
        rows = []
        for minute, values in self._buffer.items():
            active, idle, keys = values
            if active <= 0 and idle <= 0 and keys <= 0:
                continue
            rows.append(
                (minute, ts_to_day(minute), int(active), int(idle), int(keys))
            )
        self._buffer.clear()
        self._last_flush = time.monotonic()
        if rows:
            self.ctx.db.add_activity_batch(rows)

    def heartbeat_extra(self) -> dict:
        return {
            "keyboard": self._keyboard.available if self._keyboard else False,
            "idle_seconds": round(self._last_idle or 0, 1),
            "buffer_minutes": len(self._buffer),
        }

    def on_stop(self) -> None:
        self.flush()
        if self._keyboard:
            self._keyboard.stop()
