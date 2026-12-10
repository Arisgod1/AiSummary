"""配置加载：默认值、深度合并、环境变量覆盖、脱敏与安全保存。"""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any

APP_VERSION = "1.4.0"
APP_NAME = "浮生手账"

DEFAULT_CONFIG: dict[str, Any] = {
    "app": {
        "name": APP_NAME,
        "nickname": "你",
        "version": APP_VERSION,
        "first_run": True,
    },
    "user": {
        "city": "北京",
        "lat": 39.9042,
        "lon": 116.4074,
        "timezone": "Asia/Shanghai",
    },
    "schedule": {
        "daily_time": "22:00",
        "weather_time": "08:30",
        "monthly_day": 1,
        "monthly_time": "09:00",
        "weekly_report": True,
        "weekly_time": "21:00",
        "yearly_report": True,
        "night_reminder": True,
        "night_reminder_time": "23:40",
        "sit_reminder_minutes": 0,
    },
    "collect": {
        "window_interval": 4,
        "activity_interval": 5,
        "music_interval": 15,
        "clipboard_interval": 2,
        "screenshot_interval": 30,
        "idle_threshold": 90,
        "keyboard_counter": True,
        "clipboard": True,
        "clipboard_min_chars": 8,
        "clipboard_max_chars": 500,
        "screenshot_dirs": [
            "%USERPROFILE%\\Pictures\\Screenshots",
            "%USERPROFILE%\\Pictures\\屏幕截图",
            "%USERPROFILE%\\Pictures\\Screenshots\\Captures",
        ],
        "blocked_apps": [
            "1password.exe",
            "keepass.exe",
            "keepassxc.exe",
            "bitwarden.exe",
            "lastpass.exe",
        ],
        "blocked_title_keywords": [
            "密码",
            "password",
            "验证码",
            "支付密码",
            "银行",
            "私密",
            "密保",
        ],
        "private_apps": [
            "telegram.exe",
            "signal.exe",
            "whatsapp.exe",
        ],
        "collect_titles": True,
    },
    "categories": {
        "rules": [],
    },
    "ai": {
        "provider": "offline",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "api_key": "",
        "temperature": 0.85,
        "max_tokens": 2200,
        "timeout": 90,
    },
    "image": {
        "provider": "agent",
        "base_url": "https://image.pollinations.ai",
        "model": "flux",
        "api_key": "",
        "width": 1024,
        "height": 1280,
        "timeout": 180,
    },
    "agent": {
        "enabled": True,
        # builtin：内置轻量 runtime；claude-code：已安装的 Claude Code CLI
        "backend": "builtin",
        "mode": "assistant",
        "confirm_write": True,
        "memory": True,
        "max_steps": 8,
        "max_tokens": 1600,
        "max_chars": 24000,
        "allowed_tools": [],
        # 到了夜里生成时间，让代理自主完成文字 / 封面 / 旋律；
        # 失败或模型未配置时仍回退到固定流水线。
        "autonomous_daily": False,
        "claude_command": "claude",
        "claude_model": "",
        "claude_timeout": 900,
        "claude_max_budget_usd": 0.0,
        "claude_allowed_tools": "Read,Write,Edit,Glob,Grep,Bash(python -m auto_journal *)",
    },
    "web": {
        "host": "127.0.0.1",
        "port": 8765,
        "open_browser": True,
    },
    "features": {
        "tts": False,
        "wallpaper": False,
        "achievements": True,
        "share_card": True,
        "time_capsule": True,
        "daily_soundtrack": False,
        "journal_notify": True,
    },
    "storage": {
        "keep_days": 0,
        "journal_dir": "journal",
        "data_dir": "data",
    },
}

SECRET_PATHS = {"ai.api_key", "image.api_key"}

ENV_OVERRIDES = {
    "AUTO_JOURNAL_AI_PROVIDER": "ai.provider",
    "AUTO_JOURNAL_AI_BASE": "ai.base_url",
    "AUTO_JOURNAL_AI_MODEL": "ai.model",
    "AUTO_JOURNAL_AI_KEY": "ai.api_key",
    "AUTO_JOURNAL_IMAGE_PROVIDER": "image.provider",
    "AUTO_JOURNAL_IMAGE_BASE": "image.base_url",
    "AUTO_JOURNAL_IMAGE_KEY": "image.api_key",
    "AUTO_JOURNAL_AGENT_MODE": "agent.mode",
    "AUTO_JOURNAL_PORT": "web.port",
    "AUTO_JOURNAL_HOST": "web.host",
}


def deep_merge(base: dict, override: dict) -> dict:
    """递归合并，override 优先；列表整体替换。"""
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding=encoding)
    os.replace(tmp, path)


