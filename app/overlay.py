"""電影／廣播級雙語懸浮字幕視窗：三段式柔影描邊、防跳動固定槽位、極簡磨砂膠囊手把。"""
from __future__ import annotations

import ctypes, re
from PySide6.QtCore import QPoint as Pt, QRectF, QSize, Qt as Q, Signal
from PySide6.QtGui import QColor as C, QCursor, QFont, QFontMetricsF, QPainter as P, QPainterPath as PP, QPen, QTextLayout, QTextOption
from PySide6.QtWidgets import QApplication as App, QSizeGrip, QSizePolicy as SP, QVBoxLayout, QWidget

_u, _AA, _TAA = ctypes.windll.user32, P.RenderHint.Antialiasing, P.RenderHint.TextAntialiasing
_LB, _NB = Q.MouseButton.LeftButton, Q.MouseButton.NoButton
_cl = lambda v, a, b: max(a, min(b, v))
_OV_STRIP = re.compile(r"<think>[\s\S]*?</think>|<think>[\s\S]*$|<\|[^|]+\|>", re.I)
_OV_BLOCK = re.compile(
    r"^(?:\[[^\]]{1,40}\]$|(?:HTTP\s+\d{3}|Traceback|Error:|Exception:|timed out|ConnectionRefused|WinError))"
    r"|(?:\[(?:錯|無API|內建|標題|名詞|前文|相關|本句|修正前句))",
    re.I,
)


def _safe_sub(text: str) -> str:
    t = _OV_STRIP.sub("", text or "").strip()
    return "" if (not t or _OV_BLOCK.search(t)) else t


class NineDotHandle(QWidget):
    """極簡磨砂膠囊拖曳手把（36x20px，6 點微陣列）。"""
    drag_started, drag_moved, drag_ended = Signal(Pt), Signal(Pt), Signal()

    def __init__(self, p: QWidget) -> None:
        super().__init__(p)
        self.setFixedSize(36, 20)
        self.setCursor(Q.CursorShape.SizeAllCursor)
        self.setToolTip("按住拖曳移動字幕位置")
        self._d = False

    def paintEvent(self, _) -> None:
        p = P(self)
        p.setRenderHint(_AA)
        bg = PP()
        bg.addRoundedRect(0.5, 0.5, self.width() - 1, self.height() - 1, 9.5, 9.5)
        p.fillPath(bg, C(24, 24, 21, 210))
        p.setPen(QPen(C(239, 236, 230, 56), 1.0))
        p.drawPath(bg)
        p.setPen(Q.PenStyle.NoPen)
        p.setBrush(C(239, 236, 230, 195))
        for r in range(2):
            for c in range(3):
                p.drawEllipse(QRectF(10.5 + c * 6.0, 6.2 + r * 5.2, 2.4, 2.4))

    def mousePressEvent(self, e) -> None:
        if e.button() == _LB:
            self._d = True
            self.drag_started.emit(e.globalPosition().toPoint())
            e.accept()

    def mouseMoveEvent(self, e) -> None:
        if self._d and e.buttons() & _LB:
            self.drag_moved.emit(e.globalPosition().toPoint())
            e.accept()

    def mouseReleaseEvent(self, e) -> None:
        if self._d:
            self._d = False
            self.drag_ended.emit()
            e.accept()


class _CornerGrip(QSizeGrip):
    def paintEvent(self, _) -> None:
        p = P(self)
        p.setRenderHint(_AA)
        p.setPen(QPen(C(239, 236, 230, 150), 1.6, Q.PenStyle.SolidLine, Q.PenCapStyle.RoundCap))
        w, h = self.width(), self.height()
        p.drawLine(w - 11, h - 3, w - 3, h - 3)
        p.drawLine(w - 3, h - 11, w - 3, h - 3)


