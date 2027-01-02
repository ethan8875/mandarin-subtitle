"""Sumi-Studio 編輯器級雙語逐字稿歷史視窗（QListWidget + 自繪 Delegate + Win11 深色標題列 + SVG 操作列）。"""
from __future__ import annotations

from pathlib import Path
from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from app.theme import (
    ACCENT, ACCENT_HOV, ACCENT_PRS, BD_CTRL, BD_HAIR, BD_HOVER, BG_CANVAS, BG_CARD,
    BG_CTRL, BG_DEEP, BG_HOVER, BG_PRESS, FONT_MONO, FONT_UI, PAUSE_BG, PAUSE_TXT,
    TXT_MUTED, TXT_ON_ACC, TXT_PRI, TXT_SEC, apply_win11_chrome, svg_icon,
)


class _EntryDelegate(QStyledItemDelegate):
    def _fonts(self):
        f_ts = QFont()
        f_ts.setFamilies(["Cascadia Mono", "Consolas", "Courier New"])
        f_ts.setPointSize(9)
        f_jp = QFont("Microsoft JhengHei UI", 9)
        f_zh = QFont("Microsoft JhengHei UI", 11)
        f_zh.setWeight(QFont.Weight.DemiBold)
        return f_ts, f_jp, f_zh

    def sizeHint(self, opt, idx) -> QSize:
        it = idx.data(Qt.ItemDataRole.UserRole)
        if it is None:
            return QSize(opt.rect.width(), 44)
        _, f_jp, f_zh = self._fonts()
        w = max(240, opt.rect.width() - 36)
        fl = Qt.TextFlag.TextWordWrap
        h_jp = QFontMetrics(f_jp).boundingRect(QRect(0, 0, w, 9999), fl, it.jp).height()
        h_zh = QFontMetrics(f_zh).boundingRect(QRect(0, 0, w, 9999), fl, it.zh).height() if it.zh else 0
        return QSize(opt.rect.width(), 34 + h_jp + (h_zh + 5 if h_zh else 0) + 12)

    def paint(self, p: QPainter, opt, idx) -> None:
        it = idx.data(Qt.ItemDataRole.UserRole)
        if it is None:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = opt.rect
        if opt.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_Selected):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(BG_CARD))
            p.drawRoundedRect(QRectF(r.adjusted(8, 2, -8, -2)), 8, 8)

        f_ts, f_jp, f_zh = self._fonts()
        x, y, w = r.left() + 18, r.top() + 10, max(240, r.width() - 36)

        # Timestamp pill
        p.setFont(f_ts)
        ts_w = QFontMetrics(f_ts).horizontalAdvance(it.timestamp) + 14
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(BG_CTRL))
        p.drawRoundedRect(QRectF(x, y, ts_w, 19), 5, 5)
        p.setPen(QColor(TXT_MUTED))
        p.drawText(QRectF(x, y, ts_w, 19), Qt.AlignmentFlag.AlignCenter, it.timestamp)

        if it.is_refinement:
            bx = x + ts_w + 6
            p.setBrush(QColor(PAUSE_BG))
            p.drawRoundedRect(QRectF(bx, y, 46, 19), 5, 5)
            p.setPen(QColor(PAUSE_TXT))
            p.drawText(QRectF(bx, y, 46, 19), Qt.AlignmentFlag.AlignCenter, "已修正")

        y += 24
        fl = Qt.TextFlag.TextWordWrap
        p.setFont(f_jp)
        p.setPen(QColor(TXT_SEC))
        br_jp = QFontMetrics(f_jp).boundingRect(QRect(x, y, w, 9999), fl, it.jp)
        p.drawText(QRect(x, y, w, br_jp.height() + 2), fl, it.jp)
        y += br_jp.height() + 5

        if it.zh:
            p.setFont(f_zh)
            p.setPen(QColor(TXT_PRI))
            br_zh = QFontMetrics(f_zh).boundingRect(QRect(x, y, w, 9999), fl, it.zh)
            p.drawText(QRect(x, y, w, br_zh.height() + 2), fl, it.zh)

        p.setPen(QPen(QColor(BG_CTRL), 1.0))
        p.drawLine(r.left() + 18, r.bottom(), r.right() - 18, r.bottom())
        p.restore()


class HistoryWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("字幕歷史紀錄 — Stream Caption")
        self.resize(680, 520)
        self._r, self._by_id, self._dwm = [], {}, False
        self.setStyleSheet(f"""
            QWidget {{ background:{BG_CANVAS}; color:{TXT_PRI}; font-family:{FONT_UI}; font-size:13px; }}
            QFrame#bar {{ background:{BG_CARD}; border-bottom:1px solid {BD_HAIR}; }}
            QFrame#fbar {{ background:{BG_CARD}; border-top:1px solid {BD_HAIR}; }}
            QLabel#ttl {{ font-size:14px; font-weight:600; color:{TXT_PRI}; background:transparent; }}
            QLabel#cnt {{ background:{BG_CTRL}; color:{TXT_SEC}; border:1px solid {BD_CTRL}; border-radius:9px;
                          padding:2px 9px; font-family:{FONT_MONO}; font-size:11px; }}
            QListWidget {{ background:{BG_DEEP}; border:none; outline:0; }}
            QScrollBar:vertical {{ background:transparent; width:6px; margin:4px 2px; }}
            QScrollBar::handle:vertical {{ background:{BD_CTRL}; border-radius:3px; min-height:24px; }}
            QScrollBar::handle:vertical:hover {{ background:{BD_HOVER}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
            QPushButton {{ background:{BG_CTRL}; color:{TXT_PRI}; border:1px solid {BD_CTRL}; border-radius:7px; padding:6px 12px; font-weight:500; }}
            QPushButton:hover {{ background:{BG_HOVER}; border-color:{BD_HOVER}; }}
            QPushButton:pressed {{ background:{BG_PRESS}; }}
            QPushButton#primary {{ background:{ACCENT}; color:{TXT_ON_ACC}; border:1px solid {ACCENT_HOV}; font-weight:600; }}
            QPushButton#primary:hover {{ background:{ACCENT_HOV}; }}
            QPushButton#primary:pressed {{ background:{ACCENT_PRS}; }}
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        top = QFrame()
        top.setObjectName("bar")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(18, 12, 18, 12)
        lb = QLabel("雙語逐字稿紀錄")
        lb.setObjectName("ttl")
        self._cnt = QLabel("0 句")
        self._cnt.setObjectName("cnt")
        tl.addWidget(lb)
        tl.addStretch()
        tl.addWidget(self._cnt)
        root.addWidget(top)

        self._lv = QListWidget()
        self._lv.setMouseTracking(True)
        self._lv.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self._lv.setItemDelegate(_EntryDelegate(self._lv))
        root.addWidget(self._lv, 1)

        bot = QFrame()
        bot.setObjectName("fbar")
        bl = QHBoxLayout(bot)
        bl.setContentsMargins(18, 10, 18, 10)
        bl.setSpacing(8)
        b_clr = QPushButton(" 清空紀錄")
        b_clr.setIcon(svg_icon("trash", TXT_SEC, 14))
        b_clr.setCursor(Qt.CursorShape.PointingHandCursor)
        b_clr.clicked.connect(self.clear)
        b_txt = QPushButton(" 匯出 .txt")
        b_txt.setIcon(svg_icon("file", TXT_SEC, 14))
        b_txt.setCursor(Qt.CursorShape.PointingHandCursor)
        b_txt.clicked.connect(self._txt)
        b_srt = QPushButton(" 匯出 .srt")
        b_srt.setObjectName("primary")
        b_srt.setIcon(svg_icon("sub", TXT_ON_ACC, 14))
        b_srt.setCursor(Qt.CursorShape.PointingHandCursor)
        b_srt.clicked.connect(self._srt)
        bl.addWidget(b_clr)
        bl.addStretch()
        bl.addWidget(b_txt)
        bl.addWidget(b_srt)
        root.addWidget(bot)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not self._dwm:
            self._dwm = True
            apply_win11_chrome(self, caption=BG_CARD)

    def add_record(self, it) -> None:
        if not it.is_final:
            return
        sb = self._lv.verticalScrollBar()
        at_end = sb.value() >= sb.maximum() - 24
        if it.is_refinement and it.id in self._by_id:
            row, li = self._by_id[it.id]
            self._r[row] = it
            li.setData(Qt.ItemDataRole.UserRole, it)
            self._lv.scheduleDelayedItemsLayout()
        else:
            self._r.append(it)
            li = QListWidgetItem()
            li.setData(Qt.ItemDataRole.UserRole, it)
            self._lv.addItem(li)
            self._by_id[it.id] = (len(self._r) - 1, li)
            self._cnt.setText(f"{len(self._r)} 句")
        if at_end:
            self._lv.scrollToBottom()

    def clear(self) -> None:
        self._r.clear()
        self._by_id.clear()
        self._lv.clear()
        self._cnt.setText("0 句")

    def _sv(self, t, fn, flt) -> str:
        return QFileDialog.getSaveFileName(self, t, str(Path.home() / "Desktop" / fn), flt)[0]

    def _txt(self) -> None:
        if p := self._sv("匯出字幕紀錄", "stream_captions.txt", "Text Files (*.txt)"):
            Path(p).write_text(
                "\n".join(x for r in self._r for x in ([f"[{r.timestamp}] {r.jp}"] + ([f"  {r.zh}"] if r.zh else []))),
                "utf-8",
            )

    @staticmethod
    def _sec_to_srt_time(s: float) -> str:
        t = int(s)
        return f"{t // 3600:02d}:{(t // 60) % 60:02d}:{t % 60:02d},{int(round((s % 1) * 1000)):03d}"

    def _srt(self) -> None:
        if not (p := self._sv("匯出 SRT 字幕檔", "stream_captions.srt", "SubRip Subtitle (*.srt)")):
            return
        base, sc = None, []
        for x in self._r:
            ps = x.timestamp.split(":")
            s = int(ps[0]) * 3600 + int(ps[1]) * 60 + int(ps[2]) if len(ps) == 3 else 0
            if base is None:
                base = s
            sc.append((s - base) % 86400)
        f = self._sec_to_srt_time
        bl = [
            f"{i + 1}\n{f(sc[i])} --> {f(min(sc[i] + 5.0, max(sc[i] + 1.5, sc[i + 1] if i + 1 < len(sc) else sc[i] + 3.5)))}\n"
            + "\n".join([x.jp] + ([x.zh] if x.zh else []))
            for i, x in enumerate(self._r)
        ]
        Path(p).write_text("\n\n".join(bl) + "\n", "utf-8")
