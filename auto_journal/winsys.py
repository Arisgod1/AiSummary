"""Windows 原生能力：前台窗口、空闲、剪贴板、键盘计数、壁纸、窗口枚举。

全部通过 ctypes 调用，不需要 pywin32。非 Windows 平台安全降级。
"""
from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .utils import get_logger

IS_WINDOWS = sys.platform == "win32"
logger = get_logger("winsys")

if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    # ---------------------------- 基础类型 ----------------------------
    LRESULT = ctypes.c_ssize_t
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    class MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("message", wintypes.UINT),
            ("wParam", wintypes.WPARAM),
            ("lParam", wintypes.LPARAM),
            ("time", wintypes.DWORD),
            ("pt", wintypes.POINT),
        ]

    # ---------------------------- 函数签名 ----------------------------
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
    user32.GetLastInputInfo.restype = wintypes.BOOL
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
    user32.SystemParametersInfoW.argtypes = [
        wintypes.UINT,
        wintypes.UINT,
        wintypes.LPVOID,
        wintypes.UINT,
    ]
    user32.SystemParametersInfoW.restype = wintypes.BOOL

    kernel32.GetTickCount64.restype = ctypes.c_ulonglong
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    user32.SetWindowsHookExW.argtypes = [
        ctypes.c_int,
        HOOKPROC,
        wintypes.HMODULE,
        wintypes.DWORD,
    ]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostThreadMessageW.restype = wintypes.BOOL
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    WM_KEYDOWN = 0x0100
    WM_SYSKEYDOWN = 0x0104
    WM_QUIT = 0x0012
    WH_KEYBOARD_LL = 13
    CF_UNICODETEXT = 13
    CF_DIB = 8
    CF_DIBV5 = 17
    SPI_SETDESKWALLPAPER = 0x0014
    SPIF_UPDATEINIFILE = 0x01
    SPIF_SENDCHANGE = 0x02


# ---------------------------------------------------------------------------
# 基础信息
# ---------------------------------------------------------------------------
@dataclass
class ForegroundInfo:
    hwnd: int
    pid: int
    exe: str
    app: str
    title: str


@dataclass
class WindowInfo:
    hwnd: int
    pid: int
    exe: str
    title: str
    visible: bool


_pid_cache: dict[int, tuple[str, float]] = {}
_pid_cache_lock = threading.Lock()


def _process_exe(pid: int) -> str:
    if not IS_WINDOWS or pid <= 0:
        return ""
    now = time.time()
    with _pid_cache_lock:
        cached = _pid_cache.get(pid)
        if cached and now - cached[1] < 60:
            return cached[0]
    exe = ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if handle:
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buf))
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                exe = buf.value
        finally:
            kernel32.CloseHandle(handle)
    with _pid_cache_lock:
        if len(_pid_cache) > 512:
            _pid_cache.clear()
        _pid_cache[pid] = (exe, now)
    return exe


def _app_from_exe(exe: str) -> str:
    if not exe:
        return "未知应用"
    name = os.path.basename(exe)
    if name.lower().endswith(".exe"):
        name = name[:-4]
    return name or "未知应用"


def get_foreground() -> ForegroundInfo | None:
    if not IS_WINDOWS:
        return None
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(max(8, length + 1))
        user32.GetWindowTextW(hwnd, buf, len(buf))
        title = buf.value or ""
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe = _process_exe(int(pid.value))
        return ForegroundInfo(
            hwnd=int(hwnd),
            pid=int(pid.value),
            exe=exe,
            app=_app_from_exe(exe),
            title=title,
        )
    except Exception as exc:
        logger.debug("读取前台窗口失败: %s", exc)
        return None


def idle_seconds() -> float | None:
    """距最后一次键盘/鼠标输入过去的秒数。"""
    if not IS_WINDOWS:
        return None
    try:
        info = LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        tick = int(kernel32.GetTickCount64()) & 0xFFFFFFFF
        delta = (tick - int(info.dwTime)) & 0xFFFFFFFF
        return delta / 1000.0
    except Exception:
        return None


def enum_windows(only_visible: bool = False) -> list[WindowInfo]:
    if not IS_WINDOWS:
        return []
    results: list[WindowInfo] = []

    def _callback(hwnd, lparam):  # noqa: ANN001
        try:
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            visible = bool(user32.IsWindowVisible(hwnd))
            if only_visible and not visible:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, len(buf))
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            exe = _process_exe(int(pid.value))
            results.append(
                WindowInfo(
                    hwnd=int(hwnd),
                    pid=int(pid.value),
                    exe=exe,
                    title=buf.value or "",
                    visible=visible,
                )
            )
        except Exception:
            pass
        return True

    try:
        callback = WNDENUMPROC(_callback)
        user32.EnumWindows(callback, 0)
    except Exception as exc:
        logger.debug("枚举窗口失败: %s", exc)
    return results


