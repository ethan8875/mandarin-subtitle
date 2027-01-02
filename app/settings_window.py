"""Sumi-Studio (墨石播控) 控制與設定面板：Win11 無縫深色標題列、膠囊導覽、無框卡片與平滑開關。"""
from __future__ import annotations

import os
import re
import webbrowser
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from app.audio_capture import list_loopback_devices as ldev
from app.config import BASE_DIR
from app.local_llm import is_embedded_ready, is_vtuber_patch_available
from app.theme import (
    ACCENT, ACCENT_HOV, ACCENT_PRS, BD_CTRL, BD_HAIR, BD_HOVER, BG_CANVAS, BG_CARD,
    BG_CTRL, BG_DEEP, BG_HOVER, BG_PRESS, FONT_MONO, FONT_UI, LIVE_BG, LIVE_TXT, PAUSE_BG, PAUSE_TXT, STOP_BG, STOP_HOV,
    TXT_DIS, TXT_MUTED, TXT_ON_ACC, TXT_PRI, TXT_SEC,
    SegmentedControl, SettingCard, StatusDot, ToggleSwitch, apply_win11_chrome, svg_icon,
)
from app.translator import list_ollama_models as lol
from app.version import APP_VERSION
from app.window_tracker import clean_stream_title as clean_win_title, list_active_video_windows as lwin

_LP = re.compile(r"\s*\[Loopback\]\s*", re.I)
_TEL = re.compile(r"(ASR\s+\d+ms\s*\+\s*翻譯\s+\d+ms)")


def _gd(fn):
    def w(s, *a):
        p, s._ld = s._ld, True
        try:
            return fn(s, *a)
        finally:
            s._ld = p
    return w


class AutoRefreshComboBox(QComboBox):
    def __init__(self, fn, parent=None) -> None:
        super().__init__(parent)
        self._f = fn

    def showPopup(self) -> None:
        self._f()
        super().showPopup()


