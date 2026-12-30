"""LiveJP Caption — 應用程式進入點。"""
from __future__ import annotations

import ctypes
import os
import sys
import time

SINGLE_INSTANCE_MUTEX_NAME = "Local\\LiveJPCaption_SingleInstance_Mutex"
SETTINGS_WINDOW_TITLE = "LiveJP Caption — 控制與設定面板"
ERROR_ALREADY_EXISTS = 183
SW_RESTORE = 9


def _acquire_single_instance_mutex():
    """取得 Windows 單一實例 Mutex；若程式已在執行則將原視窗帶到前景並回傳 None。"""
    kernel32 = ctypes.windll.kernel32
    user32 = ctypes.windll.user32
    handle = kernel32.CreateMutexW(None, False, SINGLE_INSTANCE_MUTEX_NAME)
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        if handle:
            kernel32.CloseHandle(handle)
        hwnd = user32.FindWindowW(None, SETTINGS_WINDOW_TITLE)
        if hwnd:
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
        return None
    return handle

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from app.asr import register_cuda_dlls
from app.config import AppConfig
from app.glossary import GlossaryManager
from app.history_window import HistoryWindow
from app.hotkeys import GlobalHotkeyManager
from app.overlay import OverlayWindow
from app.pipeline import CaptionItem, CaptionPipeline
from app.settings_window import SettingsWindow
from app.window_tracker import (
    clean_stream_title,
    find_target_chrome_window,
    is_watching_stream_foreground,
)


class PipelineBridge(QObject):
    """將背景執行緒回呼安全轉發至 Qt 主執行緒。"""
    caption_received = Signal(object)
    status_received = Signal(str)


def _create_app_icon() -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#2563EB"))
    painter.setPen(QColor("#93C5FD"))
    painter.drawRoundedRect(4, 4, 56, 56, 14, 14)
    painter.setPen(QColor("#FFFFFF"))
    font = painter.font()
    font.setPointSize(22)
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(pix.rect(), 0x0084, "訳")
    painter.end()
    return QIcon(pix)