class OutlinedSubtitleWidget(QWidget):
    """三段式廣播級光學渲染：寬柔環境影 + 定向核心影 + 克制墨黑輪廓 + 抗光暈填充。"""

    def __init__(self, p: QWidget | None = None) -> None:
        super().__init__(p)
        self._ls, self._ff, self._ch = [], "Microsoft JhengHei UI", 48
        self.setSizePolicy(SP.Policy.Expanding, SP.Policy.Fixed)

    def set_content(self, ls, ff: str) -> None:
        self._ls, self._ff = ls, ff
        self._rc()
        self.updateGeometry()
        self.update()

    def _lay(self, mw: float):
        uw, y, res = max(120.0, mw - 16.0), 4.0, []
        opt = QTextOption(Q.AlignmentFlag.AlignHCenter)
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        for t, px, wt, col, a, gap, ls_px in self._ls:
            f = QFont(self._ff)
            f.setPixelSize(px)
            f.setWeight(wt)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, ls_px)
            f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
            lo = QTextLayout(t, f)
            lo.setTextOption(opt)
            lo.beginLayout()
            bh = 0.0
            while (ln := lo.createLine()).isValid():
                ln.setLineWidth(uw)
                ln.setPosition(Pt(8, int(bh)))
                bh += ln.height()
            lo.endLayout()
            res.append((lo, f, col, a, y))
            y += bh + gap
        return res, max(40, int(y + 7))

    def _rc(self) -> None:
        w = self.width()
        _, self._ch = self._lay(float(w if w > 100 else 900))
        self.setFixedHeight(self._ch)

    def sizeHint(self) -> QSize:
        return QSize(max(240, self.width()), self._ch)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._rc()

    def paintEvent(self, _) -> None:
        if not self._ls:
            return
        p, w = P(self), self.width()
        p.setRenderHint(_AA)
        p.setRenderHint(_TAA)
        cap, join = Q.PenCapStyle.RoundCap, Q.PenJoinStyle.RoundJoin
        for lo, f, col, a, yb in self._lay(float(w))[0]:
            if a <= 0:
                continue
            asc = QFontMetricsF(f).ascent()
            sw = max(2.2, f.pixelSize() * 0.16)
            p_amb = QPen(C(0, 0, 0, int(68 * (a ** 0.85))), sw + 2.4, Q.PenStyle.SolidLine, cap, join)
            p_shd = QPen(C(0, 0, 0, int(115 * (a ** 0.80))), sw + 0.8, Q.PenStyle.SolidLine, cap, join)
            p_out = QPen(C(8, 10, 14, int(220 * (a ** 0.70))), sw, Q.PenStyle.SolidLine, cap, join)
            fc = C(col)
            fc.setAlpha(int(255 * a))
            t = lo.text()
            for i in range(lo.lineCount()):
                ln = lo.lineAt(i)
                sub = t[ln.textStart():ln.textStart() + ln.textLength()]
                if not sub.strip():
                    continue
                x = (w - ln.naturalTextWidth()) / 2.0
                by = yb + ln.y() + asc
                pa = PP()
                pa.addText(x, by, f, sub)
                p.save(); p.translate(0, 1.5); p.strokePath(pa, p_amb); p.restore()
                p.save(); p.translate(0, 2.0); p.strokePath(pa, p_shd); p.restore()
                p.strokePath(pa, p_out)
                p.fillPath(pa, fc)


