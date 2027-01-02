"""Task N11 驗收測試：8 種 YouTube／Twitch 合成版面 2D 邊界框偵測 + OverlayWindow._rnd() 0px 防跑位測試。"""
from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass
from unittest.mock import patch

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.config import AppConfig
from app.window_tracker import TrackedWindowInfo, VideoRect, detect_video_rect_from_image


def _fill_video_scene(canvas: np.ndarray, x1: int, y1: int, x2: int, y2: int, seed: int = 42, draw_sub: bool = True) -> None:
    """在指定矩形內繪製擬真直播畫面（色彩漸層、角色剪影、介面元素、以及下方自家字幕模擬）。"""
    rng = np.random.default_rng(seed)
    h, w = y2 - y1, x2 - x1
    if h <= 0 or w <= 0:
        return
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    r = (45 + 140 * (1.0 - yy) + 35 * np.sin(xx * 6.0)).clip(0, 255)
    g = (60 + 95 * xx + 45 * np.cos(yy * 5.0)).clip(0, 255)
    b = (110 + 115 * yy + 30 * np.sin((xx + yy) * 4.0)).clip(0, 255)
    scene = np.stack([r, g, b], axis=2)
    # 加入動態塊與高對比物件（模擬 VTuber 人物與遊戲 HUD）
    scene[int(h * 0.15):int(h * 0.85), int(w * 0.35):int(w * 0.65)] = np.array([210, 165, 190], dtype=np.float32)
    scene[int(h * 0.20):int(h * 0.50), int(w * 0.08):int(w * 0.28)] = np.array([40, 180, 130], dtype=np.float32)
    scene[int(h * 0.55):int(h * 0.80), int(w * 0.72):int(w * 0.92)] = np.array([230, 120, 55], dtype=np.float32)
    noise = rng.normal(0, 8.0, size=scene.shape).astype(np.float32)
    scene = np.clip(scene + noise, 0, 255).astype(np.uint8)
    canvas[y1:y2, x1:x2] = scene
    # 模擬底部自家雙語字幕（白色粗字 + 描邊，確認不會干擾左右或下緣偵測）
    if draw_sub and h > 160 and w > 400:
        sy1, sy2 = y2 - 78, y2 - 18
        sx1, sx2 = x1 + int(w * 0.22), x1 + int(w * 0.78)
        canvas[sy1:sy1 + 18, sx1 + 40:sx2 - 40] = (235, 235, 230)
        canvas[sy2 - 26:sy2, sx1:sx2] = (255, 255, 255)


def _draw_chrome_top(canvas: np.ndarray, h_chrome: int, dark: bool = True, bookmarks: bool = True) -> None:
    W = canvas.shape[1]
    if dark:
        tab_c, addr_c, bm_c, text_c = (32, 33, 36), (53, 54, 58), (41, 42, 45), (170, 175, 180)
    else:
        tab_c, addr_c, bm_c, text_c = (222, 225, 230), (255, 255, 255), (241, 243, 244), (95, 99, 104)
    t_h = 36
    a_h = 44
    canvas[0:t_h, :] = tab_c
    canvas[t_h:t_h + a_h, :] = addr_c
    # 網址列膠囊
    canvas[t_h + 8:t_h + a_h - 8, 120:W - 160] = (32, 33, 36) if dark else (241, 243, 244)
    if bookmarks and h_chrome > t_h + a_h:
        canvas[t_h + a_h:h_chrome, :] = bm_c
        # 書籤列小字塊
        for bx in range(20, min(W - 80, 1200), 110):
            canvas[t_h + a_h + 10:h_chrome - 10, bx:bx + 56] = text_c


def _draw_yt_masthead(canvas: np.ndarray, y1: int, y2: int, dark: bool = True) -> None:
    W = canvas.shape[1]
    bg = (15, 15, 15) if dark else (255, 255, 255)
    sb_bg = (18, 18, 18) if dark else (248, 248, 248)
    sb_bd = (48, 48, 48) if dark else (204, 204, 204)
    canvas[y1:y2, :] = bg
    # 左側 YouTube 紅標
    canvas[y1 + 16:y2 - 16, 60:115] = (220, 30, 30)
    # 中央搜尋框
    sx1, sx2 = int(W * 0.30), int(W * 0.63)
    canvas[y1 + 10:y2 - 10, sx1:sx2] = sb_bd
    canvas[y1 + 12:y2 - 12, sx1 + 2:sx2 - 2] = sb_bg


