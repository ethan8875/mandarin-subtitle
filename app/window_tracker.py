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
    is_twitch: bool = False

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)


@dataclass
class VideoRect:
    """影片畫面在視窗內的邏輯像素邊界框（相對於視窗左上角）。"""
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    @property
    def center_x(self) -> int:
        return (self.left + self.right) // 2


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
    lo_title = title.lower()
    is_yt = exe in _BROWSER_EXES and "youtube" in lo_title
    is_tw = exe in _BROWSER_EXES and "twitch" in lo_title
    return TrackedWindowInfo(h, pid, title, l, t, ri, b, fs, exe, is_yt, is_tw)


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
        if not fi or fi.process_name != tp:
            return False
        return _is_video_browser_title(fi.title) if fi.process_name in _BROWSER_EXES else True
    fi = _inspect_any(fg, allow_all=False)
    return bool(fi and _is_media_window(fi))


# Backward-compatible aliases
find_target_chrome_window = find_target_media_window
is_watching_stream_foreground = is_watching_media_foreground


def _max3(a: np.ndarray) -> np.ndarray:
    return np.maximum(np.maximum(a[:, :, 0], a[:, :, 1]), a[:, :, 2])


def _min3(a: np.ndarray) -> np.ndarray:
    return np.minimum(np.minimum(a[:, :, 0], a[:, :, 1]), a[:, :, 2])


def _is_ui_bg_color(c: np.ndarray) -> bool:
    c_sat = float(c.max() - c.min())
    c_lum = float(0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2])
    return c_sat < 15.0 and ((9.0 <= c_lum <= 58.0) or (c_lum >= 210.0))


