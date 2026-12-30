"""Windows API 追蹤 Chrome 瀏覽器視窗位置、分頁標題、PID 與前景狀態（支援多螢幕）。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import re

import numpy as np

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


_NON_VIDEO_TITLES = {
    "",
    "youtube",
    "twitch",
    "youtube music",
    "首頁",
    "home",
    "subscriptions",
    "訂閱內容",
    "shorts",
    "browse",
    "目錄",
    "following",
    "追隨中",
    "history",
    "觀看紀錄",
    "watch later",
    "稍後觀看",
    "library",
    "媒體庫",
    "explore",
    "探索",
}


def _is_stream_title(title: str) -> bool:
    low = title.lower()
    if "youtube" not in low and "twitch" not in low:
        return False
    # 若只是停在 YouTube / Twitch 首頁、訂閱、目錄、搜尋等非影片頁面，視為沒有在播影片
    cleaned = clean_stream_title(title).lower()
    if cleaned in _NON_VIDEO_TITLES:
        return False
    if cleaned.startswith("search ") or cleaned.endswith(" - search") or cleaned.endswith(" - 搜尋"):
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


def classify_layout_from_strips(
    strip_35: np.ndarray,
    strip_55: np.ndarray,
    strip_80: np.ndarray,
) -> str | None:
    """
    從 Chrome 視窗高度 35%、55%、80% 的三條 1px RGB 橫條 (shape: [W, 3])
    判斷目前是 'theater'（劇院模式置中）還是 'standard'（一般模式左影片＋右聊天室）。
    若畫面全黑轉場無法判斷，回傳 None（保持原狀不跳動）。
    """
    w = strip_35.shape[0]
    if w < 100:
        return "theater"

    # 計算亮度 (0..255)
    l35 = strip_35.mean(axis=1)
    l55 = strip_55.mean(axis=1)
    l80 = strip_80.mean(axis=1)

    # 檢查畫面是否為純黑轉場（避免在暗畫面誤切換）
    mid_slice = slice(int(w * 0.20), int(w * 0.58))
    if float(np.std(l35[mid_slice])) < 4.0 and float(np.mean(l35[mid_slice])) < 14.0:
        if float(np.std(l55[mid_slice])) < 4.0 and float(np.mean(l55[mid_slice])) < 14.0:
            return None

    # 區域切分：左緣 3%~12%、右緣 88%~97%、中段影片 22%~58%、右側聊天室 76%~96%
    left_s = slice(int(w * 0.03), int(w * 0.12))
    right_s = slice(int(w * 0.88), int(w * 0.97))
    chat_s = slice(int(w * 0.76), int(w * 0.96))

    # 特徵 1：劇院模式左右黑邊對稱（例如 16:9 影片在寬螢幕劇院模式，左右兩側都是極暗純黑條）
    left_dark = float(np.mean(l35[left_s])) < 12.0 and float(np.std(l35[left_s])) < 8.0 and float(np.mean(l55[left_s])) < 12.0
    right_dark = float(np.mean(l35[right_s])) < 12.0 and float(np.std(l35[right_s])) < 8.0 and float(np.mean(l55[right_s])) < 12.0
    if left_dark and right_dark:
        return "theater"

    # 特徵 2：一般模式左側 3%~12% 已經是彩色影片，而右側 76%~96% 是較單一底色的聊天室面板
    left_active = (float(np.std(l35[left_s])) > 10.0 or float(np.mean(l35[left_s])) > 35.0) and (
        float(np.std(l55[left_s])) > 10.0 or float(np.mean(l55[left_s])) > 35.0
    )
    # 計算右側聊天室區域中，與該區中位數亮度差距 < 12 的「底色像素比例」
    chat_35 = l35[chat_s]
    chat_55 = l55[chat_s]
    chat_bg_ratio = 0.5 * (
        float(np.mean(np.abs(chat_35 - np.median(chat_35)) < 12.0))
        + float(np.mean(np.abs(chat_55 - np.median(chat_55)) < 12.0))
    )

    # 特徵 3：高度 80% 處是否還在影片區（劇院模式還在影片內；一般模式多已進入下方標題暗底區）
    l80_mid = l80[mid_slice]
    y80_is_video = float(np.std(l80_mid)) > 14.0 or float(np.mean(l80_mid)) > 40.0

    # 綜合判斷
    if left_active and chat_bg_ratio >= 0.55 and not y80_is_video:
        return "standard"
    if left_active and chat_bg_ratio >= 0.65 and float(np.median(chat_35)) < 35.0 and float(np.mean(l35[left_s])) > 45.0:
        return "standard"
    if y80_is_video and chat_bg_ratio < 0.50:
        return "theater"
    # 若 80% 處不是影片（上方影片較小、下方已是標題列），偏向一般模式
    if not y80_is_video and left_active:
        return "standard"
    return "theater"


def detect_chrome_layout_mode(win: TrackedWindowInfo, dpr: float = 1.0) -> str | None:
    """
    極輕量擷取 Chrome 視窗內 3 條 1px 水平線 (<0.5ms)，自動偵測一般模式（左影片+右聊天室）或劇院模式。
    """
    if win.is_fullscreen:
        return "theater"
    w_left = int(win.left / dpr)
    w_top = int(win.top / dpr)
    w_width = int(win.width / dpr)
    w_height = int(win.height / dpr)
    if w_width < 1020 or w_height < 400:
        return "theater"

    try:
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QGuiApplication, QImage

        screen = QGuiApplication.screenAt(QPoint(w_left + w_width // 2, w_top + w_height // 2))
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return None

        strips: list[np.ndarray] = []
        for ratio in (0.35, 0.55, 0.80):
            y = w_top + int(w_height * ratio)
            pix = screen.grabWindow(0, w_left, y, w_width, 1)
            if pix.isNull():
                return None
            img = pix.toImage().convertToFormat(QImage.Format.Format_RGB888)
            ptr = img.constBits()
            arr = np.frombuffer(ptr, dtype=np.uint8, count=img.width() * 3).reshape(img.width(), 3)
            # 降採樣至 ~200 點加速計算
            step = max(1, arr.shape[0] // 200)
            strips.append(arr[::step].astype(np.float32))

        return classify_layout_from_strips(strips[0], strips[1], strips[2])
    except Exception:
        return None
