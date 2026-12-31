"""通用視窗追蹤器：自動追蹤所有主流瀏覽器（Chrome/Edge/Firefox/Brave 等）與獨立影片播放器（VLC/PotPlayer/MPC/mpv 等），或指定任意視窗。"""
from __future__ import annotations

import ctypes
import os
import re
from ctypes import byref as _by, wintypes as w
from dataclasses import dataclass
import numpy as np

_u, _k, _buf = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.create_unicode_buffer
_k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
_k.OpenProcess.restype = w.HANDLE
_k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
_k.QueryFullProcessImageNameW.restype = w.BOOL
_k.CloseHandle.argtypes = [w.HANDLE]
_k.CloseHandle.restype = w.BOOL
_NOTIF = re.compile(r"^\(\d+\)\s*")
_SUFFIX = re.compile(
    r"\s*[-–—]\s*(YouTube|Twitch|Bilibili|哔哩哔哩|Google Chrome|Microsoft​? Edge|Mozilla Firefox|Brave|Opera|Vivaldi|Arc|VLC media player|PotPlayer|MPC-HC|MPC-BE)\s*$",
    re.I,
)
_NON_VID = frozenset(
    "|youtube|twitch|youtube music|首頁|home|subscriptions|訂閱內容|shorts|browse|目錄|following|追隨中|"
    "history|觀看紀錄|watch later|稍後觀看|library|媒體庫|explore|探索|new tab|新分頁|settings|設定".split("|")
)

_BROWSER_EXES = frozenset({
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe",
    "opera.exe", "vivaldi.exe", "arc.exe", "floorp.exe", "waterfox.exe",
})

_PLAYER_EXES = frozenset({
    "vlc.exe", "potplayermini64.exe", "potplayermini.exe", "potplayer64.exe", "potplayer.exe",
    "mpc-hc64.exe", "mpc-hc.exe", "mpc-be64.exe", "mpc-be.exe",
    "mpv.exe", "mpvnet.exe", "kmplayer.exe", "kmplayer64.exe", "gom.exe",
    "kodi.exe", "video.ui.exe", "microsoft.media.player.exe", "smplayer.exe",
    "bilibili.exe", "jellyfinmediaplayer.exe", "plex.exe", "plex htpc.exe", "wmplayer.exe",
})

_VIDEO_SITES = (
    "youtube", "twitch", "bilibili", "哔哩哔哩", "niconico", "ニコニコ", "twitcasting",
    "abema", "kick", "vimeo", "netflix", "disney+", "動畫瘋", "bahamut", "showroom",
    "fc2", "holodex", "dailymotion", "tiktok", "prime video", "crunchyroll", "hulu",
)

_SKIP_EXES = frozenset({
    "explorer.exe", "applicationframehost.exe", "shellexperiencehost.exe",
    "searchhost.exe", "startmenuexperiencehost.exe", "textinputhost.exe", "dwm.exe",
})


class RECT(ctypes.Structure):
    _fields_ = [(k, w.LONG) for k in ("left", "top", "right", "bottom")]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", w.DWORD)]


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
    process_name: str = ""
    is_youtube: bool = False

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)


def clean_stream_title(raw_title: str) -> str:
    t = _NOTIF.sub("", raw_title.strip())
    for _ in range(3):
        if (nt := _SUFFIX.sub("", t).strip()) == t:
            break
        t = nt
    return t


def _pid(h: int) -> int:
    p = w.DWORD(0)
    _u.GetWindowThreadProcessId(h, _by(p))
    return int(p.value)


def _exe_name(pid: int) -> str:
    if pid <= 0:
        return ""
    h = _k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        sz = w.DWORD(512)
        buf = _buf(512)
        if _k.QueryFullProcessImageNameW(h, 0, buf, _by(sz)):
            return os.path.basename(buf.value).lower()
    except Exception:
        pass
    finally:
        _k.CloseHandle(h)
    return ""


def _is_video_browser_title(t: str) -> bool:
    lo = t.lower()
    if not any(site in lo for site in _VIDEO_SITES):
        return False
    c = clean_stream_title(t).lower()
    return c not in _NON_VID and not c.startswith("search ") and not c.endswith((" - search", " - 搜尋"))


def _is_media_window(info: TrackedWindowInfo) -> bool:
    if info.process_name in _PLAYER_EXES:
        return True
    if info.process_name in _BROWSER_EXES:
        return _is_video_browser_title(info.title)
    return False


def _inspect_any(h: int, allow_all: bool = False) -> TrackedWindowInfo | None:
    if not h or not _u.IsWindowVisible(h) or _u.IsIconic(h):
        return None
    n = _u.GetWindowTextLengthW(h)
    if n <= 0:
        return None
    pid = _pid(h)
    exe = _exe_name(pid)
    if not exe:
        cb = _buf(256)
        _u.GetClassNameW(h, cb, 256)
        if cb.value == "Chrome_WidgetWin_1":
            exe = "chrome.exe"
    if not exe or exe in _SKIP_EXES:
        return None
    if not allow_all and exe not in _BROWSER_EXES and exe not in _PLAYER_EXES:
        return None
    tb = _buf(n + 1)
    _u.GetWindowTextW(h, tb, n + 1)
    r = RECT()
    if not _u.GetWindowRect(h, _by(r)):
        return None
    l, t, ri, b = r.left, r.top, r.right, r.bottom
    if ri - l < 200 or b - t < 150:
        return None
    hm = _u.MonitorFromWindow(h, 2)
    mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    fs = False
    if hm and _u.GetMonitorInfoW(hm, _by(mi)):
        m = mi.rcMonitor
        fs = l <= m.left + 8 and t <= m.top + 8 and ri >= m.right - 8 and b >= m.bottom - 8
    title = tb.value
    is_yt = exe in _BROWSER_EXES and "youtube" in title.lower()
    return TrackedWindowInfo(h, pid, title, l, t, ri, b, fs, exe, is_yt)


