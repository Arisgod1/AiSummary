"""Windows 桌面能力：SAPI 朗读、Toast 通知、壁纸（全部静默降级）。"""
from __future__ import annotations

import datetime
import os
import subprocess
import threading
from pathlib import Path

from ..utils import get_logger
from ..winsys import IS_WINDOWS, set_wallpaper

logger = get_logger("desktop")
_CREATE_NO_WINDOW = 0x08000000


def _run_powershell(script_path: Path, timeout: float = 30) -> bool:
    if not IS_WINDOWS:
        return False
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script_path),
            ],
            timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
            capture_output=True,
        )
        return proc.returncode == 0
    except FileNotFoundError:
        logger.debug("未找到 PowerShell，桌面能力不可用")
    except subprocess.TimeoutExpired:
        logger.debug("PowerShell 脚本超时: %s", script_path.name)
    except Exception as exc:
        logger.debug("PowerShell 脚本执行失败: %s", exc)
    return False


def _write_script(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8-sig")


def speak_text(text: str, rate: int = -1, data_dir: Path | None = None) -> bool:
    """用 Windows SAPI 朗读文本。阻塞调用，建议放在线程里。"""
    if not IS_WINDOWS or not (text or "").strip():
        return False
    base = Path(data_dir) if data_dir else Path(os.environ.get("TEMP", ".")) / "fushou_journal"
    base.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%H%M%S%f")
    text_path = base / f"tts_{stamp}.txt"
    script_path = base / f"tts_{stamp}.ps1"
    try:
        text_path.write_text(text[:4000], encoding="utf-8")
        text_literal = str(text_path).replace("'", "''")
        script = f"""Add-Type -AssemblyName System.Speech
$text = [IO.File]::ReadAllText('{text_literal}', [Text.Encoding]::UTF8)
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.Rate = {int(rate)}
$synth.Volume = 90
$synth.Speak($text)
"""
        _write_script(script_path, script)
        return _run_powershell(script_path, timeout=300)
    except Exception as exc:
        logger.debug("朗读失败: %s", exc)
        return False
    finally:
        for p in (text_path, script_path):
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass


def speak_async(text: str, data_dir: Path | None = None) -> None:
    threading.Thread(
        target=speak_text, args=(text, -1, data_dir), daemon=True
    ).start()


def notify(title: str, message: str, data_dir: Path | None = None) -> bool:
    """Windows 10/11 Toast 通知。失败静默。"""
    if not IS_WINDOWS:
        return False
    base = Path(data_dir) if data_dir else Path(os.environ.get("TEMP", ".")) / "fushou_journal"
    base.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%H%M%S%f")
    title_path = base / f"toast_title_{stamp}.txt"
    message_path = base / f"toast_msg_{stamp}.txt"
    script_path = base / f"toast_{stamp}.ps1"
    try:
        title_path.write_text(title[:120], encoding="utf-8")
        message_path.write_text(message[:400], encoding="utf-8")
        title_literal = str(title_path).replace("'", "''")
        message_literal = str(message_path).replace("'", "''")
        script = f"""[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType=WindowsRuntime] | Out-Null
$title = [IO.File]::ReadAllText('{title_literal}', [Text.Encoding]::UTF8)
$message = [IO.File]::ReadAllText('{message_literal}', [Text.Encoding]::UTF8)
$template = [Windows.UI.Notifications.ToastTemplateType]::ToastText02
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent($template)
$nodes = $xml.GetElementsByTagName("text")
$nodes[0].AppendChild($xml.CreateTextNode($title)) | Out-Null
$nodes[1].AppendChild($xml.CreateTextNode($message)) | Out-Null
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('浮生手账').Show($toast)
"""
        _write_script(script_path, script)
        return _run_powershell(script_path, timeout=25)
    except Exception as exc:
        logger.debug("通知失败: %s", exc)
        return False
    finally:
        for p in (title_path, message_path, script_path):
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass


def apply_wallpaper(path: str | Path) -> bool:
    try:
        return set_wallpaper(path)
    except Exception as exc:
        logger.debug("壁纸设置失败: %s", exc)
        return False


def journal_speech_text(title: str, quote: str, letter: str) -> str:
    parts = [title, quote, letter]
    return "。".join(p.strip().rstrip("。") for p in parts if p and p.strip()) + "。"
