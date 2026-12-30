"""深色主題控制與設定視窗（極簡介面、三層單選圓點、清晰上下箭頭、下拉自動重整）。"""
from __future__ import annotations

import re
from typing import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.audio_capture import AudioDeviceInfo, list_loopback_devices
from app.config import BASE_DIR, AppConfig
from app.translator import list_ollama_models

_LOOPBACK_TAG_RE = re.compile(r"\s*\[Loopback\]\s*", re.IGNORECASE)


def _clean_device_name(name: str) -> str:
    return _LOOPBACK_TAG_RE.sub("", name).strip()


class AutoRefreshComboBox(QComboBox):
    """點開下拉選單時自動重新掃描清單（不需額外放重整按鈕）。"""

    def __init__(self, on_before_popup: Callable[[], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_before_popup = on_before_popup

    def showPopup(self) -> None:  # noqa: N802
        self._on_before_popup()
        super().showPopup()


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
        self.resize(510, 490)
        up_svg = (BASE_DIR / "app" / "icons" / "arrow_up.svg").as_posix()
        down_svg = (BASE_DIR / "app" / "icons" / "arrow_down.svg").as_posix()
        self.setStyleSheet(
            f"""
            QWidget {{ background-color: #131620; color: #E5E7EB; font-family: 'Microsoft JhengHei UI'; font-size: 13px; }}
            QTabWidget::pane {{ border: 1px solid #2A3042; border-radius: 6px; padding: 6px; }}
            QTabBar::tab {{
                background: #1C2030; color: #9CA3AF; padding: 8px 18px;
                border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px;
            }}
            QTabBar::tab:selected {{ background: #2563EB; color: white; font-weight: 600; }}
            QGroupBox {{
                border: 1px solid #2A3042; border-radius: 6px; margin-top: 10px;
                padding: 12px 10px 10px 10px; font-weight: 600; color: #93C5FD;
            }}
            QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; }}
            QComboBox, QLineEdit {{
                background-color: #1C2030; border: 1px solid #374151; border-radius: 5px;
                padding: 5px 8px; color: #F9FAFB;
            }}
            /* SpinBox / DoubleSpinBox：使用向量 SVG 呈現清晰向上/向下箭頭 */
            QSpinBox, QDoubleSpinBox {{
                background-color: #1C2030; border: 1px solid #4B5563; border-radius: 5px;
                padding: 4px 24px 4px 8px; color: #F9FAFB; min-height: 22px;
            }}
            QSpinBox::up-button, QDoubleSpinBox::up-button {{
                subcontrol-origin: border; subcontrol-position: top right;
                width: 22px; background-color: #2D364D; border-left: 1px solid #4B5563;
                border-bottom: 1px solid #4B5563; border-top-right-radius: 4px;
            }}
            QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover {{ background-color: #3B82F6; }}
            QSpinBox::down-button, QDoubleSpinBox::down-button {{
                subcontrol-origin: border; subcontrol-position: bottom right;
                width: 22px; background-color: #2D364D; border-left: 1px solid #4B5563;
                border-bottom-right-radius: 4px;
            }}
            QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{ background-color: #3B82F6; }}
            QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
                image: url("{up_svg}");
                width: 10px; height: 10px;
            }}
            QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
                image: url("{down_svg}");
                width: 10px; height: 10px;
            }}
            /* 三層結構單選按鈕：外框圓圈 → 淺底色 → 中央黑色實心點 */
            QRadioButton {{ spacing: 8px; color: #F3F4F6; }}
            QRadioButton::indicator {{
                width: 16px; height: 16px; border-radius: 9px;
                border: 2px solid #9CA3AF; background-color: #1C2030;
            }}
            QRadioButton::indicator:hover {{ border: 2px solid #60A5FA; }}
            QRadioButton::indicator:checked {{
                border: 2px solid #3B82F6;
                background: qradialgradient(
                    cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
                    stop:0 #111827, stop:0.42 #111827, stop:0.48 #FFFFFF, stop:1 #FFFFFF
                );
            }}
            QPushButton {{
                background-color: #2563EB; color: white; border: none;
                border-radius: 6px; padding: 7px 14px; font-weight: 600;
            }}
            QPushButton:hover {{ background-color: #1D4ED8; }}
            QPushButton#secondary {{ background-color: #374151; font-weight: 500; }}
            QPushButton#secondary:hover {{ background-color: #4B5563; }}
            QPushButton#danger {{ background-color: #DC2626; }}
            QPushButton#danger:hover {{ background-color: #B91C1C; }}
            QLabel#status {{
                background-color: #1C2030; border: 1px solid #2A3042; border-radius: 6px;
                padding: 8px 10px; color: #A7F3D0;
            }}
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

        # 1. 擷取音訊裝置（展開下拉自動重整，無重整按鈕）
        self.combo_device = AutoRefreshComboBox(self.refresh_audio_devices)
        self.combo_device.currentIndexChanged.connect(self._on_change)
        form.addRow("擷取音訊裝置：", self.combo_device)

        # 2. 語音辨識模型（large-v3-turbo / large-v3 / sensevoice-small，支援熱切換）
        self.combo_whisper = QComboBox()
        for m in ("large-v3-turbo", "large-v3", "sensevoice-small"):
            self.combo_whisper.addItem(m, m)
        w_idx = self.combo_whisper.findData(self.config.whisper_model)
        self.combo_whisper.setCurrentIndex(max(0, w_idx))
        self.combo_whisper.currentIndexChanged.connect(self._on_change)
        form.addRow("語音辨識模型：", self.combo_whisper)

        # 2B. 辨識語言（自動依直播標題與語音切換 / 手動鎖定日文或英文）
        self.combo_lang = QComboBox()
        for label, val in (("自動", "auto"), ("日文", "ja"), ("英文", "en")):
            self.combo_lang.addItem(label, val)
        l_idx = self.combo_lang.findData(self.config.asr_language)
        self.combo_lang.setCurrentIndex(max(0, l_idx))
        self.combo_lang.currentIndexChanged.connect(self._on_change)
        form.addRow("辨識語言：", self.combo_lang)

        # 3. 上下文記憶句數
        self.spin_ctx = QSpinBox()
        self.spin_ctx.setRange(0, 8)
        self.spin_ctx.setValue(self.config.context_sentences)
        self.spin_ctx.valueChanged.connect(self._on_change)
        form.addRow("上下文記憶句數：", self.spin_ctx)

        # 4. 斷句延遲（放在上下文記憶句數正下方，0.20 ~ 1.00 秒自由調整）
        self.spin_vad_delay = QDoubleSpinBox()
        self.spin_vad_delay.setRange(0.20, 1.00)
        self.spin_vad_delay.setSingleStep(0.05)
        self.spin_vad_delay.setDecimals(2)
        self.spin_vad_delay.setSuffix(" 秒")
        self.spin_vad_delay.setValue(self.config.vad_silence_sec)
        self.spin_vad_delay.valueChanged.connect(self._on_change)
        form.addRow("斷句延遲：", self.spin_vad_delay)

        # 3. 翻譯引擎：三層圓點單選（本機 Ollama / 雲端 API）
        backend_row = QHBoxLayout()
        self.radio_ollama = QRadioButton("本機 Ollama")
        self.radio_cloud = QRadioButton("雲端 API")
        self.backend_group = QButtonGroup(self)
        self.backend_group.addButton(self.radio_ollama)
        self.backend_group.addButton(self.radio_cloud)
        if self.config.translator_backend == "cloud_api":
            self.radio_cloud.setChecked(True)
        else:
            self.radio_ollama.setChecked(True)
        self.radio_ollama.toggled.connect(self._on_backend_changed)
        backend_row.addWidget(self.radio_ollama)
        backend_row.addWidget(self.radio_cloud)
        backend_row.addStretch()
        form.addRow("翻譯引擎：", backend_row)

        # 4A. 本機 Ollama 模型（展開下拉自動重整，無重整按鈕）
        self.combo_ollama = AutoRefreshComboBox(self.refresh_ollama_models)
        self.combo_ollama.currentIndexChanged.connect(self._on_change)
        self.lbl_ollama = QLabel("Ollama 翻譯模型：")
        form.addRow(self.lbl_ollama, self.combo_ollama)

        # 4B. 雲端 API 設定（選雲端 API 時顯示）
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
        self.combo_display_mode.addItem("僅原文", "jp_only")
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
        win_row.addWidget(QLabel("原文"))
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
        fs_row.addWidget(QLabel("原文"))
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
        is_cloud = self.radio_cloud.isChecked()
        self.lbl_ollama.setVisible(not is_cloud)
        self.combo_ollama.setVisible(not is_cloud)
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
        self.config.asr_language = self.combo_lang.currentData()
        self.config.vad_silence_sec = round(self.spin_vad_delay.value(), 2)
        self.config.translator_backend = "cloud_api" if self.radio_cloud.isChecked() else "ollama"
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

        self.config.windowed_profile.zh_font_size = self.spin_win_zh.value()
        self.config.windowed_profile.jp_font_size = self.spin_win_jp.value()
        self.config.windowed_profile.bottom_margin = self.spin_win_margin.value()

        self.config.fullscreen_profile.zh_font_size = self.spin_fs_zh.value()
        self.config.fullscreen_profile.jp_font_size = self.spin_fs_jp.value()
        self.config.fullscreen_profile.bottom_margin = self.spin_fs_margin.value()

        self.config.save()
        self.config_updated.emit()
