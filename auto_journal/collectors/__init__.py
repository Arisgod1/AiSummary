"""采集器集合与生命周期管理。"""
from __future__ import annotations

from ..context import AppContext
from ..utils import get_logger
from .activity import ActivityCollector
from .clipboard import ClipboardCollector
from .music import MusicCollector
from .screenshots import ScreenshotCollector
from .weather import WeatherService
from .window import WindowCollector

logger = get_logger("collectors")

__all__ = [
    "ActivityCollector",
    "WindowCollector",
    "MusicCollector",
    "ScreenshotCollector",
    "ClipboardCollector",
    "WeatherService",
    "CollectorManager",
]


class CollectorManager:
    def __init__(self, ctx: AppContext):
        self.ctx = ctx
        self.collectors = [
            ActivityCollector(ctx),
            WindowCollector(ctx),
            MusicCollector(ctx),
            ScreenshotCollector(ctx),
            ClipboardCollector(ctx),
        ]

    def start(self) -> None:
        for collector in self.collectors:
            collector.start()

    def stop(self) -> None:
        for collector in self.collectors:
            try:
                collector.stop()
            except Exception as exc:
                logger.warning("停止采集器 %s 失败: %s", collector.key, exc)

    def snapshot(self) -> dict:
        return self.ctx.runtime.status.snapshot()