class Config:
    """线程安全配置容器。以点号路径读写，例如 cfg.get('schedule.daily_time')。"""

    def __init__(self, root: Path, data: dict[str, Any]):
        self.root = root
        self.path = root / "config.json"
        self._data = data
        self._lock = threading.RLock()

    # ---------- 加载 / 保存 ----------
    @classmethod
    def load(cls, root: str | Path | None = None) -> "Config":
        root_path = Path(root) if root else Path(__file__).resolve().parent.parent
        cfg = cls(root_path, copy.deepcopy(DEFAULT_CONFIG))
        raw: dict[str, Any] = {}
        if cfg.path.exists():
            try:
                raw = json.loads(cfg.path.read_text(encoding="utf-8"))
            except Exception:
                # 配置损坏时保留原文件，以默认值运行
                try:
                    cfg.path.replace(cfg.path.with_suffix(".json.broken"))
                except Exception:
                    pass
                raw = {}
        cfg._data = deep_merge(DEFAULT_CONFIG, raw)
        cfg._apply_env()
        if not cfg.path.exists():
            cfg.save()
        return cfg

    def _apply_env(self) -> None:
        for env_key, dotted in ENV_OVERRIDES.items():
            value = os.environ.get(env_key)
            if value is None or value == "":
                continue
            if dotted.endswith("port"):
                try:
                    value = int(value)
                except ValueError:
                    continue
            self._set_raw(dotted, value)

    # ---------- 访问 ----------
    def _get_raw(self, dotted: str, default: Any = None) -> Any:
        node: Any = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def _set_raw(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self._data
        for part in parts[:-1]:
            if not isinstance(node.get(part), dict):
                node[part] = {}
            node = node[part]
        node[parts[-1]] = value

    def get(self, dotted: str, default: Any = None) -> Any:
        with self._lock:
            return copy.deepcopy(self._get_raw(dotted, default))

    def set(self, dotted: str, value: Any) -> None:
        with self._lock:
            self._set_raw(dotted, value)

    def update(self, mapping: dict[str, Any]) -> None:
        with self._lock:
            for dotted, value in mapping.items():
                self._set_raw(dotted, value)

    def as_dict(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    def public_dict(self) -> dict[str, Any]:
        """脱敏后的配置，供 Web 设置页展示。"""
        data = self.as_dict()
        for dotted in SECRET_PATHS:
            node = data
            parts = dotted.split(".")
            for part in parts[:-1]:
                node = node.get(part, {}) if isinstance(node, dict) else {}
            if isinstance(node, dict) and node.get(parts[-1]):
                key = str(node[parts[-1]])
                node[parts[-1]] = key[:4] + "••••" + key[-4:] if len(key) > 10 else "••••••"
        # 环境变量存在时标记
        data["_env"] = {k: True for k in ENV_OVERRIDES if os.environ.get(k)}
        return data

    def save(self) -> None:
        with self._lock:
            text = json.dumps(self._data, ensure_ascii=False, indent=2)
            atomic_write_text(self.path, text + "\n")

    # ---------- 路径 ----------
    def root_path(self, dotted: str) -> Path:
        value = str(self.get(dotted, "")).strip() or "."
        path = Path(os.path.expandvars(value))
        if not path.is_absolute():
            path = self.root / path
        return path

    @property
    def data_dir(self) -> Path:
        path = self.root_path("storage.data_dir")
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def journal_dir(self) -> Path:
        path = self.root_path("storage.journal_dir")
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def covers_dir(self) -> Path:
        path = self.journal_dir / "covers"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def reports_dir(self) -> Path:
        path = self.journal_dir / "reports"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def logs_dir(self) -> Path:
        path = self.data_dir / "logs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def db_path(self) -> Path:
        return self.data_dir / "journal.db"

    def screenshot_dirs(self) -> list[Path]:
        result: list[Path] = []
        configured = self.get("collect.screenshot_dirs", []) or []
        if not [x for x in configured if str(x).strip()]:
            configured = DEFAULT_CONFIG["collect"]["screenshot_dirs"]
        for raw in configured:
            expanded = os.path.expandvars(str(raw))
            if expanded and expanded != str(raw):
                result.append(Path(expanded))
            else:
                p = Path(expanded)
                if not p.is_absolute():
                    p = self.root / p
                result.append(p)
        return result

    # ---------- 常用判断 ----------
    def llm_ready(self) -> bool:
        provider = str(self.get("ai.provider", "offline")).lower()
        if provider in ("", "offline", "none"):
            return False
        key = str(self.get("ai.api_key", "")).strip()
        if provider == "anthropic":
            return bool(key.strip())
        base = str(self.get("ai.base_url", "")).strip()
        if provider == "openai" and not base:
            return False
        if key:
            return True
        # 本地 OpenAI 兼容端点（Ollama / LM Studio 等）通常不需要 Key
        try:
            from urllib.parse import urlparse

            host = (urlparse(base).hostname or "").lower()
            return host in {"localhost", "127.0.0.1", "::1"}
        except Exception:
            return False

    def image_ready(self) -> str:
        provider = str(self.get("image.provider", "agent")).lower()
        if provider == "agent":
            # 一个文本模型即可：让它写画面谱，本地渲染；没配模型就退回程序化
            return "agent" if self.llm_ready() else "procedural"
        if provider == "pollinations":
            return "pollinations"
        if provider == "openai" and str(self.get("image.api_key", "")).strip():
            return "openai"
        return "procedural"

    def expanded_snapshot(self) -> dict[str, Any]:
        """供 API 返回的公开路径信息。"""
        return {
            "root": str(self.root),
            "data_dir": str(self.data_dir),
            "journal_dir": str(self.journal_dir),
            "db_path": str(self.db_path),
            "screenshot_dirs": [str(p) for p in self.screenshot_dirs()],
        }