# ---------------------------------------------------------------------------
# 剪贴板
# ---------------------------------------------------------------------------
def clipboard_sequence() -> int:
    if not IS_WINDOWS:
        return 0
    try:
        return int(user32.GetClipboardSequenceNumber())
    except Exception:
        return 0


def read_clipboard_text() -> str | None:
    if not IS_WINDOWS:
        return None
    try:
        if not user32.OpenClipboard(None):
            return None
        try:
            if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                return None
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return None
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return None
            try:
                return ctypes.wstring_at(ptr)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()
    except Exception as exc:
        logger.debug("读取剪贴板失败: %s", exc)
        return None


def clipboard_has_image() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        return bool(
            user32.IsClipboardFormatAvailable(CF_DIB)
            or user32.IsClipboardFormatAvailable(CF_DIBV5)
        )
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 键盘计数（只计数，不记录任何键值）
# ---------------------------------------------------------------------------
class KeyboardCounter(threading.Thread):
    def __init__(self):
        super().__init__(name="keyboard-counter", daemon=True)
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._count = 0
        self._available = False
        self._hook = None
        self._thread_id = 0
        self._callback_ref = None

    @property
    def available(self) -> bool:
        return self._available

    def drain(self) -> int:
        with self._lock:
            value, self._count = self._count, 0
        return value

    def _on_key(self, n_code, w_param, l_param):  # noqa: ANN001
        try:
            if n_code >= 0 and int(w_param) in (WM_KEYDOWN, WM_SYSKEYDOWN):
                with self._lock:
                    self._count += 1
        except Exception:
            pass
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def run(self) -> None:
        if not IS_WINDOWS:
            return
        try:
            self._thread_id = int(kernel32.GetCurrentThreadId())
            self._callback_ref = HOOKPROC(self._on_key)
            self._hook = user32.SetWindowsHookExW(
                WH_KEYBOARD_LL, self._callback_ref, kernel32.GetModuleHandleW(None), 0
            )
            if not self._hook:
                logger.warning("键盘钩子安装失败，打字统计将使用活跃时长近似")
                return
            self._available = True
            msg = MSG()
            while not self._stop_event.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret == 0 or ret == -1:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:
            logger.warning("键盘计数器异常: %s", exc)
        finally:
            self._available = False
            if self._hook:
                try:
                    user32.UnhookWindowsHookEx(self._hook)
                except Exception:
                    pass
                self._hook = None

    def stop(self) -> None:
        self._stop_event.set()
        if IS_WINDOWS and self._thread_id:
            try:
                user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# 单实例锁
# ---------------------------------------------------------------------------
_instance_mutex = None


def acquire_instance_lock(name: str = "Local\\FushengJournal") -> bool:
    """Windows 命名互斥量；已有实例运行时返回 False。非 Windows 不限制。"""
    global _instance_mutex
    if not IS_WINDOWS:
        return True
    if _instance_mutex:
        return True
    try:
        handle = kernel32.CreateMutexW(None, False, name)
        if not handle:
            return True
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False
        _instance_mutex = handle
        return True
    except Exception as exc:
        logger.debug("单实例锁不可用: %s", exc)
        return True


# ---------------------------------------------------------------------------
# 壁纸
# ---------------------------------------------------------------------------
def set_wallpaper(path: str | Path) -> bool:
    if not IS_WINDOWS:
        return False
    target = str(Path(path).resolve())
    if not Path(target).exists():
        return False
    try:
        # 设为填充模式，避免拉伸变形
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.SetValueEx(key, "WallpaperStyle", 0, winreg.REG_SZ, "10")
                winreg.SetValueEx(key, "TileWallpaper", 0, winreg.REG_SZ, "0")
        except Exception:
            pass
        ok = user32.SystemParametersInfoW(
            SPI_SETDESKWALLPAPER,
            0,
            ctypes.c_wchar_p(target),
            SPIF_UPDATEINIFILE | SPIF_SENDCHANGE,
        )
        return bool(ok)
    except Exception as exc:
        logger.warning("设置壁纸失败: %s", exc)
        return False


def platform_name() -> str:
    return "Windows" if IS_WINDOWS else sys.platform
