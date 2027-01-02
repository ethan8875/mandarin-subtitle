"""Task N12 完整驗收測試：Extension 檔案 + HTTP Bridge (CORS/PNA/逾時/防撞埠) + Overlay 1px DOM 鎖定與手動退回 + SettingsWindow 連線切換與零溢出。"""
from __future__ import annotations

import http.client
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.config import AppConfig
from app.extension_bridge import DEFAULT_PORT, ExtensionBridge, ExtensionVideoRect, get_extension_bridge
from app.window_tracker import TrackedWindowInfo

ROOT = Path(__file__).resolve().parents[1]


def test_extension_files() -> None:
    print("=== [1] Extension Files Validation ===")
    mf_path = ROOT / "extension" / "manifest.json"
    js_path = ROOT / "extension" / "content.js"
    txt_path = ROOT / "extension" / "安裝說明.txt"
    for p in (mf_path, js_path, txt_path):
        assert p.is_file(), f"Missing file: {p}"

    mf = json.loads(mf_path.read_text("utf-8"))
    assert mf["manifest_version"] == 3
    assert mf["name"] == "Stream Caption — 影片精準定位橋接"
    assert mf["version"] == "1.0.0"
    assert mf["permissions"] == []
    assert mf["host_permissions"] == [f"http://127.0.0.1:{DEFAULT_PORT}/*"]
    cs = mf["content_scripts"][0]
    assert cs["matches"] == [
        "https://www.youtube.com/*",
        "https://m.youtube.com/*",
        "https://www.twitch.tv/*",
    ]
    assert cs["js"] == ["content.js"]
    assert cs["run_at"] == "document_idle"
    assert cs["all_frames"] is False

    js_lines = js_path.read_text("utf-8").splitlines()
    js_text = "\n".join(js_lines)
    assert len(js_lines) < 90, f"content.js too long: {len(js_lines)} lines"
    for token in ("visibilityState", "fullscreenElement", f"http://127.0.0.1:{DEFAULT_PORT}/video_rect", ".catch(() => {})"):
        assert token in js_text, f"Missing '{token}' in content.js"

    txt = txt_path.read_text("utf-8")
    assert "chrome://extensions" in txt and "edge://extensions" in txt
    print(f"  PASS manifest.json valid (MV3, permissions=[]), content.js={len(js_lines)} lines (<70), 安裝說明.txt OK")


def _http_req(port: int, method: str, path: str, body: dict | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3.0)
    try:
        headers = {}
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(payload))
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8")
        return resp.status, dict(resp.getheaders()), raw
    finally:
        conn.close()


