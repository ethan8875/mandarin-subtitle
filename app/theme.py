"""Sumi-Studio (墨石播控) design tokens, Win11 DWM chrome, SVG icons & custom micro-interaction widgets."""
from __future__ import annotations

import ctypes, sys
from ctypes import wintypes

from PySide6.QtCore import Property, QByteArray, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

# --- Sumi-Studio Color Tokens (OKLCH warm charcoal + Washi ivory + Lacquered Shu-iro) ---
BG_DEEP = "#0E0E0D"
BG_CANVAS = "#121210"
BG_CARD = "#181815"
BG_CTRL = "#20201C"
BG_HOVER = "#292823"
BG_PRESS = "#33312B"
BD_HAIR = "#262521"
BD_CTRL = "#35332D"
BD_HOVER = "#4A473F"
TXT_PRI = "#EFECE6"
TXT_ON_ACC = "#F9F6F0"
TXT_SEC = "#B2ADA3"
TXT_MUTED = "#8C877E"
TXT_DIS = "#5B5851"
ACCENT = "#AA3F28"
ACCENT_HOV = "#BD4A31"
ACCENT_PRS = "#923420"
ACCENT_DOT = "#C94F35"
LIVE_DOT, LIVE_TXT, LIVE_BG = "#5CA878", "#8DC49F", "#202921"
PAUSE_DOT, PAUSE_TXT, PAUSE_BG = "#D49A45", "#DFB168", "#2F281B"
STOP_BG, STOP_HOV, ERR_TXT = "#9F3428", "#B23D2F", "#E58A7D"

FONT_UI = "'Segoe UI Variable Text', 'Microsoft JhengHei UI', sans-serif"
FONT_MONO = "'Cascadia Mono', 'Consolas', monospace"

_SVGS = {
    "play": '<path d="M4.8 3.2 L12.6 8 L4.8 12.8 Z"/>',
    "pause": '<line x1="5.5" y1="3.2" x2="5.5" y2="12.8"/><line x1="10.5" y1="3.2" x2="10.5" y2="12.8"/>',
    "stop": '<rect x="3.6" y="3.6" width="8.8" height="8.8" rx="1.6"/>',
    "history": '<circle cx="8" cy="8" r="5.6"/><polyline points="8 4.8 8 8 10.4 9.5"/>',
    "eye": '<path d="M1.8 8 C3.4 4.8 5.5 3.4 8 3.4 C10.5 3.4 12.6 4.8 14.2 8 C12.6 11.2 10.5 12.6 8 12.6 C5.5 12.6 3.4 11.2 1.8 8 Z"/><circle cx="8" cy="8" r="1.9"/>',
    "trash": '<polyline points="3 4.5 13 4.5"/><path d="M5.5 4.5 V3.2 C5.5 2.8 5.8 2.5 6.2 2.5 H9.8 C10.2 2.5 10.5 2.8 10.5 3.2 V4.5"/><path d="M4.2 4.5 L4.8 13 C4.8 13.4 5.2 13.7 5.6 13.7 H10.4 C10.8 13.7 11.2 13.4 11.2 13 L11.8 4.5"/>',
    "file": '<path d="M4 2.2 H9.4 L12.5 5.3 V13.2 C12.5 13.6 12.2 13.8 11.8 13.8 H4.2 C3.8 13.8 3.5 13.5 3.5 13.1 V2.9 C3.5 2.5 3.7 2.2 4 2.2 Z"/><polyline points="9.2 2.3 9.2 5.5 12.4 5.5"/>',
    "sub": '<rect x="2.2" y="3.2" width="11.6" height="9.6" rx="1.8"/><line x1="4.6" y1="8.6" x2="9.2" y2="8.6"/><line x1="4.6" y1="10.8" x2="11.4" y2="10.8"/>',
}


def _hex_to_colorref(hex_rgb: str) -> int:
    h = hex_rgb.lstrip("#")
    return (int(h[4:6], 16) << 16) | (int(h[2:4], 16) << 8) | int(h[0:2], 16)


