"""Windows API 追蹤 Chrome 瀏覽器視窗位置、分頁標題、PID 與前景狀態（支援多螢幕）。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import re

user32 = ctypes.windll.user32

MONITOR_DEFAULTTONEAREST = 2

_NOTIF_PREFIX_RE = re.compile(r"^\(\d+\)\s*")
_SUFFIX_RE = re.compile(r"\s*[-–—]\s*(YouTube|Twitch|Google Chrome)\s*$", re.IGNORECASE)


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
    ]


@dataclass
class TrackedWindowInfo:
    hwnd: int
    pid: int
    title: str
    left: int
    top: int
    right: int
    bottom: int
    is_fullscreen: bool

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)


def clean_stream_title(raw_title: str) -> str:
    """從 Chrome 分頁標題萃取出乾淨的直播標題（移除通知數字與網站後綴）。"""
    t = _NOTIF_PREFIX_RE.sub("", raw_title.strip())
    for _ in range(3):
        nt = _SUFFIX_RE.sub("", t).strip()
        if nt == t:
            break
        t = nt
    return t


def _get_window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _get_class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _get_window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _is_stream_title(title: str) -> bool:
    low = title.lower()
    if "youtube" not in low and "twitch" not in low:
        return False
    # 若只是停在 YouTube / Twitch 首頁（沒有具體影片或實況標題），視為沒有在播影片
    cleaned = clean_stream_title(title).lower()
    if cleaned in ("", "youtube", "twitch", "youtube music", "首頁", "home"):
        return False
    return True


def _inspect_hwnd(hwnd: int) -> TrackedWindowInfo | None:
    if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return None
    if _get_class_name(hwnd) != "Chrome_WidgetWin_1":
        return None
    title = _get_window_title(hwnd)
    if not title:
        return None

    rect = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    if (rect.right - rect.left) < 200 or (rect.bottom - rect.top) < 150:
        return None

    hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    is_fs = False
    if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        m = mi.rcMonitor
        is_fs = (
            rect.left <= m.left + 8
            and rect.top <= m.top + 8
            and rect.right >= m.right - 8
            and rect.bottom >= m.bottom - 8
        )

    return TrackedWindowInfo(
        hwnd=hwnd,
        pid=_get_window_pid(hwnd),
        title=title,
        left=rect.left,
        top=rect.top,
        right=rect.right,
        bottom=rect.bottom,
        is_fullscreen=is_fs,
    )


def find_target_chrome_window() -> TrackedWindowInfo | None:
    """
    優先尋找：
    1. 目前前景且正在看 YouTube / Twitch 的 Chrome 視窗
    2. 任何可見且標題含 YouTube / Twitch 的 Chrome 視窗
    3. 目前前景的 Chrome 視窗
    4. 第一個可見的 Chrome 視窗
    """
    fg = user32.GetForegroundWindow()
    fg_info = _inspect_hwnd(fg) if fg else None
    if fg_info and _is_stream_title(fg_info.title):
        return fg_info

    candidates: list[TrackedWindowInfo] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_cb(hwnd: int, _lparam: int) -> bool:
        info = _inspect_hwnd(hwnd)
        if info is not None:
            candidates.append(info)
        return True

    user32.EnumWindows(enum_cb, 0)

    for c in candidates:
        if _is_stream_title(c.title):
            return c
    if fg_info:
        return fg_info
    return candidates[0] if candidates else None


def is_watching_stream_foreground(own_pid: int) -> bool:
    """判斷目前前景視窗是否為 YouTube/Twitch 直播視窗，或是本工具自身的視窗。"""
    fg = user32.GetForegroundWindow()
    if not fg:
        return False
    if _get_window_pid(fg) == own_pid:
        return True
    info = _inspect_hwnd(fg)
    if info and _is_stream_title(info.title):
        return True
    return False