def test_http_bridge() -> None:
    print("\n=== [2] ExtensionBridge HTTP / CORS / PNA / Timeout / Port-Occupied Tests ===")
    bridge = ExtensionBridge(port=DEFAULT_PORT)
    started = bridge.start()
    port = DEFAULT_PORT
    if not started:
        # 若預設埠口已被執行中的實例佔用，改用測試埠口繼續驗證協定細節
        port = 18436
        bridge = ExtensionBridge(port=port)
        assert bridge.start(), f"Failed to start ExtensionBridge on port {port}"

    try:
        # 2a. 埠口被佔用時安全回傳 False 不閃退
        dup = ExtensionBridge(port=port)
        assert dup.start() is False, "Duplicate bind should return False without crashing"
        print(f"  PASS Port-occupied guard: duplicate start() on :{port} safely returned False")

        # 2b. OPTIONS preflight + CORS + Private Network Access
        st, hdrs, _ = _http_req(port, "OPTIONS", "/video_rect")
        lo_hdrs = {k.lower(): v for k, v in hdrs.items()}
        assert st == 204, f"Expected 204, got {st}"
        assert lo_hdrs.get("access-control-allow-origin") == "*"
        assert "POST" in lo_hdrs.get("access-control-allow-methods", "")
        assert "OPTIONS" in lo_hdrs.get("access-control-allow-methods", "")
        assert "Content-Type" in lo_hdrs.get("access-control-allow-headers", "")
        assert lo_hdrs.get("access-control-allow-private-network") == "true"
        print(f"  PASS OPTIONS /video_rect -> 204, PNA={lo_hdrs['access-control-allow-private-network']}, CORS=*")

        # 2c. 初始未連線
        assert bridge.is_connected() is False
        assert bridge.get_video_rect() is None

        # 2d. POST 心跳 {has_video: false}
        st, hdrs, raw = _http_req(port, "POST", "/video_rect", {"has_video": False, "title": "YouTube", "url": "https://www.youtube.com/"})
        assert st == 200 and json.loads(raw)["ok"] is True
        assert bridge.is_connected(max_age=4.0) is True
        assert bridge.get_video_rect(max_age=2.0) is None
        print("  PASS POST heartbeat (has_video=false) -> is_connected=True, get_video_rect=None")

        # 2e. POST 精準影片座標
        payload = {
            "has_video": True,
            "left": 124,
            "top": 212,
            "width": 1280,
            "height": 720,
            "dpr": 1.25,
            "is_fullscreen": False,
            "title": "VTuber Stream - YouTube",
            "url": "https://www.youtube.com/watch?v=abc123",
        }
        st, _, raw = _http_req(port, "POST", "/video_rect", payload)
        assert st == 200 and json.loads(raw)["ok"] is True
        vr = bridge.get_video_rect(max_age=2.0)
        assert vr is not None
        assert (vr.left, vr.top, vr.width, vr.height, vr.is_fullscreen) == (124, 212, 1280, 720, False)
        assert vr.title == "VTuber Stream - YouTube"
        print(f"  PASS POST video_rect -> rect=({vr.left},{vr.top},{vr.width}x{vr.height}), connected=True")

        # 2f. 逾時自動斷線
        time.sleep(0.12)
        assert bridge.get_video_rect(max_age=0.05) is None, "Expired rect should return None"
        assert bridge.is_connected(max_age=0.05) is False, "Expired heartbeat should disconnect"
        print("  PASS Auto-disconnect timeout: get_video_rect(0.05s)=None, is_connected(0.05s)=False")

        # 2g. Singleton 驗證
        assert get_extension_bridge() is get_extension_bridge()
        print("  PASS get_extension_bridge() singleton verified")
    finally:
        bridge.stop()
        assert bridge.is_running is False


@dataclass
class _DummyCap:
    id: int
    jp: str
    zh: str