def _draw_yt_recommendations(canvas: np.ndarray, x1: int, y1: int, x2: int, y2: int, dark: bool = True) -> None:
    bg = (15, 15, 15) if dark else (255, 255, 255)
    fg = (220, 220, 220) if dark else (30, 30, 30)
    sub = (140, 140, 140) if dark else (110, 110, 110)
    canvas[y1:y2, x1:x2] = bg
    tw, th, gap = 168, 94, 12
    rng = np.random.default_rng(7)
    y = y1 + 4
    while y + th < y2:
        # 推薦影片彩色縮圖
        tx2 = min(x2, x1 + tw)
        col = rng.integers(50, 220, size=(1, 1, 3), dtype=np.uint8)
        canvas[y:y + th, x1:tx2] = col
        canvas[y + 12:y + th - 12, x1 + 16:max(x1 + 20, tx2 - 16)] = rng.integers(30, 230, size=(1, 1, 3), dtype=np.uint8)
        # 右側文字標題
        if tx2 + 12 < x2 - 20:
            canvas[y + 8:y + 20, tx2 + 10:x2 - 20] = fg
            canvas[y + 28:y + 40, tx2 + 10:x2 - 55] = fg
            canvas[y + 50:y + 60, tx2 + 10:x2 - 90] = sub
        y += th + gap


def _draw_chat_panel(canvas: np.ndarray, x1: int, y1: int, x2: int, y2: int, bg, border, dark: bool = True) -> None:
    canvas[y1:y2, x1:x2] = bg
    canvas[y1:y2, x1:x1 + 2] = border
    # 聊天室標題列
    canvas[y1:y1 + 44, x1 + 2:x2] = bg
    canvas[y1 + 43:y1 + 45, x1 + 2:x2] = border
    txt_c = (205, 205, 210) if dark else (40, 40, 45)
    name_cols = [(145, 71, 255), (255, 110, 90), (50, 195, 140), (80, 170, 255)]
    y = y1 + 58
    idx = 0
    while y + 18 < y2 - 60:
        nc = name_cols[idx % len(name_cols)]
        canvas[y:y + 12, x1 + 16:x1 + 78] = nc
        msg_end = min(x2 - 18, x1 + 140 + (idx * 37) % 160)
        canvas[y:y + 12, x1 + 86:msg_end] = txt_c
        y += 28
        idx += 1


def _draw_bottom_info(canvas: np.ndarray, x1: int, y1: int, x2: int, y2: int, bg, dark: bool = True) -> None:
    canvas[y1:y2, x1:x2] = bg
    fg = (235, 235, 235) if dark else (20, 20, 20)
    sub = (145, 145, 145) if dark else (105, 105, 105)
    if y1 + 36 < y2:
        canvas[y1 + 16:y1 + 36, x1 + 12:min(x2 - 40, x1 + 560)] = fg
    if y1 + 78 < y2:
        canvas[y1 + 48:y1 + 84, x1 + 12:x1 + 48] = (200, 90, 120)
        canvas[y1 + 52:y1 + 66, x1 + 60:min(x2 - 40, x1 + 260)] = fg
        canvas[y1 + 70:y1 + 82, x1 + 60:min(x2 - 40, x1 + 200)] = sub


def _draw_twitch_left_sidebar(canvas: np.ndarray, width: int, y1: int, y2: int, dark: bool = True) -> None:
    bg = (31, 31, 35) if dark else (239, 239, 241)
    fg = (220, 220, 225) if dark else (30, 30, 35)
    canvas[y1:y2, 0:width] = bg
    avatar_cols = [(220, 80, 100), (80, 160, 230), (140, 210, 90), (235, 180, 60), (180, 100, 230)]
    y = y1 + 16
    idx = 0
    while y + 32 < y2 - 20:
        canvas[y:y + 30, 10:40] = avatar_cols[idx % len(avatar_cols)]
        if width >= 180:
            canvas[y + 4:y + 15, 50:155] = fg
            canvas[y + 19:y + 27, 50:125] = (145, 145, 155)
            canvas[y + 10:y + 18, width - 48:width - 40] = (235, 4, 0)
            canvas[y + 10:y + 18, width - 34:width - 12] = fg
        y += 44
        idx += 1