def _enum_windows(allow_all: bool = False) -> list[TrackedWindowInfo]:
    cs: list[TrackedWindowInfo] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def cb(h, _):
        if x := _inspect_any(h, allow_all=allow_all):
            cs.append(x)
        return True

    _u.EnumWindows(cb, 0)
    return cs


def list_active_video_windows(own_pid: int = 0) -> list[TrackedWindowInfo]:
    """列出目前開啟的可追蹤視窗（依：影片播放器/播片瀏覽器 > 其他瀏覽器 > 其他一般應用程式 排序，同程式去重）。"""
    all_w = [x for x in _enum_windows(allow_all=True) if x.pid != own_pid]
    seen: set[str] = set()
    ranked = sorted(
        all_w,
        key=lambda x: (
            0 if _is_media_window(x) else (1 if x.process_name in _BROWSER_EXES else 2),
            x.process_name,
        ),
    )
    out: list[TrackedWindowInfo] = []
    for x in ranked:
        if x.process_name not in seen:
            seen.add(x.process_name)
            out.append(x)
    return out


def find_target_media_window(target_process: str = "auto") -> TrackedWindowInfo | None:
    tp = (target_process or "auto").strip().lower()
    fg = _u.GetForegroundWindow()
    if tp != "auto":
        if fg:
            fi = _inspect_any(fg, allow_all=True)
            if fi and fi.process_name == tp:
                return fi
        for c in _enum_windows(allow_all=True):
            if c.process_name == tp:
                return c
        return None

    fi = _inspect_any(fg, allow_all=False) if fg else None
    if fi and _is_media_window(fi):
        return fi
    cs = _enum_windows(allow_all=False)
    return next((c for c in cs if _is_media_window(c)), fi or (cs[0] if cs else None))


def is_watching_media_foreground(own_pid: int, target_process: str = "auto") -> bool:
    if not (fg := _u.GetForegroundWindow()):
        return False
    if _pid(fg) == own_pid:
        return True
    tp = (target_process or "auto").strip().lower()
    if tp != "auto":
        fi = _inspect_any(fg, allow_all=True)
        return bool(fi and fi.process_name == tp)
    fi = _inspect_any(fg, allow_all=False)
    return bool(fi and _is_media_window(fi))


# Backward-compatible aliases
find_target_chrome_window = find_target_media_window
is_watching_stream_foreground = is_watching_media_foreground


def classify_layout_from_strips(strip_35, strip_55, strip_80):
    n = strip_35.shape[0]
    if n < 100:
        return "theater"
    l35, l55, l80 = strip_35.mean(1), strip_55.mean(1), strip_80.mean(1)
    sl = lambda a, b: slice(int(n * a), int(n * b))
    mid, ls, rs, cs = sl(0.2, 0.58), sl(0.03, 0.12), sl(0.88, 0.97), sl(0.76, 0.96)
    if all(l[mid].std() < 4 and l[mid].mean() < 14 for l in (l35, l55)):
        return None
    dk = lambda s: l35[s].mean() < 12 and l35[s].std() < 8 and l55[s].mean() < 12
    if dk(ls) and dk(rs):
        return "theater"
    la = all(l[ls].std() > 10 or l[ls].mean() > 35 for l in (l35, l55))
    c35, c55, med = l35[cs], l55[cs], np.median
    bg = 0.5 * sum(float((np.abs(c - med(c)) < 12).mean()) for c in (c35, c55))
    y80 = l80[mid].std() > 14 or l80[mid].mean() > 40
    if la and ((bg >= 0.55 and not y80) or (bg >= 0.65 and med(c35) < 35 and l35[ls].mean() > 45)):
        return "standard"
    if y80 and bg < 0.5:
        return "theater"
    return "standard" if not y80 and la else "theater"


def detect_chrome_layout_mode(win: TrackedWindowInfo, dpr: float = 1.0):
    if win.is_fullscreen or not win.is_youtube:
        return "theater"
    wl, wt, ww, wh = (int(v / dpr) for v in (win.left, win.top, win.width, win.height))
    if ww < 1020 or wh < 400:
        return "theater"
    try:
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QGuiApplication as GA, QImage

        if not (scr := GA.screenAt(QPoint(wl + ww // 2, wt + wh // 2)) or GA.primaryScreen()):
            return None
        st = []
        for r in (0.35, 0.55, 0.8):
            if (pix := scr.grabWindow(0, wl, wt + int(wh * r), ww, 1)).isNull():
                return None
            im = pix.toImage().convertToFormat(QImage.Format.Format_RGB888)
            a = np.frombuffer(im.constBits(), np.uint8, im.width() * 3).reshape(im.width(), 3)
            st.append(a[:: max(1, a.shape[0] // 200)].astype(np.float32))
        return classify_layout_from_strips(*st)
    except Exception:
        return None