def apply_win11_chrome(widget: QWidget, caption: str = BG_CANVAS, border: str = BD_CTRL, text: str = TXT_PRI) -> None:
    if sys.platform != "win32":
        return
    try:
        build = sys.getwindowsversion().build
        hwnd = wintypes.HWND(int(widget.winId()))
        dwm = ctypes.WinDLL("dwmapi")
        dark = wintypes.BOOL(1)
        if dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark)) != 0:
            dwm.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(dark), ctypes.sizeof(dark))
        if build >= 22000:
            for attr, val in ((33, 2), (35, _hex_to_colorref(caption)), (34, _hex_to_colorref(border)), (36, _hex_to_colorref(text))):
                v = wintypes.DWORD(val)
                dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:
        pass


def _render_svg(xml: str, size: int) -> QPixmap:
    px = QPixmap(size * 2, size * 2)
    px.setDevicePixelRatio(2.0)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    QSvgRenderer(QByteArray(xml.encode("utf-8"))).render(p, QRectF(0, 0, size, size))
    p.end()
    return px


def svg_icon(name: str, color: str = TXT_SEC, size: int = 15, dis_color: str = TXT_DIS) -> QIcon:
    body = _SVGS[name]
    tpl = '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="{c}" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">{b}</svg>'
    ic = QIcon()
    ic.addPixmap(_render_svg(tpl.format(c=color, b=body), size), QIcon.Mode.Normal)
    ic.addPixmap(_render_svg(tpl.format(c=dis_color, b=body), size), QIcon.Mode.Disabled)
    return ic


def create_brand_icon(size: int = 64, live: bool = True) -> QIcon:
    dot = f'<circle cx="47" cy="18" r="4.8" fill="{ACCENT_DOT}"/>' if live else ""
    xml = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
        f'<rect x="4" y="4" width="56" height="56" rx="15" fill="{BG_CARD}" stroke="{BD_CTRL}" stroke-width="2"/>'
        f'{dot}<rect x="15" y="29" width="23" height="5" rx="2.5" fill="{TXT_PRI}"/>'
        f'<rect x="15" y="39" width="34" height="5" rx="2.5" fill="{TXT_SEC}"/></svg>'
    )
    return QIcon(_render_svg(xml, size))