class OverlayWindow(QWidget):
    lock_toggled, profile_changed = Signal(bool), Signal()

    def __init__(self, config) -> None:
        super().__init__()
        s = self
        s.config, s._items = config, []
        s._fs = s._rsz = s._hovered = False
        s._drag_offset = s._win = None
        s._tracked_w = 0
        s._anchor_bottom = None
        WT = Q.WindowType
        s.setWindowFlags(WT.FramelessWindowHint | WT.WindowStaysOnTopHint | WT.Tool)
        s.setAttribute(Q.WidgetAttribute.WA_TranslucentBackground)
        s.setMinimumSize(280, 60)
        r = QVBoxLayout(s)
        r.setContentsMargins(16, 10, 16, 10)
        r.setSpacing(0)
        s._sw = OutlinedSubtitleWidget(s)
        r.addWidget(s._sw)
        s._h = h = NineDotHandle(s)
        h.move(6, 6); h.hide()
        h.drag_started.connect(s._ds); h.drag_moved.connect(s._dm); h.drag_ended.connect(s._de)
        s._g = g = _CornerGrip(s)
        g.setFixedSize(16, 16); g.hide()
        s.apply_profile(s.active_profile())
        s.set_click_through(config.click_through, False)

    def _gd(self, fn) -> None:
        self._rsz = True
        try:
            fn()
        finally:
            self._rsz = False

    def _tl(self, v: bool) -> None:
        self._h.setVisible(v)
        self._g.setVisible(v)

    def _pc(self) -> None:
        self._h.move(6, 6); self._h.raise_()
        self._g.move(max(0, self.width() - 18), max(0, self.height() - 18)); self._g.raise_()

    def _wr(self, w):
        d = self.devicePixelRatioF() or 1.0
        wl, wr, wt, wb = (int(v / d) for v in (w.left, w.right, w.top, w.bottom))
        return wl, wt, max(320, wr - wl), max(200, wb - wt), wb, d

    def active_profile(self):
        return self.config.fullscreen_profile if self._fs else self.config.windowed_profile

    def apply_profile(self, p) -> None:
        self._gd(lambda: (self.resize(max(280, p.width), self.height()), self.move(p.x, p.y), self._rnd()))

    def apply_config(self, cfg) -> None:
        self.config = cfg
        if not cfg.lock_video_bottom_center:
            self._tracked_w = 0
        self.set_click_through(cfg.click_through, False)
        self._rnd()
        self.update()

    def adjust_font_size(self, zd: int, jd: int) -> None:
        p = self.active_profile()
        p.zh_font_size, p.jp_font_size = _cl(p.zh_font_size + zd, 12, 60), _cl(p.jp_font_size + jd, 10, 44)
        self._rnd()
        self.profile_changed.emit()

    def set_click_through(self, en: bool, emit_signal: bool = True) -> None:
        self.config.click_through = en
        if en:
            self._hovered = False
            self._tl(False)
        h = int(self.winId())
        ex = _u.GetWindowLongW(h, -20)
        _u.SetWindowLongW(h, -20, (ex | 0x80020) if en else (ex & ~0x20))
        self.update()
        if emit_signal:
            self.lock_toggled.emit(en)

    def clear_captions(self) -> None:
        if self._items:
            self._items.clear()
            self._rnd()

    def update_caption(self, it) -> None:
        it.jp = _safe_sub(it.jp)
        it.zh = _safe_sub(it.zh)
        if not it.jp and not it.zh:
            return
        for i, x in enumerate(self._items):
            if x.id == it.id:
                self._items[i] = it
                break
        else:
            self._items.append(it)
        self._items = self._items[-_cl(self.config.max_lines, 1, 3):]
        self._rnd()

    def _rnd(self) -> None:
        c = self.config
        p, m, mk = self.active_profile(), c.display_mode, _cl(c.max_lines, 1, 3)
        ls, jp_col, zh_col = [], "#E5E5E0", c.zh_color or "#FFFFFF"
        W_JP, W_ZH = QFont.Weight.DemiBold, QFont.Weight.Bold
        if not self._items:
            ls.append(("LiveJP Caption 已就緒", p.jp_font_size, W_JP, jp_col, 0.92, 3.0, 0.3))
            if m == "both":
                ls.append((" ", p.zh_font_size, W_ZH, zh_col, 0.0, 4.0, 0.4))
        else:
            def push(jp: str, zh: str, a: float, last: bool) -> None:
                bgap = 4.0 if last else 10.0
                if m != "zh_only":
                    ls.append((jp or " ", p.jp_font_size, W_JP, jp_col, a if jp else 0.0, 3.0 if m == "both" else bgap, 0.3))
                if m != "jp_only":
                    ls.append((zh or " ", p.zh_font_size, W_ZH, zh_col, a if zh else 0.0, bgap, 0.4))
            miss = max(0, mk - len(self._items))
            for _ in range(miss):
                push("", "", 0.0, False)
            n = len(self._items)
            for i, it in enumerate(self._items):
                a = 1.0 if i == n - 1 else (0.70 if i == n - 2 else 0.65)
                push(it.jp, it.zh, a, i == n - 1)
        if c.lock_video_bottom_center and self._tracked_w > 0:
            target_w = max(280, self._tracked_w)
        elif self._win is not None and c.auto_track_chrome:
            _, _, ww, _, _, _ = self._wr(self._win)
            target_w = min(max(280, p.width), max(280, ww - 24))
        else:
            target_w = max(280, p.width)
        self._gd(lambda: (
            self.setFixedWidth(target_w), self._sw.set_content(ls, c.font_family),
            self.adjustSize(), self.setMinimumWidth(280), self.setMaximumWidth(16777215), self._pc(),
        ))
        if self._anchor_bottom is not None and self._drag_offset is None:
            ny = max(6, self._anchor_bottom - self.height())
            if self.y() != ny:
                self.move(self.x(), ny)

    def apply_tracked_window(self, win, ext_rect=None) -> None:
        s, c = self, self.config
        s._win = win
        if not win or not c.auto_track_chrome or s._drag_offset is not None or App.mouseButtons() != _NB:
            return
        ext_ok = ext_rect is not None and getattr(ext_rect, "width", 0) > 0 and getattr(ext_rect, "height", 0) > 0
        is_fs = bool(win.is_fullscreen or (ext_ok and getattr(ext_rect, "is_fullscreen", False)))
        mc = is_fs != s._fs
        s._fs = is_fs
        p = s.active_profile()
        wl, wt, ww, wh, wb, _ = s._wr(win)

        if c.lock_video_bottom_center and ext_ok:
            vw = max(320, ext_rect.width)
            tw = min(max(280, p.width), max(280, vw - 24))
            s._tracked_w = tw
            if s.width() != tw or mc:
                s._gd(lambda: (s.resize(tw, s.height()), s._rnd()))
            h = s.height()
            cx = ext_rect.left + vw // 2
            s._anchor_bottom = ext_rect.top + ext_rect.height
            ty = max(ext_rect.top + 6, s._anchor_bottom - h)
        else:
            s._tracked_w = 0
            tw = min(max(280, p.width), max(280, ww - 24))
            if s.width() != tw or mc:
                s._gd(lambda: (s.resize(tw, s.height()), s._rnd()))
            h = s.height()
            cx = wl + int(ww * p.offset_x_ratio)
            s._anchor_bottom = wb - p.bottom_margin
            ty = max(wt + 6, s._anchor_bottom - h)

        tx = cx - s.width() // 2
        if s.x() != tx or s.y() != ty:
            s.move(tx, ty)

    def _sg(self) -> None:
        p, w = self.active_profile(), self.width()
        p.x, p.y, p.width = self.x(), self.y(), max(280, w)
        if self.config.auto_track_chrome and self._win:
            wl, _, ww, wh, wb, _ = self._wr(self._win)
            p.offset_x_ratio = _cl(round((self.x() + w / 2 - wl) / ww, 4), 0.05, 0.95)
            p.bottom_margin = _cl(int(wb - self.y() - self.height()), -80, wh - 40)
        self.profile_changed.emit()

    def _ds(self, pos) -> None:
        if not self.config.click_through:
            self._drag_offset = pos - self.frameGeometry().topLeft()

    def _dm(self, pos) -> None:
        if self._drag_offset is not None:
            self.move(pos - self._drag_offset)

    def _de(self) -> None:
        if self._drag_offset is not None:
            self._drag_offset = None
            self.config.lock_video_bottom_center = False
            self._tracked_w = 0
            self._anchor_bottom = self.y() + self.height()
            self._sg()

    def paintEvent(self, _) -> None:
        if self.config.click_through:
            return
        p = P(self)
        p.setRenderHint(_AA)
        pa = PP()
        pa.addRoundedRect(self.rect().adjusted(1, 1, -1, -1), 10, 10)
        p.fillPath(pa, C(18, 18, 15, 56 if self._hovered else 1))
        if self._hovered:
            p.setPen(QPen(C(239, 236, 230, 68), 1.0))
            p.drawPath(pa)

    def enterEvent(self, e) -> None:
        if not self.config.click_through:
            self._hovered = True
            self._tl(True)
            self._pc()
            self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        if self._drag_offset is None and not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
            self._hovered = False
            self._tl(False)
            self.update()
        super().leaveEvent(e)

    def wheelEvent(self, e) -> None:
        if not self.config.click_through and e.modifiers() & Q.KeyboardModifier.ControlModifier:
            if d := e.angleDelta().y():
                self.adjust_font_size(2 if d > 0 else -2, 1 if d > 0 else -1)
            e.accept()
            return
        super().wheelEvent(e)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._pc()
        if not self._rsz and not self.config.click_through:
            self.active_profile().width = max(280, self.width())
            if App.mouseButtons() != _NB:
                self._sg()
