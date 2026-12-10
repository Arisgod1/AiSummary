"""剪贴板好句采集器：只保存通过隐私过滤的短文本。"""
from __future__ import annotations

import re
import time

from .. import winsys
from ..categories import friendly_name, privacy_decision
from ..utils import clean_title, is_url, sha1_text, ts_to_day
from .base import BaseCollector

SENSITIVE_RE = re.compile(
    r"(?i)(password|passwd|pwd|secret|token|api[\s_-]?key|authorization|bearer|"
    r"验证码|动态码|密码|银行卡|信用卡|身份证|私钥|助记词|支付密码|登录密码)"
)


def looks_sensitive(text: str) -> bool:
    if not text:
        return True
    if SENSITIVE_RE.search(text):
        return True
    compact = re.sub(r"\s+", "", text)
    if len(compact) >= 32 and re.fullmatch(r"[A-Za-z0-9+/=_-]+", compact):
        return True  # 疑似 token / base64
    if re.search(r"\b1[3-9]\d{9}\b", text):
        return True  # 手机号
    if re.search(r"\b\d{17}[\dXx]\b", text):
        return True  # 身份证
    if re.search(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", text):
        return True  # 邮箱
    if re.search(r"\b\d{16,19}\b", text):
        return True  # 银行卡
    if len(compact) >= 12:
        digits = sum(ch.isdigit() for ch in compact)
        if digits / max(1, len(compact)) > 0.55:
            return True
    if is_url(text) or text.strip().lower().startswith(("http://", "https://", "www.")):
        return True
    if re.match(r"^[A-Za-z]:\\", text.strip()) and "\n" not in text:
        return True
    return False


def normalize_text(text: str) -> str:
    t = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t


class ClipboardCollector(BaseCollector):
    key = "clipboard"
    display_name = "好句"
    interval_config = "collect.clipboard_interval"
    default_interval = 2.0
    windows_only = True

    def on_start(self) -> None:
        self._last_seq = winsys.clipboard_sequence()
        self._last_hash = ""
        self._captured = int(
            self.ctx.db.fetch_value("SELECT COUNT(*) FROM clipboard_items", default=0) or 0
        )
        self._enabled = bool(self.ctx.config.get("collect.clipboard", True))

    def tick(self) -> None:
        if not self._enabled:
            self.ctx.runtime.status.set(
                self.key, "disabled", name=self.display_name
            )
            return
        seq = winsys.clipboard_sequence()
        if seq == self._last_seq:
            return
        # 先记下序号，避免剪贴板里是图片等非文本时每 2 秒重复读取
        self._last_seq = seq
        raw = winsys.read_clipboard_text()
        if raw is None:
            return

        min_chars = int(self.ctx.config.get("collect.clipboard_min_chars", 8) or 8)
        max_chars = int(self.ctx.config.get("collect.clipboard_max_chars", 500) or 500)
        text = normalize_text(raw)
        if len(text) < min_chars or len(text) > max_chars:
            return
        if looks_sensitive(text):
            return

        fg = winsys.get_foreground()
        app = ""
        title = ""
        if fg:
            decision = privacy_decision(fg.app, fg.exe, fg.title, self.ctx.config)
            if decision is not None:
                return
            app = friendly_name(fg.app, fg.exe)
            title = clean_title(fg.title)[:120]

        day = ts_to_day(int(time.time()))
        hash_value = sha1_text(f"{day}|{text}")
        if hash_value == self._last_hash:
            return
        if self.ctx.db.add_clipboard(
            ts=int(time.time()), text=text, hash_value=hash_value, app=app, title=title
        ):
            self._captured += 1
            self._last_hash = hash_value
            self.ctx.runtime.status.set(
                self.key,
                "running",
                name=self.display_name,
                last_text=text[:60],
                total=self._captured,
                captured_ts=int(time.time()),
            )

    def heartbeat_extra(self) -> dict:
        return {"total": self._captured, "enabled": self._enabled}
