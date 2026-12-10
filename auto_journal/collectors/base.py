"""采集器基类：独立线程、异常自愈、心跳、优雅退出。"""
from __future__ import annotations

import threading
import time
import traceback
from typing import Any

from ..context import AppContext
from ..utils import get_logger, now_ts
from ..winsys import IS_WINDOWS

logger = get_logger("collector")


class BaseCollector:
    key = "base"
    display_name = "采集器"
    interval_config = ""
    default_interval = 5.0
    windows_only = False

    def __init__(self, ctx: AppContext):
        self.ctx = ctx
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_heartbeat = 0.0
        self._errors = 0

    @property
    def interval(self) -> float:
        raw = (
            self.ctx.config.get(self.interval_config, self.default_interval)
            if self.interval_config
            else self.default_interval
        )
        try:
            return max(0.5, float(raw))
        except Exception:
            return self.default_interval

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        if self.windows_only and not IS_WINDOWS:
            self.ctx.runtime.status.set(
                self.key, "unsupported", name=self.display_name, reason="当前系统不支持该采集"
            )
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name=f"collector-{self.key}", daemon=True
        )
        self._thread.start()
        logger.info("采集器启动：%s（间隔 %.1fs）", self.display_name, self.interval)

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=6)
        logger.info("采集器停止：%s", self.display_name)

    # ----- 子类实现 -----
    def on_start(self) -> None:
        pass

    def on_stop(self) -> None:
        pass

    def tick(self) -> None:
        raise NotImplementedError

    def heartbeat_extra(self) -> dict[str, Any]:
        return {}

    # ----- 循环 -----
    def _loop(self) -> None:
        started = now_ts()
        self.ctx.runtime.status.set(
            self.key,
            "running",
            name=self.display_name,
            interval=self.interval,
            started_ts=started,
        )
        try:
            self.on_start()
        except Exception as exc:
            logger.warning("采集器 %s 初始化失败: %s", self.key, exc)
            self.ctx.runtime.status.set(
                self.key, "error", name=self.display_name, error=str(exc)[:200]
            )

        while not self._stop.is_set():
            tick_start = time.monotonic()
            try:
                self.tick()
                if self._errors:
                    logger.info("采集器 %s 恢复正常", self.key)
                self._errors = 0
                if self.ctx.runtime.status.get(self.key, {}).get("state") == "error":
                    self.ctx.runtime.status.set(
                        self.key,
                        "running",
                        name=self.display_name,
                        interval=self.interval,
                        error="",
                        errors=0,
                    )
            except Exception as exc:
                self._errors += 1
                if self._errors == 1 or self._errors % 10 == 0:
                    logger.warning(
                        "采集器 %s 第 %d 次异常: %s\n%s",
                        self.key,
                        self._errors,
                        exc,
                        traceback.format_exc(limit=3),
                    )
                self.ctx.runtime.status.set(
                    self.key,
                    "error",
                    name=self.display_name,
                    error=str(exc)[:300],
                    errors=self._errors,
                )
                self._stop.wait(5)
                continue

            now = time.monotonic()
            if now - self._last_heartbeat >= 30:
                self._last_heartbeat = now
                try:
                    extra = {"state": "running", **self.heartbeat_extra()}
                    self.ctx.db.heartbeat(self.key, extra)
                except Exception:
                    pass

            elapsed = time.monotonic() - tick_start
            self._stop.wait(max(0.2, self.interval - elapsed))

        try:
            self.on_stop()
        except Exception as exc:
            logger.warning("采集器 %s 退出清理失败: %s", self.key, exc)
        try:
            self.ctx.db.heartbeat(self.key, {"state": "stopped"})
        except Exception:
            pass
        self.ctx.runtime.status.set(self.key, "stopped", name=self.display_name)