def build_test_cases():
    cases = []

    # 1. YouTube 一般模式（深色主題、1920x1080、有書籤列）
    c1 = np.full((1080, 1920, 3), (15, 15, 15), dtype=np.uint8)
    _draw_chrome_top(c1, 112, dark=True, bookmarks=True)
    _draw_yt_masthead(c1, 112, 168, dark=True)
    _fill_video_scene(c1, 24, 192, 1464, 1002, seed=1)
    _draw_yt_recommendations(c1, 1488, 192, 1896, 1080, dark=True)
    _draw_bottom_info(c1, 24, 1002, 1464, 1080, (15, 15, 15), dark=True)
    cases.append(("1. YT Standard Dark 1080p + Bookmarks", c1, True, False, (744, 1002)))

    # 2. YouTube 一般模式（淺色主題、2560x1440 居中容器）
    c2 = np.full((1440, 2560, 3), (255, 255, 255), dtype=np.uint8)
    _draw_chrome_top(c2, 112, dark=False, bookmarks=True)
    _draw_yt_masthead(c2, 112, 168, dark=False)
    _fill_video_scene(c2, 340, 192, 1780, 1002, seed=2)
    _draw_yt_recommendations(c2, 1804, 192, 2206, 1440, dark=False)
    _draw_bottom_info(c2, 340, 1002, 1780, 1440, (255, 255, 255), dark=False)
    cases.append(("2. YT Standard Light 1440p Centered", c2, True, False, (1060, 1002)))

    # 3. YouTube 劇院模式（無聊天室、1920x1080）
    c3 = np.full((1080, 1920, 3), (15, 15, 15), dtype=np.uint8)
    _draw_chrome_top(c3, 80, dark=True, bookmarks=False)
    _draw_yt_masthead(c3, 80, 136, dark=True)
    c3[136:886, 0:1920] = (0, 0, 0)  # theater container with pillarboxes
    _fill_video_scene(c3, 293, 136, 1627, 886, seed=3)
    _draw_bottom_info(c3, 24, 886, 1460, 1080, (15, 15, 15), dark=True)
    cases.append(("3. YT Theater No Chat 1080p", c3, True, False, (960, 886)))

    # 4. YouTube 劇院模式（右側開聊天室、1920x1080）
    c4 = np.full((1080, 1920, 3), (15, 15, 15), dtype=np.uint8)
    _draw_chrome_top(c4, 112, dark=True, bookmarks=True)
    _draw_yt_masthead(c4, 112, 168, dark=True)
    c4[168:918, 0:1520] = (0, 0, 0)
    _fill_video_scene(c4, 93, 168, 1427, 918, seed=4)
    _draw_chat_panel(c4, 1520, 168, 1920, 1080, (24, 24, 24), (48, 48, 48), dark=True)
    _draw_bottom_info(c4, 24, 918, 1520, 1080, (15, 15, 15), dark=True)
    cases.append(("4. YT Theater + Right Chat 1080p", c4, True, False, (760, 918)))

    # 5. Twitch 一般模式（左欄展開 240px + 右側聊天室 340px）
    c5 = np.full((1080, 1920, 3), (14, 14, 16), dtype=np.uint8)
    _draw_chrome_top(c5, 112, dark=True, bookmarks=True)
    c5[112:162, :] = (24, 24, 27)  # Twitch top navbar
    c5[124:150, 700:1120] = (38, 38, 44)  # search bar
    _draw_twitch_left_sidebar(c5, 240, 162, 1080, dark=True)
    _fill_video_scene(c5, 240, 162, 1580, 916, seed=5)
    _draw_chat_panel(c5, 1580, 162, 1920, 1080, (24, 24, 27), (47, 47, 53), dark=True)
    _draw_bottom_info(c5, 240, 916, 1580, 1080, (14, 14, 16), dark=True)
    cases.append(("5. Twitch Standard Left=240 + Chat=340", c5, False, True, (910, 916)))

    # 6. Twitch 一般模式（左欄收合 50px + 右側聊天室 340px）
    c6 = np.full((1080, 1920, 3), (14, 14, 16), dtype=np.uint8)
    _draw_chrome_top(c6, 112, dark=True, bookmarks=True)
    c6[112:162, :] = (24, 24, 27)
    c6[124:150, 700:1120] = (38, 38, 44)
    _draw_twitch_left_sidebar(c6, 50, 162, 1080, dark=True)
    _fill_video_scene(c6, 50, 162, 1580, 972, seed=6)
    _draw_chat_panel(c6, 1580, 162, 1920, 1080, (24, 24, 27), (47, 47, 53), dark=True)
    _draw_bottom_info(c6, 50, 972, 1580, 1080, (14, 14, 16), dark=True)
    cases.append(("6. Twitch Standard Left=50 + Chat=340", c6, False, True, (815, 972)))

    # 7. Twitch 劇院模式（無左欄 + 右側聊天室 340px，上下黑邊置中 16:9）
    c7 = np.full((1080, 1920, 3), (0, 0, 0), dtype=np.uint8)
    _draw_chrome_top(c7, 112, dark=True, bookmarks=True)
    _fill_video_scene(c7, 0, 152, 1580, 1041, seed=7)
    _draw_chat_panel(c7, 1580, 112, 1920, 1080, (24, 24, 27), (47, 47, 53), dark=True)
    cases.append(("7. Twitch Theater No Left + Chat=340", c7, False, True, (790, 1041)))

    # 8a. 純黑過場畫面（全黑）
    c8a = np.zeros((1080, 1920, 3), dtype=np.uint8)
    cases.append(("8a. Pure Black Transition (Full)", c8a, True, False, None))

    # 8b. 純黑過場畫面（瀏覽器介面與右側欄仍在，但影片播放區純黑轉場）
    c8b = c1.copy()
    c8b[192:1002, 24:1464] = (2, 2, 2)
    cases.append(("8b. Pure Black Transition (In-Player)", c8b, True, False, None))

    # 9. Extra: 暗景遊戲畫面（YouTube 一般模式深色主題）
    c9 = c1.copy()
    rng9 = np.random.default_rng(99)
    dark_scene = np.clip(rng9.normal(38, 14, size=(810, 1440, 3)), 14, 95).astype(np.uint8)
    dark_scene[150:550, 420:980] = np.clip(dark_scene[150:550, 420:980].astype(np.int16) + np.array([15, 25, 45]), 0, 255).astype(np.uint8)
    c9[192:1002, 24:1464] = dark_scene
    cases.append(("9. Extra: YT Standard Dark + Dark Scene", c9, True, False, (744, 1002)))

    # 10. Extra: Twitch 淺色主題（左欄展開 240px + 右側聊天室 340px）
    c10 = np.full((1080, 1920, 3), (247, 247, 248), dtype=np.uint8)
    _draw_chrome_top(c10, 112, dark=False, bookmarks=True)
    c10[112:162, :] = (255, 255, 255)
    c10[124:150, 700:1120] = (239, 239, 241)
    _draw_twitch_left_sidebar(c10, 240, 162, 1080, dark=False)
    _fill_video_scene(c10, 240, 162, 1580, 916, seed=10)
    _draw_chat_panel(c10, 1580, 162, 1920, 1080, (255, 255, 255), (229, 229, 232), dark=False)
    _draw_bottom_info(c10, 240, 916, 1580, 1080, (247, 247, 248), dark=False)
    cases.append(("10. Extra: Twitch Light Left=240+Chat=340", c10, False, True, (910, 916)))

    return cases