def detect_video_rect_from_image(
    rgb: np.ndarray,
    is_youtube: bool = True,
    is_twitch: bool = False,
) -> VideoRect | None:
    """純 NumPy 快速偵測 YouTube／Twitch 視窗畫面中的影片 2D 邊界框。

    輸入可為任意解析度 RGB 影像 (H, W, 3)，內部自動等比降採樣至寬 ~384px 執行（< 3ms），
    回傳相對於輸入影像座標系的 VideoRect；若為純黑轉場或無法辨識則回傳 None。
    """
    if rgb is None or rgb.ndim != 3 or rgb.shape[2] < 3:
        return None
    H, W = rgb.shape[:2]
    if W < 160 or H < 80:
        return None

    s = max(1, W // 320)
    img_u8 = np.ascontiguousarray(rgb[::s, ::s, :3])
    h, w = img_u8.shape[:2]
    if w < 100 or h < 60:
        return None
    img = img_u8.astype(np.int16)

    # 純黑過場快速防護（全畫面或核心影片區皆無訊號）
    g_sub = img[::2, ::2]
    if float(g_sub.mean()) < 12.0 and float(g_sub.std()) < 4.0:
        return None
    core0 = img[int(h * 0.28):int(h * 0.55):2, int(w * 0.22):int(w * 0.65):2]
    if core0.size > 0 and float(core0.mean()) < 12.0 and float(core0.std()) < 4.0:
        return None

    sat = _max3(img_u8) - _min3(img_u8)
    lum = ((77 * img[:, :, 0] + 150 * img[:, :, 1] + 29 * img[:, :, 2]) >> 8).astype(np.int16)

    # --- Step A: 找影片上緣 top（掃描 5% ~ 28%，避開瀏覽器分頁/書籤/網站導覽列） ---
    xm1, xm2 = int(w * 0.22), int(w * 0.65)
    y_min = max(2, int(h * 0.05))
    y_max = min(h - 10, int(h * 0.28))
    y_end = min(h - 2, int(h * 0.45))

    mid_rgb = img[:y_end, xm1:xm2, :]
    mid_sat = sat[:y_end, xm1:xm2]
    row_med = np.median(mid_rgb[:, ::2, :], axis=1).astype(np.int16)
    row_med_sat = row_med.max(axis=1) - row_med.min(axis=1)
    row_med_lum = (77 * row_med[:, 0] + 150 * row_med[:, 1] + 29 * row_med[:, 2]) >> 8
    row_bg_frac = (_max3(np.abs(mid_rgb - row_med[:, None, :])) <= 14).mean(axis=1)
    row_achrom = (mid_sat < 18).mean(axis=1)
    row_flat_dx = (_max3(np.abs(mid_rgb[:, 1:, :] - mid_rgb[:, :-1, :])) <= 4).mean(axis=1)

    row_is_ui = (
        (row_med_sat < 16)
        & (row_achrom >= 0.78)
        & (
            (((row_med_lum <= 65) | (row_med_lum >= 200)) & ((row_bg_frac >= 0.58) | (row_flat_dx >= 0.88)))
            | (row_bg_frac >= 0.85)
        )
    )
    dy_mid = np.zeros(y_end, dtype=np.float32)
    dy_mid[1:] = np.abs(mid_rgb[1:] - mid_rgb[:-1]).mean(axis=(1, 2))

    ui_f = row_is_ui.astype(np.float32)
    cs_ui = np.concatenate([[0.0], np.cumsum(ui_f)])
    ys_a = np.arange(y_min, y_max + 1)
    scores_a = (cs_ui[ys_a] - cs_ui[y_min]) + ((y_end - ys_a) - (cs_ui[y_end] - cs_ui[ys_a]))
    best_a = int(np.argmax(scores_a))
    top = int(ys_a[best_a])
    r0, r1 = max(y_min, top - 2), min(y_max, top + 2)
    if r1 > r0 and float(dy_mid[r0:r1 + 1].max()) > 6.0:
        cand_y = r0 + int(np.argmax(dy_mid[r0:r1 + 1]))
        if scores_a[cand_y - y_min] >= scores_a[best_a] - 1.5:
            top = cand_y

    # --- Step B: 找影片左右邊界 left / right（只掃描 top+5% ~ top+40%，避開下方懸浮字幕） ---
    y1 = min(h - 12, top + max(2, int(h * 0.05)))
    y2 = min(h - 2, top + int(h * 0.40))
    if y2 - y1 < 12:
        y2 = min(h - 1, y1 + 12)
    band = img[y1:y2, :, :]
    band_sat = sat[y1:y2, :]
    band_lum = lum[y1:y2, :]
    col_achrom = (band_sat < 18).mean(axis=0)
    col_vstd = band_lum.std(axis=0)
    dx_col = np.zeros(w, dtype=np.float32)
    dx_col[1:] = np.abs(band[:, 1:, :] - band[:, :-1, :]).mean(axis=(0, 2))

    # B1. 右側聊天室／推薦欄偵測
    right = w
    rs1 = int(w * 0.84)
    rs2 = max(rs1 + 4, int(w * 0.985))
    r_bg = np.median(band[::2, rs1:rs2:2, :].reshape(-1, 3), axis=0).astype(np.int16)
    if _is_ui_bg_color(r_bg):
        r_lum = float((77 * int(r_bg[0]) + 150 * int(r_bg[1]) + 29 * int(r_bg[2])) >> 8)
        r_tol = 10 if r_lum < 32.0 else 18
        r_match = (_max3(np.abs(band - r_bg[None, None, :])) <= r_tol).mean(axis=0)
        if float(r_match[rs1:rs2].mean()) >= 0.48 and float(col_achrom[rs1:rs2].mean()) >= 0.68:
            x_lo, x_hi = int(w * 0.52), int(w * 0.92)
            r_ui = (r_match >= 0.50).astype(np.float32)
            cs_r = np.concatenate([[0.0], np.cumsum(r_ui)])
            xs_r = np.arange(x_lo, x_hi + 1)
            cp_r = ((xs_r - x_lo) - (cs_r[xs_r] - cs_r[x_lo])) + (cs_r[rs2] - cs_r[xs_r])
            x_cp = int(xs_r[int(np.argmax(cp_r))])

            gut_x = None
            gut_min_w = max(2, int(w * 0.006))
            is_gut = (r_match >= 0.90) & (col_vstd < 5.0)
            g_lo = max(x_lo, x_cp - (int(w * 0.06) if is_twitch else int(w * 0.22)))
            g_hi = min(x_hi, x_cp + 3)
            run = 0
            for x in range(g_lo, g_hi + 1):
                if is_gut[x]:
                    run += 1
                    if run >= gut_min_w:
                        cand = x - run + 1
                        if cand > x_lo + 2 and float(r_match[max(x_lo, cand - 6):cand].mean()) < 0.65:
                            if float(r_match[cand:rs2].mean()) >= 0.40:
                                if not is_twitch and cand < x_cp - 6:
                                    thumb_blk = band[:, cand + run:x_cp, :]
                                    if thumb_blk.shape[1] >= 4:
                                        row_bg_t = (_max3(np.abs(thumb_blk - r_bg[None, None, :])) <= r_tol).mean(axis=1)
                                        if float((row_bg_t >= 0.80).mean()) < 0.06:
                                            continue
                                gut_x = cand
                                break
                else:
                    run = 0

            right = gut_x if gut_x is not None else x_cp
            if right > x_lo + 2 and dx_col[right - 1] > 10.0 and dx_col[right] > 6.0 and r_match[right - 1] < 0.5:
                right -= 1

    # B2. 左側留白／側邊欄偵測（YouTube 邊距與 1440p 居中留白、Twitch 50px / 240px 左欄）
    left = 0
    ls_w = max(2, int(w * 0.008))
    l_bg = np.median(band[::2, :ls_w, :].reshape(-1, 3), axis=0).astype(np.int16)
    if _is_ui_bg_color(l_bg):
        l_lum = float((77 * int(l_bg[0]) + 150 * int(l_bg[1]) + 29 * int(l_bg[2])) >> 8)
        l_tol = 10 if l_lum < 32.0 else 18
        l_match = (_max3(np.abs(band - l_bg[None, None, :])) <= l_tol).mean(axis=0)
        if float(l_match[:ls_w].mean()) >= 0.72:
            x_lmax = min(right - int(w * 0.40), int(w * 0.30))
            if x_lmax > ls_w:
                pure_end = 0
                while pure_end < x_lmax and l_match[pure_end] >= 0.85 and col_vstd[pure_end] < 6.0:
                    pure_end += 1

                x_end_l = min(right, int(w * 0.48))
                l_ui = (l_match >= 0.48).astype(np.float32)
                cs_l = np.concatenate([[0.0], np.cumsum(l_ui)])
                xs_l = np.arange(0, x_lmax + 1)
                cp_l = cs_l[xs_l] + ((x_end_l - xs_l) - (cs_l[x_end_l] - cs_l[xs_l]))
                l_cp = int(xs_l[int(np.argmax(cp_l))])

                coll_end = pure_end
                if is_twitch and pure_end < int(w * 0.06):
                    c_hi = min(x_lmax, int(w * 0.065))
                    for x in range(c_hi, max(pure_end, int(w * 0.015)), -1):
                        if l_match[x - 1] >= 0.82 and col_vstd[x - 1] < 8.0 and float(l_match[:x].mean()) >= 0.38:
                            if x + 4 < right and float(l_match[x:x + 6].mean()) < 0.50:
                                coll_end = x
                                break

                cand_l = max(pure_end, coll_end)
                if l_cp > cand_l and float(l_match[:l_cp].mean()) >= 0.50:
                    if l_cp + 4 < right and float(l_match[l_cp:min(right, l_cp + 8)].mean()) < 0.55:
                        cand_l = l_cp
                left = cand_l

    vw = right - left
    if vw < int(w * 0.35):
        return None
    vh16 = int(round(vw * 9.0 / 16.0))

    # 確認偵測到的影片核心區非純黑過場
    cx1, cx2 = left + max(2, int(vw * 0.12)), right - max(2, int(vw * 0.12))
    cy1, cy2 = y1, min(h - 2, max(y2, top + int(vh16 * 0.70)))
    vcore = img[cy1:cy2:2, cx1:cx2:2, :]
    if vcore.size > 0 and float(vcore.mean()) < 12.0 and float(vcore.std()) < 4.0:
        return None

    # --- Step C: 找影片下緣 bottom（實測底緣 + 16:9 比例與信箱校正） ---
    x_pad = max(2, int(vw * 0.08))
    xv1, xv2 = left + x_pad, right - x_pad
    y_bot_min = max(top + max(10, int(h * 0.25)), min(top + int(vw * 0.45), int(h * 0.62)))
    y_bot_max = min(h, top + int(vw * 0.68))

    bot_h = max(3, int(h * 0.035))
    b_patch = img[h - bot_h:h, xv1:xv2, :]
    b_bg = np.median(b_patch[:, ::2, :].reshape(-1, 3), axis=0).astype(np.int16)
    b_lum = float((77 * int(b_bg[0]) + 150 * int(b_bg[1]) + 29 * int(b_bg[2])) >> 8)
    b_sat = float(int(b_bg.max()) - int(b_bg.min()))
    b_patch_flat = float((_max3(np.abs(b_patch - b_bg[None, None, :])) <= 12).mean())

    bottom: int | None = None
    # Case B1: 下方為網站資訊／標題區純色背景
    if _is_ui_bg_color(b_bg) and b_patch_flat >= 0.55 and y_bot_min < h - 3:
        b_tol = 9 if b_lum < 32.0 else 16
        vid_slice = img[y_bot_min:h, xv1:xv2, :]
        b_match = (_max3(np.abs(vid_slice - b_bg[None, None, :])) <= b_tol).mean(axis=1)
        b_achrom = (sat[y_bot_min:h, xv1:xv2] < 18).mean(axis=1)
        is_bot_ui = (((b_match >= 0.58) & (b_achrom >= 0.75)) | (b_match >= 0.85)).astype(np.float32)
        cs_b = np.concatenate([[0.0], np.cumsum(is_bot_ui)])
        n_rows = h - y_bot_min
        ys_b = np.arange(0, n_rows - 2)
        if ys_b.size > 0:
            vid_above = ys_b - cs_b[ys_b]
            ui_below = cs_b[n_rows] - cs_b[ys_b]
            sc_b = vid_above + ui_below
            best_i = int(np.argmax(sc_b))
            cand_b = y_bot_min + int(ys_b[best_i])
            if float(is_bot_ui[best_i:].mean()) >= 0.65 and cand_b <= y_bot_max + max(4, int(h * 0.05)):
                dy_v = np.zeros(n_rows, dtype=np.float32)
                dy_v[1:] = np.abs(vid_slice[1:] - vid_slice[:-1]).mean(axis=(1, 2))
                r0, r1 = max(0, best_i - 2), min(n_rows - 1, best_i + 2)
                if r1 > r0 and float(dy_v[r0:r1 + 1].max()) > 5.0:
                    ci = r0 + int(np.argmax(dy_v[r0:r1 + 1]))
                    ci_cl = min(ci, len(sc_b) - 1)
                    if sc_b[ci_cl] >= sc_b[best_i] - 1.5:
                        cand_b = y_bot_min + ci
                bottom = cand_b

    # Case B2: 下方為純黑 letterbox（如 Twitch 劇院模式垂直置中 16:9 影片）
    if bottom is None and b_lum < 7.0 and b_sat < 8.0 and b_patch_flat >= 0.90:
        min_b = max(y_bot_min, top + int(vw * 0.42))
        if h - 1 > min_b:
            bl_lum = lum[min_b:h, xv1:xv2]
            row_blk = (bl_lum.mean(axis=1) < 7.0) & ((bl_lum < 12).mean(axis=1) >= 0.95)
            non_blk = np.flatnonzero(~row_blk)
            if non_blk.size > 0:
                last_active = min_b + int(non_blk[-1])
                if min_b < last_active < h - 2:
                    bottom = last_active + 1

    # Case B3: 影片延伸至視窗底緣或鎖定 16:9 參考底緣
    if bottom is None:
        if top + vh16 >= h - max(3, int(h * 0.025)):
            bottom = h
        else:
            bottom = min(h - max(1, int(round(12.0 / s))), top + vh16)

    # 對稱純黑 pillarbox 修整（僅在左右對稱且符合 16:9 時修整，絕不因單側暗景偏移中心）
    vh = bottom - top
    if vh >= int(h * 0.25) and vw > int(vh * 16.0 / 9.0) + 6:
        vy1, vy2 = top + max(2, int(vh * 0.08)), bottom - max(2, int(vh * 0.08))
        max_p = min((vw - 10) // 2, (vw - int(vh * 16.0 / 9.0)) // 2 + max(4, int(w * 0.03)))
        if max_p >= 4:
            pl_sl = lum[vy1:vy2, left:left + max_p]
            pr_sl = lum[vy1:vy2, right - max_p:right]
            l_blk = (pl_sl.mean(axis=0) < 6.0) & ((pl_sl < 10).mean(axis=0) >= 0.95)
            r_blk = (pr_sl.mean(axis=0) < 6.0) & ((pr_sl < 10).mean(axis=0) >= 0.95)
            ln = np.flatnonzero(~l_blk)
            rn = np.flatnonzero(~r_blk[::-1])
            pl = int(ln[0]) if ln.size > 0 else max_p
            pr = int(rn[0]) if rn.size > 0 else max_p
            if pl >= 4 and pr >= 4 and abs(pl - pr) <= max(3, int(0.18 * max(pl, pr))):
                new_vw = (right - pr) - (left + pl)
                if new_vw >= int(w * 0.45) and abs(new_vw - vh * 16.0 / 9.0) <= 0.12 * vw:
                    left += pl
                    right -= pr

    if bottom - top < int(h * 0.22) or right - left < int(w * 0.35):
        return None

    return VideoRect(
        left=max(0, min(W - 1, int(round(left * s)))),
        top=max(0, min(H - 1, int(round(top * s)))),
        right=max(1, min(W, int(round(right * s)))),
        bottom=max(1, min(H, int(round(bottom * s)))),
    )


def detect_video_rect(win: TrackedWindowInfo, dpr: float = 1.0) -> VideoRect | None:
    """抓取 YouTube／Twitch 視窗並偵測影片 2D 邏輯像素邊界框（修正多螢幕 grabWindow 座標偏移）。"""
    if win.is_fullscreen or not (win.is_youtube or win.is_twitch):
        return None
    d = dpr if dpr and dpr > 0 else 1.0
    wl, wt, ww, wh = (int(v / d) for v in (win.left, win.top, win.width, win.height))
    if ww < 640 or wh < 360:
        return None
    try:
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtGui import QGuiApplication as GA, QImage

        if not (scr := GA.screenAt(QPoint(wl + ww // 2, wt + wh // 2)) or GA.primaryScreen()):
            return None
        sg = scr.geometry()
        rx, ry = wl - sg.x(), wt - sg.y()
        if (pix := scr.grabWindow(0, rx, ry, ww, wh)).isNull():
            return None
        im = pix.toImage()
        if im.width() > 360:
            im = im.scaledToWidth(360, Qt.TransformationMode.FastTransformation)
        im = im.convertToFormat(QImage.Format.Format_RGB888)
        iw, ih, bpl = im.width(), im.height(), im.bytesPerLine()
        if iw < 160 or ih < 80:
            return None
        buf = np.frombuffer(im.constBits(), np.uint8, ih * bpl).reshape(ih, bpl)
        rgb = buf[:, : iw * 3].reshape(ih, iw, 3)
        vr = detect_video_rect_from_image(rgb, is_youtube=win.is_youtube, is_twitch=win.is_twitch)
        if vr is None:
            return None
        sx, sy = ww / float(iw), wh / float(ih)
        return VideoRect(
            left=max(0, min(ww - 1, int(round(vr.left * sx)))),
            top=max(0, min(wh - 1, int(round(vr.top * sy)))),
            right=max(1, min(ww, int(round(vr.right * sx)))),
            bottom=max(1, min(wh, int(round(vr.bottom * sy)))),
        )
    except Exception:
        return None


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
        sg = scr.geometry()
        rx, ry = wl - sg.x(), wt - sg.y()
        st = []
        for r in (0.35, 0.55, 0.8):
            if (pix := scr.grabWindow(0, rx, ry + int(wh * r), ww, 1)).isNull():
                return None
            im = pix.toImage().convertToFormat(QImage.Format.Format_RGB888)
            a = np.frombuffer(im.constBits(), np.uint8, im.width() * 3).reshape(im.width(), 3)
            st.append(a[:: max(1, a.shape[0] // 200)].astype(np.float32))
        return classify_layout_from_strips(*st)
    except Exception:
        return None