class SettingsWindow(QWidget):
    start_stop_requested = Signal()
    pause_requested = Signal()
    config_updated = Signal()
    open_history_requested = Signal()
    toggle_overlay_requested = Signal()
    update_requested = Signal(object)

    def __init__(self, cfg) -> None:
        super().__init__()
        self.config, self._ld, self._b, self._ps, self._dwm, self._ext_connected = cfg, True, [], [], False, None
        self._update_info = None
        self.setWindowTitle("Stream Caption — 控制與設定面板")
        self.setMinimumSize(540, 560)
        self.resize(580, 748)

        up = (BASE_DIR / "app/icons/arrow_up.svg").as_posix()
        dn = (BASE_DIR / "app/icons/arrow_down.svg").as_posix()
        self.setStyleSheet(f"""
            QWidget {{ background:{BG_CANVAS}; color:{TXT_PRI}; font-family:{FONT_UI}; font-size:13px; }}
            QScrollArea, QScrollArea > QWidget > QWidget {{ background:transparent; border:none; }}
            QScrollBar:vertical {{ background:transparent; width:6px; margin:2px 0; }}
            QScrollBar::handle:vertical {{ background:{BD_CTRL}; border-radius:3px; min-height:24px; }}
            QScrollBar::handle:vertical:hover {{ background:{BD_HOVER}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
            QFrame#header {{ background:{BG_CARD}; border-bottom:1px solid {BD_HAIR}; }}
            QFrame#footer {{ background:{BG_CARD}; border-top:1px solid {BD_HAIR}; }}
            QFrame#card {{ background:{BG_CARD}; border:1px solid {BD_HAIR}; border-radius:10px; }}
            QFrame#sep {{ background:{BD_HAIR}; border:none; }}
            QLabel {{ background:transparent; }}
            QLabel#secHdr {{ color:{TXT_MUTED}; font-size:11px; font-weight:600; padding-left:4px; }}
            QLabel#rowTitle {{ color:{TXT_PRI}; font-size:13px; font-weight:500; }}
            QLabel#rowSub {{ color:{TXT_MUTED}; font-size:11px; }}
            QLabel#stMain {{ color:{TXT_PRI}; font-size:13px; font-weight:600; }}
            QLabel#stTel {{ color:{TXT_MUTED}; font-family:{FONT_MONO}; font-size:11px; }}
            QLabel#kbd {{ background:{BG_CTRL}; color:{TXT_SEC}; border:1px solid {BD_CTRL}; border-bottom:2px solid {BG_DEEP};
                          border-radius:4px; padding:1px 6px; font-family:{FONT_MONO}; font-size:11px; }}
            QLabel#hkLbl {{ color:{TXT_MUTED}; font-size:11px; }}
            QLabel#dimLbl {{ color:{TXT_SEC}; font-size:12px; }}
            QLabel#embOk {{ background:{LIVE_BG}; color:{LIVE_TXT}; border:1px solid {BD_CTRL}; border-radius:6px; padding:4px 10px; font-family:{FONT_MONO}; font-size:11px; font-weight:600; }}
            QLabel#embDl {{ background:{PAUSE_BG}; color:{PAUSE_TXT}; border:1px solid {BD_CTRL}; border-radius:6px; padding:4px 10px; font-family:{FONT_MONO}; font-size:11px; font-weight:600; }}
            QComboBox, QLineEdit, QAbstractSpinBox {{
                background:{BG_CTRL}; color:{TXT_PRI}; border:1px solid {BD_CTRL}; border-radius:7px;
                padding:5px 10px; min-height:20px; selection-background-color:{ACCENT};
            }}
            QComboBox {{ padding-right:26px; }}
            QComboBox:hover, QLineEdit:hover, QAbstractSpinBox:hover {{ border-color:{BD_HOVER}; background:{BG_HOVER}; }}
            QComboBox:focus, QLineEdit:focus, QAbstractSpinBox:focus {{ border-color:{ACCENT_HOV}; }}
            QComboBox::drop-down {{ border:none; width:24px; }}
            QComboBox::down-arrow {{ image:url("{dn}"); width:12px; height:12px; }}
            QComboBox QAbstractItemView {{
                background:{BG_CARD}; color:{TXT_PRI}; border:1px solid {BD_CTRL}; border-radius:6px;
                selection-background-color:{BG_HOVER}; selection-color:{TXT_PRI}; outline:0; padding:4px;
            }}
            QAbstractSpinBox {{ padding-right:24px; font-family:{FONT_MONO}; font-size:12px; }}
            QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
                subcontrol-origin:border; width:20px; background:transparent; border-left:1px solid {BD_HAIR};
            }}
            QAbstractSpinBox::up-button {{ subcontrol-position:top right; border-top-right-radius:6px; }}
            QAbstractSpinBox::down-button {{ subcontrol-position:bottom right; border-bottom-right-radius:6px; }}
            QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background:{BG_HOVER}; }}
            QAbstractSpinBox::up-arrow {{ image:url("{up}"); width:10px; height:10px; }}
            QAbstractSpinBox::down-arrow {{ image:url("{dn}"); width:10px; height:10px; }}
            QPushButton {{
                background:{BG_CTRL}; color:{TXT_PRI}; border:1px solid {BD_CTRL}; border-radius:7px;
                padding:6px 12px; font-weight:500;
            }}
            QPushButton:hover {{ background:{BG_HOVER}; border-color:{BD_HOVER}; }}
            QPushButton:pressed {{ background:{BG_PRESS}; }}
            QPushButton:disabled {{ color:{TXT_DIS}; border-color:{BD_HAIR}; background:{BG_CARD}; }}
            QPushButton#primary {{ background:{ACCENT}; color:{TXT_ON_ACC}; border:1px solid {ACCENT_HOV}; font-weight:600; }}
            QPushButton#primary:hover {{ background:{ACCENT_HOV}; }}
            QPushButton#primary:pressed {{ background:{ACCENT_PRS}; }}
            QPushButton#danger {{ background:{STOP_BG}; color:{TXT_ON_ACC}; border:1px solid {STOP_HOV}; font-weight:600; }}
            QPushButton#danger:hover {{ background:{STOP_HOV}; }}
            QPushButton#iconBtn {{ padding:6px 8px; }}
            QPushButton#extBtn {{ padding:3px 9px; font-size:11px; border-radius:6px; }}
            QLabel#verLbl {{ color:{TXT_MUTED}; font-family:{FONT_MONO}; font-size:11px; }}
            QPushButton#updBtn {{
                background:{ACCENT}; color:{TXT_ON_ACC}; border:1px solid {ACCENT_HOV};
                border-radius:11px; padding:2px 9px; font-size:11px; font-weight:600;
            }}
            QPushButton#updBtn:hover {{ background:{ACCENT_HOV}; border-color:{PAUSE_TXT}; }}
            QPushButton#updBtn:pressed {{ background:{ACCENT_PRS}; }}
            QPushButton#updBtn:disabled {{ background:{PAUSE_BG}; color:{PAUSE_TXT}; border-color:{BD_CTRL}; }}
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())

        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(20, 14, 20, 12)
        bl.setSpacing(12)

        self._nav = SegmentedControl([("辨識與翻譯", 0), ("字幕與追蹤", 1)], compact=False)
        self._stack = QStackedWidget()
        self._stack.addWidget(self._wrap_scroll(self._build_ai_page()))
        self._stack.addWidget(self._wrap_scroll(self._build_display_page()))
        self._nav.changed.connect(self._stack.setCurrentIndex)
        bl.addWidget(self._nav)
        bl.addWidget(self._stack, 1)
        root.addWidget(body, 1)
        root.addWidget(self._build_footer())
        self._ld = False

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not self._dwm:
            self._dwm = True
            apply_win11_chrome(self, caption=BG_CARD)

    def _build_header(self) -> QFrame:
        hdr = QFrame()
        hdr.setObjectName("header")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(20, 14, 20, 14)
        hl.setSpacing(10)

        self._dot = StatusDot()
        hl.addWidget(self._dot, 0, Qt.AlignmentFlag.AlignVCenter)

        tl = QVBoxLayout()
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(2)
        self._st_main = QLabel("待機中 · 就緒")
        self._st_main.setObjectName("stMain")
        self._st_tel = QLabel("尚未啟動即時字幕")
        self._st_tel.setObjectName("stTel")
        self._st_tel.setMinimumWidth(0)
        tl.addWidget(self._st_main)
        tl.addWidget(self._st_tel)
        hl.addLayout(tl, 1)

        self._bs = QPushButton(" 啟動字幕")
        self._bs.setObjectName("primary")
        self._bs.setIcon(svg_icon("play", TXT_ON_ACC, 14))
        self._bs.setIconSize(QSize(14, 14))
        self._bs.setCursor(Qt.CursorShape.PointingHandCursor)
        self._bs.clicked.connect(self.start_stop_requested)

        self._bp = QPushButton()
        self._bp.setObjectName("iconBtn")
        self._bp.setIcon(svg_icon("pause", TXT_PRI, 15))
        self._bp.setToolTip("暫停 / 繼續")
        self._bp.setEnabled(False)
        self._bp.setCursor(Qt.CursorShape.PointingHandCursor)
        self._bp.clicked.connect(self.pause_requested)

        bh = QPushButton()
        bh.setObjectName("iconBtn")
        bh.setIcon(svg_icon("history", TXT_SEC, 15))
        bh.setToolTip("開啟字幕歷史紀錄")
        bh.setCursor(Qt.CursorShape.PointingHandCursor)
        bh.clicked.connect(self.open_history_requested)

        be = QPushButton()
        be.setObjectName("iconBtn")
        be.setIcon(svg_icon("eye", TXT_SEC, 15))
        be.setToolTip("顯示 / 隱藏懸浮字幕")
        be.setCursor(Qt.CursorShape.PointingHandCursor)
        be.clicked.connect(self.toggle_overlay_requested)

        for b in (self._bs, self._bp, bh, be):
            b.setFixedHeight(32)
            hl.addWidget(b)
        return hdr

    def _build_footer(self) -> QFrame:
        ft = QFrame()
        ft.setObjectName("footer")
        fl = QHBoxLayout(ft)
        fl.setContentsMargins(16, 9, 16, 9)
        fl.setSpacing(10)
        c = self.config
        for key, lbl in ((c.hotkey_toggle_pause, "暫停/繼續"), (c.hotkey_toggle_hide, "顯隱字幕"), (c.hotkey_toggle_lock, "點擊穿透")):
            item = QHBoxLayout()
            item.setSpacing(4)
            kb = QLabel(key)
            kb.setObjectName("kbd")
            tx = QLabel(lbl)
            tx.setObjectName("hkLbl")
            item.addWidget(kb)
            item.addWidget(tx)
            fl.addLayout(item)
        fl.addStretch()

        self._lbl_ver = QLabel(APP_VERSION)
        self._lbl_ver.setObjectName("verLbl")
        fl.addWidget(self._lbl_ver)

        self._btn_upd = QPushButton()
        self._btn_upd.setObjectName("updBtn")
        self._btn_upd.setFixedHeight(22)
        self._btn_upd.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_upd.setVisible(False)
        self._btn_upd.clicked.connect(self._on_update_clicked)
        fl.addWidget(self._btn_upd)
        self._footer = ft
        return ft

    def _wrap_scroll(self, inner: QWidget) -> QScrollArea:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setWidget(inner)
        return sc

    def _sec(self, lay: QVBoxLayout, text: str) -> SettingCard:
        lb = QLabel(text)
        lb.setObjectName("secHdr")
        lay.addWidget(lb)
        card = SettingCard()
        lay.addWidget(card)
        return card

    def _bn(self, sig, o, k, g) -> None:
        sig.connect(self._chg)
        self._b.append((o, k, g))

    def _sp(self, lo: int, hi: int, o, k: str, w: int = 76) -> QSpinBox:
        x = QSpinBox()
        x.setRange(lo, hi)
        x.setFixedWidth(w)
        x.setValue(getattr(o, k))
        self._bn(x.valueChanged, o, k, x.value)
        return x

    def _seg(self, spec: str, o, k: str, width: int) -> SegmentedControl:
        items = [(p[0], p[-1]) for p in (x.split(":") for x in spec.split("|"))]
        sg = SegmentedControl(items, compact=True)
        sg.setFixedWidth(width)
        sg.set_data(getattr(o, k), emit=False)
        self._bn(sg.changed, o, k, sg.current_data)
        return sg

    def _build_ai_page(self) -> QWidget:
        w, c = QWidget(), self.config
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 2, 2, 4)
        lay.setSpacing(8)

        c1 = self._sec(lay, "語音辨識")
        self._dev = AutoRefreshComboBox(self.refresh_audio_devices)
        self._dev.setFixedWidth(232)
        self._dev.currentIndexChanged.connect(self._chg)
        c1.add_row("擷取音訊來源", self._dev, "自動追蹤瀏覽器／播放器，排除遊戲與語音")

        sg_m = self._seg("自動:auto|日文:kotoba-whisper|英文:distil-whisper|CPU:sensevoice-small", c, "whisper_model", 232)
        c1.add_row("語音辨識模型", sg_m, "自動依直播語種切換特化模型")

        c1.add_row("上下文記憶句數", self._sp(0, 8, c, "context_sentences"), "保留前幾句協助語氣連貫")

        ds = QDoubleSpinBox()
        ds.setRange(0.20, 1.00)
        ds.setSingleStep(0.05)
        ds.setDecimals(2)
        ds.setSuffix(" 秒")
        ds.setFixedWidth(92)
        ds.setValue(c.vad_silence_sec)
        self._bn(ds.valueChanged, c, "vad_silence_sec", lambda: round(ds.value(), 2))
        c1.add_row("斷句靜音延遲", ds, "停頓多久後判定一句話結束")

        lay.addSpacing(4)
        self._tr_card = c2 = self._sec(lay, "翻譯引擎")
        self._sg_bk = SegmentedControl([("內建本機", "embedded"), ("外部 Ollama", "ollama"), ("雲端 API", "cloud_api")], compact=True)
        self._sg_bk.setFixedWidth(244)
        self._sg_bk.set_data(c.translator_backend, emit=False)
        self._sg_bk.changed.connect(self._on_bk)
        self._b.append((c, "translator_backend", self._sg_bk.current_data))
        c2.add_row("執行後端", self._sg_bk)

        has_exe, has_mod = is_embedded_ready()
        self._emb_badge = QLabel("Qwen3-4B · 已就緒" if (has_exe and has_mod) else "Qwen3-4B · 啟動時自動下載")
        self._emb_badge.setObjectName("embOk" if (has_exe and has_mod) else "embDl")
        self._row_emb = c2.add_row("內建翻譯模型", self._emb_badge, "免裝 Ollama，自動啟動並以 Vulkan GPU 加速")

        has_patch = is_vtuber_patch_available()
        self._sw_lora = ToggleSwitch(c.vtuber_lora_enabled and has_patch)
        self._sw_lora.setEnabled(has_patch)
        self._bn(
            self._sw_lora.toggled,
            c,
            "vtuber_lora_enabled",
            lambda: self._sw_lora.isChecked() if self._sw_lora.isEnabled() else c.vtuber_lora_enabled,
        )
        self._row_lora = c2.add_row(
            "VTuber 日文口語補丁",
            self._sw_lora,
            "掛載 patches/vtuber_jp/（更自然台灣口語與人名保留）" if has_patch else "未偵測到 patches/vtuber_jp/ 補丁檔",
            clickable_toggle=self._sw_lora if has_patch else None,
        )

        self._co = AutoRefreshComboBox(self.refresh_ollama_models)
        self._co.setFixedWidth(244)
        self._co.currentIndexChanged.connect(self._chg)
        self._b.append((c, "ollama_model", self._co.currentText))
        self._row_ol = c2.add_row("Ollama 模型", self._co, "點開下拉自動重整本機模型清單")

        self._rows_cl = []
        for title, k, ph in (
            ("API 網址", "cloud_api_url", ""),
            ("API Key", "cloud_api_key", "填入 Gemini / OpenAI / Groq API Key"),
            ("雲端模型", "cloud_api_model", ""),
        ):
            ed = QLineEdit(getattr(c, k))
            ed.setFixedWidth(244)
            ed.setCursorPosition(0)
            if ph:
                ed.setEchoMode(QLineEdit.EchoMode.Password)
                ed.setPlaceholderText(ph)
            self._bn(ed.textChanged, c, k, lambda e=ed: e.text().strip())
            self._rows_cl.append(c2.add_row(title, ed))

        lay.addStretch()
        self.refresh_audio_devices()
        self.refresh_ollama_models()
        self._sync_backend()
        return w

    def _build_display_page(self) -> QWidget:
        w, c = QWidget(), self.config
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 2, 2, 4)
        lay.setSpacing(8)

        c1 = self._sec(lay, "字幕顯示")
        c1.add_row("顯示內容", self._seg("雙語:both|僅繁中:zh_only|僅原文:jp_only", c, "display_mode", 210))
        c1.add_row("同時保留句數", self._sp(1, 3, c, "max_lines"), "畫面上同時顯示的字幕句數")

        lay.addSpacing(4)
        c2 = self._sec(lay, "視窗追蹤與互動")
        sw_tr = ToggleSwitch(c.auto_track_chrome)
        self._bn(sw_tr.toggled, c, "auto_track_chrome", sw_tr.isChecked)
        c2.add_row("自動追蹤影片視窗", sw_tr, "字幕自動跟隨瀏覽器或影片播放器移動與縮放", clickable_toggle=sw_tr)

        self._lv = ToggleSwitch(False)
        self._lv.setEnabled(False)
        self._bn(
            self._lv.toggled,
            c,
            "lock_video_bottom_center",
            lambda: self._lv.isChecked() if self._lv.isEnabled() else c.lock_video_bottom_center,
        )
        self._btn_ext = QPushButton("安裝擴充")
        self._btn_ext.setObjectName("extBtn")
        self._btn_ext.setFixedHeight(24)
        self._btn_ext.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_ext.setToolTip("開啟 extension 資料夾與 3 步免費安裝說明")
        self._btn_ext.clicked.connect(self._open_extension_folder)
        lv_ctrl = QWidget()
        lv_ctrl.setStyleSheet("background:transparent;")
        lv_hl = QHBoxLayout(lv_ctrl)
        lv_hl.setContentsMargins(0, 0, 0, 0)
        lv_hl.setSpacing(8)
        lv_hl.addWidget(self._btn_ext)
        lv_hl.addWidget(self._lv)
        self._row_lv = c2.add_row(
            "鎖定在影片中央下方",
            lv_ctrl,
            "未偵測到擴充功能（目前為手動拖曳模式）",
            clickable_toggle=self._lv,
        )
        self._lv_sub = self._row_lv.subtitle_label

        sw_hd = ToggleSwitch(c.hide_when_not_watching)
        self._bn(sw_hd.toggled, c, "hide_when_not_watching", sw_hd.isChecked)
        c2.add_row("切離無影片分頁自動隱藏", sw_hd, "開：切到首頁／無影片分頁立即隱藏清空；關：切換分頁仍保持顯示", clickable_toggle=sw_hd)

        self._ct = ToggleSwitch(c.click_through)
        self._bn(self._ct.toggled, c, "click_through", self._ct.isChecked)
        c2.add_row("鎖定字幕點擊穿透", self._ct, "開啟後滑鼠直接穿透至後方影片（Alt+L 切換）", clickable_toggle=self._ct)
        self.set_extension_connected(False)

        lay.addSpacing(4)
        c3 = self._sec(lay, "字體大小與底部留白")
        for title, pf, zlo, mhi in (("視窗模式", c.windowed_profile, 12, 260), ("全螢幕模式", c.fullscreen_profile, 14, 300)):
            box = QWidget()
            box.setStyleSheet("background:transparent;")
            rl = QHBoxLayout(box)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(6)
            for lbl, lo, hi, k in (("中文", zlo, 60, "zh_font_size"), ("原文", 10, 44, "jp_font_size"), ("距底", 0, mhi, "bottom_margin")):
                lb = QLabel(lbl)
                lb.setObjectName("dimLbl")
                sp = self._sp(lo, hi, pf, k, w=64)
                self._ps.append((sp, pf, k))
                rl.addWidget(lb)
                rl.addWidget(sp)
            c3.add_row(title, box)

        lay.addStretch()
        return w

    @_gd
    def refresh_audio_devices(self) -> None:
        cb, c = self._dev, self.config
        cb.clear()
        cb.addItem("自動（所有瀏覽器／播放器）", ("chrome_only", None, "auto"))
        sel, idx = 0, 1
        seen_apps: set[str] = set()
        for w in lwin(os.getpid()):
            seen_apps.add(w.process_name)
            app_lbl = w.process_name.replace(".exe", "")
            ttl = clean_win_title(w.title)[:18]
            cb.addItem(f"視窗：{app_lbl} ({ttl})" if ttl else f"視窗：{app_lbl}", ("chrome_only", None, w.process_name))
            if c.audio_mode == "chrome_only" and c.target_app == w.process_name:
                sel = idx
            idx += 1
        if c.audio_mode == "chrome_only" and c.target_app != "auto" and c.target_app not in seen_apps:
            cb.addItem(f"視窗：{c.target_app.replace('.exe', '')}", ("chrome_only", None, c.target_app))
            sel = idx
            idx += 1
        for d in ldev():
            cb.addItem(f"系統：{_LP.sub('', d.name).strip()}", ("system", d.index, "auto"))
            if c.audio_mode == "system" and c.audio_device_index == d.index:
                sel = idx
            idx += 1
        cb.setCurrentIndex(sel)

    @_gd
    def refresh_ollama_models(self) -> None:
        cb, c = self._co, self.config
        cb.clear()
        inst = lol(c.ollama_url)
        cb.addItems(inst or [c.ollama_model])
        if (i := cb.findText(c.ollama_model)) >= 0:
            cb.setCurrentIndex(i)
        elif inst:
            cb.setCurrentIndex(0)
            c.ollama_model = inst[0]

    def set_running_state(self, run: bool, paused: bool = False) -> None:
        self._bs.setText(" 停止翻譯" if run else " 啟動字幕")
        self._bs.setObjectName("danger" if run else "primary")
        self._bs.setIcon(svg_icon("stop" if run else "play", TXT_ON_ACC, 14))
        self._bp.setEnabled(run)
        self._bp.setIcon(svg_icon("play" if (run and paused) else "pause", TXT_PRI, 15))
        self._bp.setToolTip("繼續辨識" if (run and paused) else "暫停辨識")
        self._dot.set_state("paused" if (run and paused) else ("live" if run else "idle"))
        self._st_main.setText("已暫停" if (run and paused) else ("即時翻譯運行中" if run else "待機中 · 就緒"))
        st = self._bs.style()
        st.unpolish(self._bs)
        st.polish(self._bs)

    def _refresh_emb_badge(self) -> None:
        ok = all(is_embedded_ready())
        self._emb_badge.setText("Qwen3-4B · 已就緒" if ok else "Qwen3-4B · 啟動時自動下載")
        self._emb_badge.setObjectName("embOk" if ok else "embDl")
        st = self._emb_badge.style()
        st.unpolish(self._emb_badge)
        st.polish(self._emb_badge)

    def set_status(self, text: str) -> None:
        if any(k in text for k in ("失敗", "錯", "無:")):
            self._dot.set_state("error")
            self._st_main.setText("發生異常")
            self._st_tel.setText(text)
        elif "下載" in text or "套用更新" in text:
            self._dot.set_state("paused")
            self._st_main.setText("正在更新程式，請稍候..." if "更新" in text else "正在下載檔案，請稍候...")
            self._st_tel.setText(text)
        elif "更新完成" in text:
            self._dot.set_state("live")
            self._st_main.setText("更新完成，準備重啟")
            self._st_tel.setText(text)
        elif any(k in text for k in ("載入", "啟動內建", "準備內建", "切換(")):
            self._dot.set_state("paused")
            self._st_main.setText("正在初始化引擎...")
            self._st_tel.setText(text)
        elif (m := _TEL.search(text)):
            self._dot.set_state("live")
            self._st_main.setText("即時翻譯運行中")
            self._st_tel.setText(m.group(1).replace(" + ", " · "))
            self._refresh_emb_badge()
        elif "運行" in text:
            self._dot.set_state("live")
            self._st_main.setText("即時翻譯運行中")
            parts = [p.strip() for p in text.split("|") if p.strip()]
            self._st_tel.setText(" · ".join(parts[1:]) if len(parts) >= 2 else text)
            self._refresh_emb_badge()
        elif "暫停" in text:
            self._dot.set_state("paused")
            self._st_main.setText("已暫停")
            self._st_tel.setText("按 Alt+P 或上方按鈕繼續")
        elif "停止" in text:
            self._dot.set_state("idle")
            self._st_main.setText("待機中 · 就緒")
            self._st_tel.setText("已停止辨識")
        else:
            self._st_tel.setText(text)

    def show_update_available(self, info) -> None:
        self._update_info = info
        self._btn_upd.setText(f"更新 {info.tag}")
        notes = (getattr(info, "notes", "") or "").strip()
        if len(notes) > 400:
            notes = notes[:397].rstrip() + "..."
        tip = f"{getattr(info, 'name', '') or info.tag}\n{notes}".strip() if notes else f"點擊更新至 {info.tag}"
        self._btn_upd.setToolTip(tip)
        self._btn_upd.setEnabled(True)
        self._btn_upd.setVisible(True)

    def reset_update_button(self) -> None:
        if self._update_info is not None:
            self._btn_upd.setText(f"更新 {self._update_info.tag}")
            self._btn_upd.setEnabled(True)
            self._btn_upd.setVisible(True)

    def _on_update_clicked(self) -> None:
        info = self._update_info
        if info is None:
            return
        if not getattr(info, "update_zip_url", ""):
            url = getattr(info, "html_url", "")
            if url:
                webbrowser.open(url)
            return
        self._btn_upd.setEnabled(False)
        self._btn_upd.setText("更新中...")
        self.update_requested.emit(info)

    def _open_extension_folder(self) -> None:
        ext_dir = BASE_DIR / "extension"
        guide = ext_dir / "安裝說明.txt"
        try:
            if ext_dir.is_dir():
                os.startfile(str(ext_dir))
        except Exception:
            pass
        try:
            if guide.is_file():
                os.startfile(str(guide))
        except Exception:
            pass

    @_gd
    def set_extension_connected(self, connected: bool) -> None:
        conn = bool(connected)
        if self._ext_connected is conn:
            return
        self._ext_connected = conn
        self._lv.setEnabled(conn)
        self._lv.setChecked(bool(self.config.lock_video_bottom_center) if conn else False)
        self._lv.setCursor(Qt.CursorShape.PointingHandCursor if conn else Qt.CursorShape.ArrowCursor)
        self._row_lv.setCursor(Qt.CursorShape.PointingHandCursor if conn else Qt.CursorShape.ArrowCursor)
        if self._lv_sub is not None:
            self._lv_sub.setText(
                "已連線瀏覽器擴充功能 · 1px 精準鎖定影片底部"
                if conn
                else "未偵測到擴充功能（目前為手動拖曳模式）"
            )
        self._btn_ext.setVisible(not conn)

    @_gd
    def set_click_through_checked(self, v: bool) -> None:
        self._ct.setChecked(v)

    @_gd
    def sync_profiles_from_config(self) -> None:
        self._lv.setChecked(bool(self.config.lock_video_bottom_center) if self._lv.isEnabled() else False)
        for sp, pf, k in self._ps:
            sp.setValue(getattr(pf, k))

    def _sync_backend(self) -> None:
        bk = self._sg_bk.current_data()
        self._tr_card.set_row_visible(self._row_emb, bk == "embedded")
        self._tr_card.set_row_visible(self._row_lora, bk == "embedded")
        self._tr_card.set_row_visible(self._row_ol, bk == "ollama")
        for r in self._rows_cl:
            self._tr_card.set_row_visible(r, bk == "cloud_api")

    def _on_bk(self) -> None:
        self._sync_backend()
        self._chg()

    def _chg(self) -> None:
        if self._ld:
            return
        c = self.config
        if isinstance(d := self._dev.currentData(), tuple) and len(d) == 3:
            c.audio_mode, c.audio_device_index, c.target_app = d
        for o, k, g in self._b:
            setattr(o, k, g())
        c.save()
        self.config_updated.emit()