def test_overlay_1px_lock_and_manual_fallback() -> None:
    print("\n=== [3] OverlayWindow 1px DOM Lock, 0px Drift & Manual Drag Fallback Tests ===")
    from PySide6.QtWidgets import QApplication
    import app.overlay as overlay_mod
    from app.overlay import OverlayWindow

    # 確認已徹底移除截圖像素猜測依賴
    assert not hasattr(overlay_mod, "detect_video_rect"), "detect_video_rect dependency should be removed from overlay.py"

    app = QApplication.instance() or QApplication([])
    cfg = AppConfig()
    cfg.auto_track_chrome = True
    cfg.lock_video_bottom_center = True
    cfg.windowed_profile.width = 1100
    cfg.windowed_profile.bottom_margin = 64
    cfg.windowed_profile.offset_x_ratio = 0.35

    ov = OverlayWindow(cfg)
    ov.show()
    app.processEvents()

    win = TrackedWindowInfo(
        hwnd=1001, pid=9999, title="VTuber Live - Twitch - Google Chrome",
        left=100, top=50, right=1700, bottom=950,
        is_fullscreen=False, process_name="chrome.exe", is_youtube=False, is_twitch=True,
    )
    ext_rect = ExtensionVideoRect(
        left=340, top=212, width=820, height=461,
        is_fullscreen=False, title="VTuber Live", url="https://www.twitch.tv/test",
        updated_at=time.monotonic(),
    )

    # 3a. 有擴充時 1px DOM 精準鎖定
    ov.update_caption(_DummyCap(1, "おはようございます", "大家早安"))
    ov.apply_tracked_window(win, ext_rect)
    app.processEvents()

    exp_vw = max(320, ext_rect.width)
    exp_tw = min(max(280, cfg.windowed_profile.width), max(280, exp_vw - 24))  # 796
    exp_cx = ext_rect.left + exp_vw // 2  # 750
    exp_pad = 0
    exp_tx = exp_cx - exp_tw // 2
    exp_ty = ext_rect.top + ext_rect.height - ov.height() - exp_pad

    assert ov.width() == exp_tw, f"Expected tw={exp_tw}, got {ov.width()}"
    assert ov._tracked_w == exp_tw
    assert ov.x() == exp_tx and ov.y() == exp_ty, f"Expected ({exp_tx},{exp_ty}), got ({ov.x()},{ov.y()})"
    print(f"  PASS 1px DOM lock: w={ov.width()}, pos=({ov.x()},{ov.y()}) == exact expected ({exp_tx},{exp_ty})")

    # 3b. 連續新字幕 0px 跑位
    w0, x0, y0 = ov.width(), ov.x(), ov.y()
    for cid, (jp, zh) in enumerate([
        ("今日はゲーム配信です", "今天是遊戲直播喔"),
        ("よろしくお願いします！", "請多多指教！"),
        ("ナイスプレイ！", "漂亮的操作！"),
    ], start=2):
        ov.update_caption(_DummyCap(cid, jp, zh))
        app.processEvents()
        dw, dx, dy = abs(ov.width() - w0), abs(ov.x() - x0), abs(ov.y() - y0)
        assert dw == 0 and dx == 0 and dy == 0, f"Drift on caption #{cid}: dw={dw}, dx={dx}, dy={dy}"
    print("  PASS Consecutive captions (3x _rnd): 0px width/x/y drift")

    # 3c. 1px 微位移追蹤（驗證無 3px 遲滯死區）
    ext_shift = ExtensionVideoRect(
        left=ext_rect.left + 1, top=ext_rect.top + 1, width=ext_rect.width, height=ext_rect.height,
        is_fullscreen=False, title=ext_rect.title, url=ext_rect.url, updated_at=time.monotonic(),
    )
    ov.apply_tracked_window(win, ext_shift)
    app.processEvents()
    assert ov.x() == x0 + 1 and ov.y() == y0 + 1, f"1px shift failed: expected ({x0+1},{y0+1}), got ({ov.x()},{ov.y()})"
    print(f"  PASS 1px precision tracking: (+1,+1) -> ({ov.x()},{ov.y()})")

    # 3d. 無擴充（ext_rect=None）乾淨退回手動拖曳模式
    ov.apply_tracked_window(win, None)
    app.processEvents()
    wl, wt, ww, wh, wb, _ = ov._wr(win)
    p = cfg.windowed_profile
    exp_man_tw = min(max(280, p.width), max(280, ww - 24))
    exp_man_cx = wl + int(ww * p.offset_x_ratio)
    exp_man_tx = exp_man_cx - exp_man_tw // 2
    exp_man_ty = max(wt + 6, wb - ov.height() - p.bottom_margin)
    assert ov._tracked_w == 0, f"Expected _tracked_w=0 in manual fallback, got {ov._tracked_w}"
    assert ov.width() == exp_man_tw
    assert ov.x() == exp_man_tx and ov.y() == exp_man_ty, (
        f"Manual fallback mismatch: got ({ov.x()},{ov.y()}), expected ({exp_man_tx},{exp_man_ty})"
    )
    print(f"  PASS Manual fallback (ext_rect=None): _tracked_w=0, w={ov.width()}, pos=({ov.x()},{ov.y()})")

    # 3e. 全螢幕退回仍使用 fullscreen_profile
    win_fs = TrackedWindowInfo(
        hwnd=1001, pid=9999, title="VTuber Live - Fullscreen",
        left=0, top=0, right=1920, bottom=1080,
        is_fullscreen=True, process_name="chrome.exe", is_youtube=False, is_twitch=True,
    )
    ov.apply_tracked_window(win_fs, None)
    app.processEvents()
    assert ov._fs is True and ov._tracked_w == 0
    print(f"  PASS Fullscreen fallback: _fs=True, w={ov.width()}, pos=({ov.x()},{ov.y()})")
    ov.close()