class StatusDot(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(12, 12)
        self._color = QColor(TXT_DIS)
        self._halo = False

    def set_state(self, state: str) -> None:
        cmap = {"live": (LIVE_DOT, True), "paused": (PAUSE_DOT, True), "error": (ERR_TXT, False)}
        col, self._halo = cmap.get(state, (TXT_DIS, False))
        self._color = QColor(col)
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        if self._halo:
            hc = QColor(self._color)
            hc.setAlpha(46)
            p.setBrush(hc)
            p.drawEllipse(QRectF(1, 1, 10, 10))
        p.setBrush(self._color)
        p.drawEllipse(QRectF(3, 3, 6, 6))


class ToggleSwitch(QAbstractButton):
    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._knob = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(40, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(self._animate)

    def _get_knob(self) -> float:
        return self._knob

    def _set_knob(self, v: float) -> None:
        self._knob = v
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._knob)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def setChecked(self, checked: bool) -> None:
        super().setChecked(checked)
        if self._anim.state() != QPropertyAnimation.State.Running:
            self._knob = 1.0 if checked else 0.0
            self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self._knob
        en = self.isEnabled()
        if en:
            off_c, on_c = QColor(BG_HOVER), QColor(ACCENT)
            tr_c = QColor(
                int(off_c.red() + (on_c.red() - off_c.red()) * t),
                int(off_c.green() + (on_c.green() - off_c.green()) * t),
                int(off_c.blue() + (on_c.blue() - off_c.blue()) * t),
            )
            bd_c = QColor(ACCENT_HOV if t > 0.5 else BD_CTRL)
            kb_c = QColor(TXT_ON_ACC if t > 0.5 else TXT_SEC)
        else:
            tr_c, bd_c, kb_c = QColor(BG_CTRL), QColor(BD_HAIR), QColor(TXT_DIS)
        p.setBrush(tr_c)
        p.setPen(QPen(bd_c, 1.0))
        p.drawRoundedRect(QRectF(0.5, 1.5, 39, 19), 9.5, 9.5)
        d = 13.0 + 1.2 * t
        x = 4.0 + t * (36.0 - d - 4.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(kb_c)
        p.drawEllipse(QRectF(x, (22.0 - d) / 2.0, d, d))


class SegmentedControl(QWidget):
    changed = Signal(int)

    def __init__(self, items: list[tuple[str, object]], compact: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._items = items
        self._idx = 0
        self._slide = 0.0
        self._compact = compact
        self.setFixedHeight(32 if compact else 36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed if compact else QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if compact:
            self.setFixedWidth(max(150, len(items) * 62))
        self._anim = QPropertyAnimation(self, b"slide", self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _get_slide(self) -> float:
        return self._slide

    def _set_slide(self, v: float) -> None:
        self._slide = v
        self.update()

    slide = Property(float, _get_slide, _set_slide)

    def current_data(self):
        return self._items[self._idx][1]

    def set_data(self, val, emit: bool = False) -> None:
        for i, (_, d) in enumerate(self._items):
            if d == val:
                self.set_index(i, emit=emit, animate=False)
                return

    def set_index(self, idx: int, emit: bool = True, animate: bool = True) -> None:
        idx = max(0, min(len(self._items) - 1, idx))
        if idx == self._idx and animate:
            return
        self._idx = idx
        if animate:
            self._anim.stop()
            self._anim.setStartValue(self._slide)
            self._anim.setEndValue(float(idx))
            self._anim.start()
        else:
            self._slide = float(idx)
            self.update()
        if emit:
            self.changed.emit(idx)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self._items:
            seg_w = (self.width() - 6) / len(self._items)
            self.set_index(int((e.position().x() - 3) // max(1.0, seg_w)))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h, n = self.width(), self.height(), max(1, len(self._items))
        p.setBrush(QColor(BG_DEEP))
        p.setPen(QPen(QColor(BD_HAIR), 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 8, 8)
        sw = (w - 6.0) / n
        px = 3.0 + self._slide * sw
        p.setBrush(QColor(BG_HOVER))
        p.setPen(QPen(QColor(BD_CTRL), 1.0))
        p.drawRoundedRect(QRectF(px, 3.0, sw, h - 6.0), 6, 6)
        f = QFont(self.font())
        f.setPixelSize(12 if self._compact else 13)
        for i, (lbl, _) in enumerate(self._items):
            f.setWeight(QFont.Weight.DemiBold if i == self._idx else QFont.Weight.Normal)
            p.setFont(f)
            p.setPen(QColor(TXT_PRI if i == self._idx else TXT_MUTED))
            p.drawText(QRectF(3.0 + i * sw, 0, sw, h), Qt.AlignmentFlag.AlignCenter, lbl)


class SettingCard(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        self._rows: list[tuple[QWidget, QFrame | None]] = []

    def add_row(self, title: str, control: QWidget, subtitle: str = "", clickable_toggle: ToggleSwitch | None = None) -> QWidget:
        sep = None
        if self._rows:
            sep = QFrame(self)
            sep.setObjectName("sep")
            sep.setFixedHeight(1)
            self._lay.addWidget(sep)
        row = _RowWidget(clickable_toggle, self)
        hl = QHBoxLayout(row)
        hl.setContentsMargins(16, 9, 16, 9)
        hl.setSpacing(12)
        tl = QVBoxLayout()
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(2)
        lb = QLabel(title)
        lb.setObjectName("rowTitle")
        lb.setMinimumWidth(0)
        tl.addWidget(lb)
        sb = None
        if subtitle:
            sb = QLabel(subtitle)
            sb.setObjectName("rowSub")
            sb.setWordWrap(True)
            sb.setMinimumWidth(0)
            tl.addWidget(sb)
        row.subtitle_label = sb
        hl.addLayout(tl, 1)
        hl.addWidget(control, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._lay.addWidget(row)
        self._rows.append((row, sep))
        return row

    def set_row_visible(self, row: QWidget, visible: bool) -> None:
        row.setVisible(visible)
        first_seen = False
        for r, sep in self._rows:
            vis = r.isVisible()
            if sep is not None:
                sep.setVisible(vis and first_seen)
            if vis:
                first_seen = True


class _RowWidget(QWidget):
    def __init__(self, toggle: ToggleSwitch | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._toggle = toggle
        if toggle is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, e) -> None:
        if self._toggle is not None and self._toggle.isEnabled() and e.button() == Qt.MouseButton.LeftButton:
            self._toggle.toggle()
            e.accept()
            return
        super().mousePressEvent(e)