def main() -> int:
    mutex_handle = _acquire_single_instance_mutex()
    if mutex_handle is None:
        return 0

    register_cuda_dlls()

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    icon = _create_app_icon()
    app.setWindowIcon(icon)

    config = AppConfig.load()

    glossary_dir = config.resolved_glossary_dir()
    glossary_dir.mkdir(parents=True, exist_ok=True)
    if not any(glossary_dir.glob("*.xlsx")):
        from scripts.build_glossary import build_glossary_excel

        build_glossary_excel(glossary_dir / "vtuber_glossary.xlsx")

    glossary = GlossaryManager(glossary_dir)
    bridge = PipelineBridge()

    overlay = OverlayWindow(config)
    settings_win = SettingsWindow(config)
    history_win = HistoryWindow()

    pipeline = CaptionPipeline(
        config=config,
        glossary=glossary,
        on_caption=lambda item: bridge.caption_received.emit(item),
        on_status=lambda msg: bridge.status_received.emit(msg),
    )

    state = {
        "user_hidden": False,
        "manual_show": False,
        "last_caption_at": 0.0,
    }
    own_pid = os.getpid()

    def on_caption(item: CaptionItem) -> None:
        state["last_caption_at"] = time.monotonic()
        state["manual_show"] = False
        overlay.update_caption(item)
        history_win.add_record(item)
        if not state["user_hidden"]:
            if (not config.hide_when_not_watching) or is_watching_stream_foreground(own_pid):
                if not overlay.isVisible():
                    overlay.show()

    def on_status(msg: str) -> None:
        settings_win.set_status(msg)

    bridge.caption_received.connect(on_caption)
    bridge.status_received.connect(on_status)

    def toggle_start_stop() -> None:
        if pipeline.is_running:
            pipeline.stop()
            settings_win.set_running_state(False)
            overlay.hide()
        else:
            glossary.load()  # 啟動時自動重讀 glossary/ 資料夾內所有 Excel
            pipeline.apply_config(config)
            pipeline.start()
            settings_win.set_running_state(True, paused=False)

    def toggle_pause() -> None:
        if not pipeline.is_running:
            return
        new_paused = not pipeline.is_paused
        pipeline.set_paused(new_paused)
        settings_win.set_running_state(True, paused=new_paused)
        if new_paused:
            overlay.hide()

    def toggle_overlay_visible() -> None:
        if overlay.isVisible():
            state["user_hidden"] = True
            state["manual_show"] = False
            overlay.hide()
        else:
            state["user_hidden"] = False
            state["manual_show"] = True
            overlay.show()

    def toggle_lock() -> None:
        overlay.set_click_through(not config.click_through)

    def on_config_updated() -> None:
        pipeline.apply_config(config)
        overlay.apply_config(config)

    settings_win.start_stop_requested.connect(toggle_start_stop)
    settings_win.pause_requested.connect(toggle_pause)
    settings_win.config_updated.connect(on_config_updated)
    settings_win.open_history_requested.connect(lambda: (history_win.show(), history_win.raise_()))
    settings_win.toggle_overlay_requested.connect(toggle_overlay_visible)

    overlay.lock_toggled.connect(lambda locked: (settings_win.set_click_through_checked(locked), config.save()))
    overlay.profile_changed.connect(lambda: (settings_win.sync_profiles_from_config(), config.save()))

    def on_track_tick() -> None:
        win = find_target_chrome_window()
        if win is not None:
            clean_title = clean_stream_title(win.title)
            if clean_title:
                pipeline.set_auto_title(clean_title)
            overlay.apply_tracked_window(win)

        if state["user_hidden"]:
            return

        # 正在拖曳手把時不主動隱藏
        if overlay._drag_offset is not None:
            return

        watching_ok = (not config.hide_when_not_watching) or is_watching_stream_foreground(own_pid)
        if not watching_ok:
            # 切到 YouTube 首頁、其他分頁、或非直播視窗（例如遊戲）時「立刻」隱藏並清空殘留字幕
            state["last_caption_at"] = 0.0
            state["manual_show"] = False
            if overlay.isVisible():
                overlay.hide()
            overlay.clear_captions()
            return

        # 滑鼠正停在字幕上時不因無聲倒數隱藏
        if overlay._hovered:
            return

        # 停留在影片頁但影片暫停無聲超過 idle_hide_seconds 時自動消失
        idle_sec = max(2.0, float(config.idle_hide_seconds))
        has_recent_caption = (
            state["last_caption_at"] > 0.0
            and (time.monotonic() - state["last_caption_at"]) <= idle_sec
        )
        active_caption = pipeline.is_running and (not pipeline.is_paused) and has_recent_caption

        should_show = state["manual_show"] or active_caption
        if should_show and not overlay.isVisible():
            overlay.show()
        elif not should_show and overlay.isVisible():
            overlay.hide()

    track_timer = QTimer()
    track_timer.setInterval(200)
    track_timer.timeout.connect(on_track_tick)
    track_timer.start()

    hotkeys = GlobalHotkeyManager()
    app.installNativeEventFilter(hotkeys)
    hotkeys.register(config.hotkey_toggle_pause, toggle_pause)
    hotkeys.register(config.hotkey_toggle_hide, toggle_overlay_visible)
    hotkeys.register(config.hotkey_toggle_lock, toggle_lock)

    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip("LiveJP Caption")
    tray_menu = QMenu()

    act_settings = QAction("開啟設定面板", tray_menu)
    act_settings.triggered.connect(lambda: (settings_win.show(), settings_win.raise_()))
    act_toggle = QAction("顯示 / 隱藏字幕", tray_menu)
    act_toggle.triggered.connect(toggle_overlay_visible)
    act_pause = QAction("暫停 / 繼續", tray_menu)
    act_pause.triggered.connect(toggle_pause)
    act_lock = QAction("鎖定 / 解鎖點擊穿透", tray_menu)
    act_lock.triggered.connect(toggle_lock)
    act_history = QAction("字幕歷史紀錄", tray_menu)
    act_history.triggered.connect(lambda: (history_win.show(), history_win.raise_()))
    act_quit = QAction("結束程式", tray_menu)

    def quit_app() -> None:
        track_timer.stop()
        hotkeys.unregister_all()
        pipeline.stop()
        config.save()
        tray.hide()
        app.quit()

    act_quit.triggered.connect(quit_app)
    for act in (act_settings, act_toggle, act_pause, act_lock, act_history):
        tray_menu.addAction(act)
    tray_menu.addSeparator()
    tray_menu.addAction(act_quit)

    tray.setContextMenu(tray_menu)
    tray.activated.connect(
        lambda reason: (settings_win.show(), settings_win.raise_())
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick
        else None
    )
    tray.show()

    # 啟動時顯示設定視窗；字幕條待偵測到影片語音時自動出現（沒有播影片時不佔畫面）
    settings_win.show()
    settings_win.raise_()
    settings_win.activateWindow()

    # 預設自動啟動即時辨識與翻譯，不需手動點擊啟動按鈕
    if config.auto_start:
        QTimer.singleShot(200, toggle_start_stop)

    return app.exec()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        import traceback
        from pathlib import Path

        err_path = Path(__file__).resolve().parent / "error.log"
        err_path.write_text(traceback.format_exc(), encoding="utf-8")
        raise