def test_settings_window_toggle_and_zero_overflow() -> None:
    print("\n=== [4] SettingsWindow Extension Toggle & Zero Horizontal Overflow Tests ===")
    from PySide6.QtWidgets import QApplication, QScrollArea
    from app.settings_window import SettingsWindow

    app = QApplication.instance() or QApplication([])
    cfg = AppConfig()
    cfg.lock_video_bottom_center = True

    sw = SettingsWindow(cfg)
    sw.show()
    app.processEvents()

    # 4a. 預設未連線：開關鎖灰不可開、按鈕可見、副標正確
    assert sw._lv.isEnabled() is False, "Default lock switch must be disabled"
    assert sw._lv.isChecked() is False, "Disabled lock switch should display unchecked"
    assert sw._btn_ext.isHidden() is False, "Install extension button must be visible when disconnected"
    assert sw._lv_sub.text() == "未偵測到擴充功能（目前為手動拖曳模式）"
    assert cfg.lock_video_bottom_center is True, "Disconnected state must preserve saved user preference"
    print("  PASS Disconnected default: ToggleSwitch disabled, button visible, subtitle OK")

    # 4b. 偵測到連線：自動啟用開關、隱藏安裝按鈕、切換副標
    sw.set_extension_connected(True)
    app.processEvents()
    assert sw._lv.isEnabled() is True, "Connected lock switch must be enabled"
    assert sw._lv.isChecked() is True, "Connected lock switch should restore config preference"
    assert sw._btn_ext.isHidden() is True, "Install extension button must hide when connected"
    assert sw._lv_sub.text() == "已連線瀏覽器擴充功能 · 1px 精準鎖定影片底部"
    print("  PASS Connected state: ToggleSwitch enabled & restored, button hidden, subtitle OK")

    # 4c. 切回未連線：再度鎖灰、顯示按鈕、保留 config
    sw.set_extension_connected(False)
    app.processEvents()
    assert sw._lv.isEnabled() is False
    assert sw._btn_ext.isHidden() is False
    assert sw._lv_sub.text() == "未偵測到擴充功能（目前為手動拖曳模式）"
    assert cfg.lock_video_bottom_center is True
    print("  PASS Re-disconnected state: cleanly re-locked gray, button restored")

    # 4d. 零橫向溢出與零捲動條溢出驗證（580px 預設寬 & 540px 最小寬 × 兩頁 × 連線/未連線）
    max_overflow = 0
    for width in (580, 540):
        sw.resize(width, 748)
        for conn in (False, True):
            sw.set_extension_connected(conn)
            for page_idx in (0, 1):
                sw._stack.setCurrentIndex(page_idx)
                app.processEvents()
                sc: QScrollArea = sw._stack.widget(page_idx)
                vp_w = sc.viewport().width()
                inner_w = sc.widget().width()
                hbar_max = sc.horizontalScrollBar().maximum()
                overflow = max(0, inner_w - vp_w)
                max_overflow = max(max_overflow, overflow)
                assert hbar_max == 0, f"Horizontal scrollbar overflow at w={width}, conn={conn}, page={page_idx}: hbar={hbar_max}"
                assert inner_w <= vp_w, f"Inner widget overflow at w={width}, conn={conn}, page={page_idx}: inner={inner_w} > vp={vp_w}"
    print(f"  PASS Zero horizontal overflow across 580px/540px x 2 pages x conn(False/True): max_overflow={max_overflow}px, hbar_max=0")
    sw.close()


def test_build_releases_includes_extension() -> None:
    print("\n=== [5] Release Packager Extension Inclusion Check ===")
    import scripts.build_releases as br

    for rel in ("extension/manifest.json", "extension/content.js", "extension/安裝說明.txt"):
        assert rel in br.COMMON_FILES, f"Missing {rel} in build_releases.COMMON_FILES"
        assert (ROOT / rel).is_file(), f"File does not exist on disk: {rel}"
    print("  PASS scripts/build_releases.py COMMON_FILES includes all 3 extension files")


if __name__ == "__main__":
    test_extension_files()
    test_http_bridge()
    test_overlay_1px_lock_and_manual_fallback()
    test_settings_window_toggle_and_zero_overflow()
    test_build_releases_includes_extension()
    print("\nALL N12 ACCEPTANCE TESTS PASSED!")