def test_synthetic_layouts() -> None:
    print("=== [1] 8 Synthetic Layout Pixel Accuracy Tests (Tolerance <= 20px) ===")
    cases = build_test_cases()
    max_cx_err = 0
    max_bot_err = 0
    times_ms = []

    for name, img, is_yt, is_tw, expected in cases:
        t0 = time.perf_counter()
        vr = detect_video_rect_from_image(img, is_youtube=is_yt, is_twitch=is_tw)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        times_ms.append(dt_ms)

        if expected is None:
            assert vr is None, f"FAIL {name}: expected None, got {vr}"
            print(f"  PASS {name:42s} -> None (time={dt_ms:.2f}ms)")
        else:
            assert vr is not None, f"FAIL {name}: expected {expected}, got None"
            exp_cx, exp_bot = expected
            cx_err = abs(vr.center_x - exp_cx)
            bot_err = abs(vr.bottom - exp_bot)
            max_cx_err = max(max_cx_err, cx_err)
            max_bot_err = max(max_bot_err, bot_err)
            print(
                f"  {'PASS' if cx_err <= 20 and bot_err <= 20 else 'FAIL'} {name:42s} -> "
                f"rect=({vr.left},{vr.top},{vr.right},{vr.bottom}) "
                f"cx={vr.center_x} (exp {exp_cx}, err={cx_err}px), "
                f"bot={vr.bottom} (exp {exp_bot}, err={bot_err}px), "
                f"time={dt_ms:.2f}ms"
            )
            assert cx_err <= 20, f"FAIL {name}: center_x error {cx_err}px > 20px"
            assert bot_err <= 20, f"FAIL {name}: bottom error {bot_err}px > 20px"

    print(
        f"  Summary: ALL {len(cases)} cases PASSED | "
        f"max_cx_err={max_cx_err}px, max_bot_err={max_bot_err}px, "
        f"avg_time={np.mean(times_ms):.2f}ms, max_time={np.max(times_ms):.2f}ms"
    )


