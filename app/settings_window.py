"""深色主題控制與設定視窗（極簡介面：辨識與翻譯 / 字幕外觀與追蹤）。"""
from __future__ import annotations

import re

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.audio_capture import AudioDeviceInfo, list_loopback_devices
from app.config import AppConfig
from app.translator import list_ollama_models

_LOOPBACK_TAG_RE = re.compile(r"\s*\[Loopback\]\s*", re.IGNORECASE)


def _clean_device_name(name: str) -> str:
    return _LOOPBACK_TAG_RE.sub("", name).strip()


class SettingsWindow(QWidget):
    start_stop_requested = Signal()
    pause_requested = Signal()
    config_updated = Signal()
    open_history_requested = Signal()
    toggle_overlay_requested = Signal()

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self._devices: list[AudioDeviceInfo] = []
        self._loading = True

        self.setWindowTitle("LiveJP Caption — 控制與設定面板")
        self.resize(520, 500)
        self.setStyleSheet(
            """
            QWidget { background-color: #131620; color: #E5E7EB; font-family: 'Microsoft JhengHei UI'; font-size: 13px; }
            QTabWidget::pane { border: 1px solid #2A3042; border-radius: 6px; padding: 6px; }
            QTabBar::tab {
                background: #1C2030; color: #9CA3AF; padding: 8px 18px;
                border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px;
            }
            QTabBar::tab:selected { background: #2563EB; color: white; font-weight: 600; }
            QGroupBox {
                border: 1px solid #2A3042; border-radius: 6px; margin-top: 10px;
                padding: 12px 10px 10px 10px; font-weight: 600; color: #93C5FD;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
            QComboBox, QSpinBox, QLineEdit {
                background-color: #1C2030; border: 1px solid #374151; border-radius: 5px;
                padding: 5px 8px; color: #F9FAFB;
            }
            QPushButton {
                background-color: #2563EB; color: white; border: none;
                border-radius: 6px; padding: 7px 14px; font-weight: 600;
            }
            QPushButton:hover { background-color: #1D4ED8; }
            QPushButton#secondary { background-color: #374151; font-weight: 500; }
            QPushButton#secondary:hover { background-color: #4B5563; }
            QPushButton#danger { background-color: #DC2626; }
            QPushButton#danger:hover { background-color: #B91C1C; }
            QLabel#status {
                background-color: #1C2030; border: 1px solid #2A3042; border-radius: 6px;
                padding: 8px 10px; color: #A7F3D0;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setSpacing(10)

        self.status_label = QLabel("狀態：尚未啟動")
        self.status_label.setObjectName("status")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        top_btns = QHBoxLayout()
        self.btn_start = QPushButton("▶ 啟動即時字幕")
        self.btn_start.clicked.connect(self.start_stop_requested.emit)

        self.btn_pause = QPushButton("⏸ 暫停")
        self.btn_pause.setObjectName("secondary")
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self.pause_requested.emit)

        self.btn_history = QPushButton("歷史紀錄")
        self.btn_history.setObjectName("secondary")
        self.btn_history.clicked.connect(self.open_history_requested.emit)

        self.btn_toggle_overlay = QPushButton("顯示/隱藏字幕")
        self.btn_toggle_overlay.setObjectName("secondary")
        self.btn_toggle_overlay.clicked.connect(self.toggle_overlay_requested.emit)

        for b in (self.btn_start, self.btn_pause, self.btn_history, self.btn_toggle_overlay):
            top_btns.addWidget(b)
        root.addLayout(top_btns)

        tabs = QTabWidget()
        tabs.addTab(self._build_ai_tab(), "辨識與翻譯")
        tabs.addTab(self._build_display_tab(), "字幕外觀與追蹤")
        root.addWidget(tabs)

        hk_tip = QLabel(
            f"快捷鍵：  暫停/繼續 {config.hotkey_toggle_pause}  |  "
            f"顯示/隱藏 {config.hotkey_toggle_hide}  |  鎖定/解鎖穿透 {config.hotkey_toggle_lock}"
        )
        hk_tip.setStyleSheet("color: #9CA3AF; font-size: 12px;")
        root.addWidget(hk_tip)

        self._loading = False

    def _build_ai_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        g_main = QGroupBox("辨識與翻譯設定")
        form = QFormLayout(g_main)
        form.setVerticalSpacing(14)

        # 1. 擷取音訊裝置：自動（僅 Chrome）+ 已連接裝置
        dev_row = QHBoxLayout()
        self.combo_device = QComboBox()
        self.combo_device.currentIndexChanged.connect(self._on_change)
        btn_refresh_dev = QPushButton("重整")
        btn_refresh_dev.setObjectName("secondary")
        btn_refresh_dev.setFixedWidth(64)
        btn_refresh_dev.clicked.connect(self.refresh_audio_devices)
        dev_row.addWidget(self.combo_device, 1)
        dev_row.addWidget(btn_refresh_dev)
        form.addRow("擷取音訊裝置：", dev_row)

        # 2. Whisper 辨識模型（支援執行中即時熱切換）
        self.combo_whisper = QComboBox()
        for m in (
            "large-v3-turbo",
            "large-v3",
            "quantumcookie/anime-whisper-ct2",
            "kotoba-tech/kotoba-whisper-v2.0-faster",
        ):
            self.combo_whisper.addItem(m, m)
        w_idx = self.combo_whisper.findData(self.config.whisper_model)
        self.combo_whisper.setCurrentIndex(max(0, w_idx))
        self.combo_whisper.currentIndexChanged.connect(self._on_change)
        form.addRow("Whisper 辨識模型：", self.combo_whisper)

        # 4. 翻譯引擎切換（本機 Ollama / 雲端 API）
        self.combo_backend = QComboBox()
        self.combo_backend.addItem("本機 Ollama", "ollama")
        self.combo_backend.addItem("雲端 API", "cloud_api")
        b_idx = self.combo_backend.findData(self.config.translator_backend)
        self.combo_backend.setCurrentIndex(max(0, b_idx))
        self.combo_backend.currentIndexChanged.connect(self._on_backend_changed)
        form.addRow("翻譯引擎：", self.combo_backend)

        # 本機 Ollama 模型列
        self.ollama_row_widget = QWidget()
        ollama_row = QHBoxLayout(self.ollama_row_widget)
        ollama_row.setContentsMargins(0, 0, 0, 0)
        self.combo_ollama = QComboBox()
        self.combo_ollama.currentIndexChanged.connect(self._on_change)
        btn_refresh_ollama = QPushButton("重整")
        btn_refresh_ollama.setObjectName("secondary")
        btn_refresh_ollama.setFixedWidth(64)
        btn_refresh_ollama.clicked.connect(self.refresh_ollama_models)
        ollama_row.addWidget(self.combo_ollama, 1)
        ollama_row.addWidget(btn_refresh_ollama)
        self.lbl_ollama = QLabel("Ollama 翻譯模型：")
        form.addRow(self.lbl_ollama, self.ollama_row_widget)

        # 雲端 API 設定列（僅在選雲端 API 時顯示）
        self.edit_cloud_url = QLineEdit(self.config.cloud_api_url)
        self.edit_cloud_url.textChanged.connect(self._on_change)
        self.lbl_cloud_url = QLabel("API 網址：")
        form.addRow(self.lbl_cloud_url, self.edit_cloud_url)

        self.edit_cloud_key = QLineEdit(self.config.cloud_api_key)
        self.edit_cloud_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_cloud_key.setPlaceholderText("填入 Gemini / OpenAI / Groq API Key")
        self.edit_cloud_key.textChanged.connect(self._on_change)
        self.lbl_cloud_key = QLabel("API Key：")
        form.addRow(self.lbl_cloud_key, self.edit_cloud_key)

        self.edit_cloud_model = QLineEdit(self.config.cloud_api_model)
        self.edit_cloud_model.textChanged.connect(self._on_change)
        self.lbl_cloud_model = QLabel("雲端模型：")
        form.addRow(self.lbl_cloud_model, self.edit_cloud_model)

        # 5. 上下文記憶句數
        self.spin_ctx = QSpinBox()
        self.spin_ctx.setRange(0, 8)
        self.spin_ctx.setValue(self.config.context_sentences)
        self.spin_ctx.valueChanged.connect(self._on_change)
        form.addRow("上下文記憶句數：", self.spin_ctx)

        layout.addWidget(g_main)
        layout.addStretch()

        self.refresh_audio_devices()
        self.refresh_ollama_models()
        self._sync_backend_visibility()
        return w

    def _build_display_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        g_mode = QGroupBox("字幕顯示與追蹤")
        f_mode = QFormLayout(g_mode)

        self.combo_display_mode = QComboBox()
        self.combo_display_mode.addItem("雙語", "both")
        self.combo_display_mode.addItem("僅繁體中文", "zh_only")
        self.combo_display_mode.addItem("僅日文", "jp_only")
        d_idx = self.combo_display_mode.findData(self.config.display_mode)
        self.combo_display_mode.setCurrentIndex(max(0, d_idx))
        self.combo_display_mode.currentIndexChanged.connect(self._on_change)
        f_mode.addRow("顯示內容：", self.combo_display_mode)

        self.spin_lines = QSpinBox()
        self.spin_lines.setRange(1, 3)
        self.spin_lines.setValue(self.config.max_lines)
        self.spin_lines.valueChanged.connect(self._on_change)
        f_mode.addRow("同時保留句數：", self.spin_lines)

        self.chk_auto_track = QCheckBox("自動追蹤 Chrome 視窗")
        self.chk_auto_track.setChecked(self.config.auto_track_chrome)
        self.chk_auto_track.stateChanged.connect(self._on_change)
        f_mode.addRow("", self.chk_auto_track)

        self.chk_lock_video = QCheckBox("鎖定在影片中央下方")
        self.chk_lock_video.setChecked(self.config.lock_video_bottom_center)
        self.chk_lock_video.stateChanged.connect(self._on_change)
        f_mode.addRow("", self.chk_lock_video)

        self.chk_hide_other = QCheckBox("切換到非直播視窗時自動隱藏字幕")
        self.chk_hide_other.setChecked(self.config.hide_when_not_watching)
        self.chk_hide_other.stateChanged.connect(self._on_change)
        f_mode.addRow("", self.chk_hide_other)

        self.chk_click_through = QCheckBox("鎖定字幕點擊穿透")
        self.chk_click_through.setChecked(self.config.click_through)
        self.chk_click_through.stateChanged.connect(self._on_change)
        f_mode.addRow("", self.chk_click_through)

        self.chk_furigana = QCheckBox("顯示日文漢字假名標音")
        self.chk_furigana.setChecked(self.config.show_furigana)
        self.chk_furigana.stateChanged.connect(self._on_change)
        f_mode.addRow("", self.chk_furigana)

        self.chk_diarization = QCheckBox("多人連動說話者自動標示")
        self.chk_diarization.setChecked(self.config.enable_diarization)
        self.chk_diarization.stateChanged.connect(self._on_change)
        f_mode.addRow("", self.chk_diarization)

        layout.addWidget(g_mode)

        g_prof = QGroupBox("全螢幕與視窗模式字體與高度")
        f_prof = QFormLayout(g_prof)

        self.spin_win_zh = QSpinBox()
        self.spin_win_zh.setRange(12, 60)
        self.spin_win_zh.setValue(self.config.windowed_profile.zh_font_size)
        self.spin_win_zh.valueChanged.connect(self._on_change)

        self.spin_win_jp = QSpinBox()
        self.spin_win_jp.setRange(10, 44)
        self.spin_win_jp.setValue(self.config.windowed_profile.jp_font_size)
        self.spin_win_jp.valueChanged.connect(self._on_change)

        self.spin_win_margin = QSpinBox()
        self.spin_win_margin.setRange(0, 260)
        self.spin_win_margin.setValue(max(0, min(260, self.config.windowed_profile.bottom_margin)))
        self.spin_win_margin.valueChanged.connect(self._on_change)

        win_row = QHBoxLayout()
        win_row.addWidget(QLabel("中文"))
        win_row.addWidget(self.spin_win_zh)
        win_row.addWidget(QLabel("日文"))
        win_row.addWidget(self.spin_win_jp)
        win_row.addWidget(QLabel("距底部"))
        win_row.addWidget(self.spin_win_margin)
        f_prof.addRow("視窗模式：", win_row)

        self.spin_fs_zh = QSpinBox()
        self.spin_fs_zh.setRange(14, 60)
        self.spin_fs_zh.setValue(self.config.fullscreen_profile.zh_font_size)
        self.spin_fs_zh.valueChanged.connect(self._on_change)

        self.spin_fs_jp = QSpinBox()
        self.spin_fs_jp.setRange(10, 44)
        self.spin_fs_jp.setValue(self.config.fullscreen_profile.jp_font_size)
        self.spin_fs_jp.valueChanged.connect(self._on_change)

        self.spin_fs_margin = QSpinBox()
        self.spin_fs_margin.setRange(0, 300)
        self.spin_fs_margin.setValue(max(0, min(300, self.config.fullscreen_profile.bottom_margin)))
        self.spin_fs_margin.valueChanged.connect(self._on_change)

        fs_row = QHBoxLayout()
        fs_row.addWidget(QLabel("中文"))
        fs_row.addWidget(self.spin_fs_zh)
        fs_row.addWidget(QLabel("日文"))
        fs_row.addWidget(self.spin_fs_jp)
        fs_row.addWidget(QLabel("距底部"))
        fs_row.addWidget(self.spin_fs_margin)
        f_prof.addRow("全螢幕模式：", fs_row)

        layout.addWidget(g_prof)
        layout.addStretch()
        return w

    def refresh_audio_devices(self) -> None:
        prev_loading = self._loading
        self._loading = True
        self.combo_device.clear()
        # 第一項「自動」即僅擷取 Chrome 音訊（自動排除遊戲與 Discord）
        self.combo_device.addItem("自動", ("chrome_only", None))

        self._devices = list_loopback_devices()
        selected_idx = 0
        for i, d in enumerate(self._devices, start=1):
            self.combo_device.addItem(_clean_device_name(d.name), ("system", d.index))
            if self.config.audio_mode == "system" and self.config.audio_device_index == d.index:
                selected_idx = i
        self.combo_device.setCurrentIndex(selected_idx)
        self._loading = prev_loading

    def refresh_ollama_models(self) -> None:
        prev_loading = self._loading
        self._loading = True
        self.combo_ollama.clear()
        installed = list_ollama_models(self.config.ollama_url)
        models = installed if installed else [self.config.ollama_model]
        for m in models:
            self.combo_ollama.addItem(m, m)
        idx = self.combo_ollama.findData(self.config.ollama_model)
        if idx >= 0:
            self.combo_ollama.setCurrentIndex(idx)
        elif installed:
            # 若本機沒有預設模型，自動選用使用者已安裝的第一個 Ollama 模型
            self.combo_ollama.setCurrentIndex(0)
            self.config.ollama_model = installed[0]
        self._loading = prev_loading

    def set_running_state(self, running: bool, paused: bool = False) -> None:
        if running:
            self.btn_start.setText("■ 停止翻譯")
            self.btn_start.setObjectName("danger")
            self.btn_pause.setEnabled(True)
            self.btn_pause.setText("▶ 繼續" if paused else "⏸ 暫停")
        else:
            self.btn_start.setText("▶ 啟動即時字幕")
            self.btn_start.setObjectName("")
            self.btn_pause.setEnabled(False)
            self.btn_pause.setText("⏸ 暫停")
        self.btn_start.style().unpolish(self.btn_start)
        self.btn_start.style().polish(self.btn_start)

    def set_status(self, text: str) -> None:
        self.status_label.setText(f"狀態：{text}")

    def set_click_through_checked(self, checked: bool) -> None:
        prev = self._loading
        self._loading = True
        self.chk_click_through.setChecked(checked)
        self._loading = prev

    def sync_profiles_from_config(self) -> None:
        prev = self._loading
        self._loading = True
        self.chk_lock_video.setChecked(self.config.lock_video_bottom_center)
        self.spin_win_zh.setValue(self.config.windowed_profile.zh_font_size)
        self.spin_win_jp.setValue(self.config.windowed_profile.jp_font_size)
        self.spin_win_margin.setValue(max(0, min(260, self.config.windowed_profile.bottom_margin)))
        self.spin_fs_zh.setValue(self.config.fullscreen_profile.zh_font_size)
        self.spin_fs_jp.setValue(self.config.fullscreen_profile.jp_font_size)
        self.spin_fs_margin.setValue(max(0, min(300, self.config.fullscreen_profile.bottom_margin)))
        self._loading = prev

    def _sync_backend_visibility(self) -> None:
        is_cloud = self.combo_backend.currentData() == "cloud_api"
        self.lbl_ollama.setVisible(not is_cloud)
        self.ollama_row_widget.setVisible(not is_cloud)
        for w in (
            self.lbl_cloud_url,
            self.edit_cloud_url,
            self.lbl_cloud_key,
            self.edit_cloud_key,
            self.lbl_cloud_model,
            self.edit_cloud_model,
        ):
            w.setVisible(is_cloud)

    def _on_backend_changed(self) -> None:
        self._sync_backend_visibility()
        self._on_change()

    def _on_change(self) -> None:
        if self._loading:
            return
        dev_data = self.combo_device.currentData()
        if isinstance(dev_data, tuple) and len(dev_data) == 2:
            self.config.audio_mode, self.config.audio_device_index = dev_data
        self.config.whisper_model = self.combo_whisper.currentData()
        self.config.translator_backend = self.combo_backend.currentData()
        self.config.ollama_model = self.combo_ollama.currentData()
        self.config.cloud_api_url = self.edit_cloud_url.text().strip()
        self.config.cloud_api_key = self.edit_cloud_key.text().strip()
        self.config.cloud_api_model = self.edit_cloud_model.text().strip()
        self.config.context_sentences = self.spin_ctx.value()

        self.config.display_mode = self.combo_display_mode.currentData()
        self.config.max_lines = self.spin_lines.value()
        self.config.auto_track_chrome = self.chk_auto_track.isChecked()
        self.config.lock_video_bottom_center = self.chk_lock_video.isChecked()
        self.config.hide_when_not_watching = self.chk_hide_other.isChecked()
        self.config.click_through = self.chk_click_through.isChecked()
        self.config.show_furigana = self.chk_furigana.isChecked()
        self.config.enable_diarization = self.chk_diarization.isChecked()

        self.config.windowed_profile.zh_font_size = self.spin_win_zh.value()
        self.config.windowed_profile.jp_font_size = self.spin_win_jp.value()
        self.config.windowed_profile.bottom_margin = self.spin_win_margin.value()

        self.config.fullscreen_profile.zh_font_size = self.spin_fs_zh.value()
        self.config.fullscreen_profile.jp_font_size = self.spin_fs_jp.value()
        self.config.fullscreen_profile.bottom_margin = self.spin_fs_margin.value()

        self.config.save()
        self.config_updated.emit()
