"""截图发现采集器：只记录文件元数据，不复制、不上传。"""
from __future__ import annotations

import datetime
import os
import time

from .base import BaseCollector

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}


class ScreenshotCollector(BaseCollector):
    key = "screenshots"
    display_name = "截图"
    interval_config = "collect.screenshot_interval"
    default_interval = 30.0
    windows_only = False

    def on_start(self) -> None:
        self._first_scan = True
        self._last_scan = 0.0
        self._captured = int(
            self.ctx.db.fetch_value("SELECT COUNT(*) FROM screenshots", default=0) or 0
        )
        self._last_new = 0

    def tick(self) -> None:
        now = time.time()
        if self._first_scan:
            # 首次扫描从今天零点开始，避免错过当天早些时候的截图
            cutoff = datetime.datetime.combine(
                datetime.date.today(), datetime.time.min
            ).timestamp()
        else:
            cutoff = max(0.0, self._last_scan - 300)
        new_count = 0
        dirs = self.ctx.config.screenshot_dirs()
        existing_dirs = 0
        for folder in dirs:
            scanned = 0
            try:
                if not folder.exists() or not folder.is_dir():
                    continue
                existing_dirs += 1
                with os.scandir(folder) as entries:
                    for entry in entries:
                        scanned += 1
                        if scanned > 20000:
                            break
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        if os.path.splitext(entry.name)[1].lower() not in IMAGE_EXTS:
                            continue
                        try:
                            stat = entry.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if stat.st_mtime < cutoff or stat.st_mtime > now + 300:
                            continue
                        if stat.st_size < 4096:
                            continue
                        if self.ctx.db.add_screenshot(
                            path=entry.path,
                            ts=int(stat.st_mtime),
                            folder=str(folder),
                            size=int(stat.st_size),
                        ):
                            new_count += 1
            except OSError as exc:
                self.ctx.logger.debug("扫描截图目录失败 %s: %s", folder, exc)
        self._first_scan = False
        self._last_scan = now
        self._last_new = new_count
        if new_count:
            self._captured += new_count
            self.ctx.logger.info("发现 %d 张新截图", new_count)
        self.ctx.runtime.status.set(
            self.key,
            "running",
            name=self.display_name,
            dirs=existing_dirs,
            last_new=new_count,
            total=self._captured,
        )

    def heartbeat_extra(self) -> dict:
        return {"dirs": len(self.ctx.config.screenshot_dirs()), "total": self._captured}