@dataclass
class _DummyCap:
    id: int
    jp: str
    zh: str


def test_overlay_rnd_zero_drift() -> None:
    print("\n=== [2] OverlayWindow._rnd() 0px Drift & Debounce / Black-Screen Hold Tests ===")
    from PySide6.QtWidgets import QApplication
    from app.overlay import OverlayWindow

    app = QApplication.instance() or QApplication([])
    cfg = AppConfig()
    cfg.auto_track_chrome = True
    cfg.lock_video_bottom_center = True
    cfg.windowed_profile.width = 1100  # 故意設得比目標影片寬度更大，觸發舊 L281 覆寫 bug

    ov = OverlayWindow(cfg)
    ov.show()
    app.processEvents()

    # 模擬一個窄影片（vw = 820 -> 預期 tw = 820 - 28 = 792 != p.width=1100）
    win1 = TrackedWindowInfo(
        hwnd=1001, pid=9999, title="VTuber Stream - Twitch - Google Chrome",
        left=100, top=50, right=1500, bottom=950,
        is_fullscreen=False, process_name="chrome.exe", is_youtube=False, is_twitch=True,
    )
    vr1 = VideoRect(left=240, top=162, right=1060, bottom=623)  # width=820, center_x=650

    with patch("app.overlay.detect_video_rect", return_value=vr1):
        ov.apply_tracked_window(win1)
        app.processEvents()

    # 先推入第一筆字幕使槽位穩定
    ov.update_caption(_DummyCap(1, "おはようございます", "大家早安"))
    with patch("app.overlay.detect_video_rect", return_value=vr1):
        ov.apply_tracked_window(win1)
        app.processEvents()

    expected_tw = vr1.width - 28  # 792
    w0, x0, y0 = ov.width(), ov.x(), ov.y()
    assert w0 == expected_tw, f"Expected width={expected_tw}, got {w0}"
    assert ov._tracked_w == expected_tw

    # 連續送入多句新字幕，觸發 _rnd()，驗證 width / x / y 全程 0px 跑位！
    for cid, (jp, zh) in enumerate([
        ("今日はゲーム配信です", "今天是遊戲直播喔"),
        ("よろしくお願いします！", "請多多指教！"),
        ("ナイスプレイ！", "漂亮的操作！"),
    ], start=2):
        ov.update_caption(_DummyCap(cid, jp, zh))
        app.processEvents()
        w1, x1, y1 = ov.width(), ov.x(), ov.y()
        dw, dx, dy = abs(w1 - w0), abs(x1 - x0), abs(y1 - y0)
        print(f"  Caption #{cid}: w={w1} (dw={dw}px), x={x1} (dx={dx}px), y={y1} (dy={dy}px)")
        assert dw == 0 and dx == 0 and dy == 0, f"Drift detected! dw={dw}, dx={dx}, dy={dy}"

    # 驗證純黑過場回傳 None 時保持原本 _vrect 與座標不亂跳
    ov._tc = 0.0
    with patch("app.overlay.detect_video_rect", return_value=None):
        ov.apply_tracked_window(win1)
        app.processEvents()
    assert ov._vrect == vr1, "Black screen should preserve previous _vrect"
    assert (ov.width(), ov.x(), ov.y()) == (w0, x0, y0), "Black screen caused drift!"
    print("  PASS Black-screen hold: _vrect and (w, x, y) preserved with 0px drift")

    # 驗證小幅像素抖動 (<= 18px) 被平滑忽略
    vr_jitter = VideoRect(left=248, top=166, right=1066, bottom=630)
    ov._tc = 0.0
    with patch("app.overlay.detect_video_rect", return_value=vr_jitter):
        ov.apply_tracked_window(win1)
    assert ov._vrect == vr1, "Small jitter (<=18px) should be ignored"
    print("  PASS Anti-jitter (<=18px): small fluctuation ignored")

    # 驗證大幅版面切換 (> 18px) 需連續 2 次確認才更新
    vr_big = VideoRect(left=50, top=162, right=1060, bottom=730)
    ov._tc = 0.0
    with patch("app.overlay.detect_video_rect", return_value=vr_big):
        ov.apply_tracked_window(win1)
    assert ov._vrect == vr1 and ov._vr_hits == 1, "1st large shift should pend (hits=1)"
    ov._tc = 0.0
    with patch("app.overlay.detect_video_rect", return_value=vr_big):
        ov.apply_tracked_window(win1)
    assert ov._vrect == vr_big and ov._vr_hits == 0, "2nd confirmation should commit new _vrect"
    print("  PASS 2-hit debounce (>18px): committed on 2nd confirmation")

    # 驗證切換視窗 (hwnd 改變) 立即重置並馬上鎖定新視窗
    win2 = TrackedWindowInfo(
        hwnd=2002, pid=9999, title="Music Live - YouTube - Google Chrome",
        left=0, top=0, right=1920, bottom=1080,
        is_fullscreen=False, process_name="chrome.exe", is_youtube=True, is_twitch=False,
    )
    vr2 = VideoRect(left=24, top=192, right=1464, bottom=1002)
    with patch("app.overlay.detect_video_rect", return_value=vr2):
        ov.apply_tracked_window(win2)
        app.processEvents()
    assert ov._last_hwnd == 2002 and ov._vrect == vr2, "Window switch should immediately adopt new _vrect"
    print("  PASS Window switch (hwnd change): immediate re-detection without delay")

    ov.close()


def test_multimonitor_and_compat() -> None:
    print("\n=== [3] Multi-Monitor grabWindow Offset & Backward Compatibility Tests ===")
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QImage, QPixmap
    from PySide6.QtWidgets import QApplication
    from app.window_tracker import classify_layout_from_strips, detect_chrome_layout_mode, detect_video_rect

    _ = QApplication.instance() or QApplication([])
    cases = build_test_cases()
    # 使用 Case 5 (Twitch 1920x1080) 作為副螢幕畫面，副螢幕座標原點 (1920, 100)
    canvas = cases[4][1]
    qimg = QImage(canvas.data, canvas.shape[1], canvas.shape[0], canvas.shape[1] * 3, QImage.Format.Format_RGB888).copy()
    pix = QPixmap.fromImage(qimg)

    captured_args = []

    class _FakeScreen:
        def geometry(self):
            return QRect(1920, 100, 1920, 1080)

        def grabWindow(self, wid, x, y, w, h):
            captured_args.append((wid, x, y, w, h))
            return pix

    win = TrackedWindowInfo(
        hwnd=3003, pid=1234, title="Live - Twitch - Google Chrome",
        left=1920, top=100, right=3840, bottom=1180,
        is_fullscreen=False, process_name="chrome.exe", is_youtube=False, is_twitch=True,
    )
    with patch("PySide6.QtGui.QGuiApplication.screenAt", return_value=_FakeScreen()):
        vr = detect_video_rect(win, dpr=1.0)

    assert captured_args == [(0, 0, 0, 1920, 1080)], f"Wrong multi-monitor grab args: {captured_args}"
    assert vr is not None, "Multi-monitor detect_video_rect returned None"
    cx_err, bot_err = abs(vr.center_x - 910), abs(vr.bottom - 916)
    assert cx_err <= 20 and bot_err <= 20, f"Multi-monitor err too high: cx={cx_err}, bot={bot_err}"
    print(f"  PASS Multi-monitor offset: grabWindow args={captured_args[0]}, vr={vr}, cx_err={cx_err}px, bot_err={bot_err}px")

    # 舊函式相容層驗證
    s35 = np.full((200, 3), 15.0, dtype=np.float32)
    s35[:140] = np.linspace(30, 200, 140)[:, None]
    s80 = np.full((200, 3), 15.0, dtype=np.float32)
    mode = classify_layout_from_strips(s35, s35.copy(), s80)
    assert mode == "standard", f"Compat classify_layout_from_strips failed: {mode}"
    assert detect_chrome_layout_mode(win) == "theater"  # non-youtube returns theater
    print(f"  PASS Backward compatibility: classify_layout_from_strips -> '{mode}', detect_chrome_layout_mode OK")


if __name__ == "__main__":
    test_synthetic_layouts()
    test_overlay_rnd_zero_drift()
    test_multimonitor_and_compat()
    print("\nALL TESTS PASSED!")
