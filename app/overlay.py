"""PySide6 懸浮字幕視窗：純黑邊白字、左上角九點拖曳手把（十字游標）、無干擾介面。"""
from __future__ import annotations

import ctypes
import time

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
    QTextLayout,
    QTextOption,
)
from PySide6.QtWidgets import (
    QApplication,
    QSizeGrip,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig, OverlayProfile
from app.pipeline import CaptionItem
from app.window_tracker import TrackedWindowInfo, detect_chrome_layout_mode

user32 = ctypes.windll.user32
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020


class NineDotHandle(QWidget):
    """左上角 3×3 九點拖曳手把（游標呈十字箭頭，拖曳此處即可移動字幕）。"""

    drag_started = Signal(QPoint)
    drag_moved = Signal(QPoint)
    drag_ended = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setFixedSize(26, 26)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setToolTip("按住拖曳移動字幕位置")
        self._dragging = False

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        bg = QPainterPath()
        bg.addRoundedRect(1, 1, self.width() - 2, self.height() - 2, 6, 6)
        p.fillPath(bg, QColor(15, 23, 42, 215))
        p.setPen(QPen(QColor(147, 197, 253, 210), 1.0))
        p.drawPath(bg)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(248, 250, 252, 240))
        for row in range(3):
            for col in range(3):
                cx = 7 + col * 6
                cy = 7 + row * 6
                p.drawEllipse(QPoint(cx, cy), 1.6, 1.6)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self.drag_started.emit(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            self.drag_moved.emit(event.globalPosition().toPoint())
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._dragging:
            self._dragging = False
            self.drag_ended.emit()
            event.accept()


class OutlinedSubtitleWidget(QWidget):
    """自繪黑邊白字字幕元件（使用 QTextLayout + QPainterPath 描邊，支援 CJK 自動換行）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._lines: list[tuple[str, int, bool, str, float]] = []
        self._font_family = "Microsoft JhengHei UI"
        self._cached_height = 48
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_content(
        self,
        lines: list[tuple[str, int, bool, str, float]],
        font_family: str,
    ) -> None:
        self._lines = lines
        self._font_family = font_family
        self._recompute_height()
        self.updateGeometry()
        self.update()

    def _layout_entries(self, max_width: float):
        usable_w = max(120.0, max_width - 12.0)
        y = 4.0
        result = []
        for text, px, bold, color_hex, alpha in self._lines:
            font = QFont(self._font_family)
            font.setPixelSize(px)
            font.setBold(bold)
            opt = QTextOption(Qt.AlignmentFlag.AlignHCenter)
            opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)

            layout = QTextLayout(text, font)
            layout.setTextOption(opt)
            layout.beginLayout()
            block_h = 0.0
            while True:
                line = layout.createLine()
                if not line.isValid():
                    break
                line.setLineWidth(usable_w)
                line.setPosition(QPoint(6, int(block_h)))
                block_h += line.height()
            layout.endLayout()

            result.append((layout, font, color_hex, alpha, y, block_h))
            y += block_h + 4.0
        return result, max(36, int(y + 4))

    def _recompute_height(self) -> None:
        w = self.width() if self.width() > 100 else 900
        _, total_h = self._layout_entries(float(w))
        self._cached_height = total_h
        self.setFixedHeight(total_h)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(max(240, self.width()), self._cached_height)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._recompute_height()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self._lines:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        entries, _ = self._layout_entries(float(self.width()))
        for layout, font, color_hex, alpha, y_base, _ in entries:
            if alpha <= 0.0:
                continue
            fm = QFontMetricsF(font)
            ascent = fm.ascent()
            stroke_w = max(3.5, font.pixelSize() * 0.22)

            outline_color = QColor(0, 0, 0, int(245 * alpha))
            fill_color = QColor(color_hex)
            fill_color.setAlpha(int(255 * alpha))

            outline_pen = QPen(
                outline_color,
                stroke_w,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )

            text = layout.text()
            for i in range(layout.lineCount()):
                line = layout.lineAt(i)
                start = line.textStart()
                length = line.textLength()
                sub = text[start : start + length]
                if not sub or not sub.strip():
                    continue

                natural_w = line.naturalTextWidth()
                x = (self.width() - natural_w) / 2.0
                baseline_y = y_base + line.y() + ascent

                path = QPainterPath()
                path.addText(x, baseline_y, font, sub)

                painter.strokePath(path, outline_pen)
                painter.fillPath(path, fill_color)


class OverlayWindow(QWidget):
    lock_toggled = Signal(bool)
    profile_changed = Signal()

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self._is_fullscreen_mode = False
        self._items: list[CaptionItem] = []
        self._drag_offset: QPoint | None = None
        self._last_tracked_win: TrackedWindowInfo | None = None
        self._internal_resize = False
        self._hovered = False
        self._detected_layout: str = "standard"
        self._pending_layout: str | None = None
        self._pending_layout_hits: int = 0
        self._last_layout_check: float = 0.0

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumWidth(280)
        self.setMinimumHeight(60)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 10, 16, 10)
        root.setSpacing(0)

        self.subtitle_widget = OutlinedSubtitleWidget(self)
        root.addWidget(self.subtitle_widget)

        # 左上角九點拖曳手把（疊加在最上層，不佔 layout 高度，滑鼠移入時不會造成視窗高度跳動）
        self.drag_handle = NineDotHandle(self)
        self.drag_handle.move(4, 4)
        self.drag_handle.setVisible(False)
        self.drag_handle.drag_started.connect(self._on_handle_drag_start)
        self.drag_handle.drag_moved.connect(self._on_handle_drag_move)
        self.drag_handle.drag_ended.connect(self._on_handle_drag_end)

        # 右下角縮放手把（疊加在右下角，同樣不佔 layout 高度）
        self.size_grip = QSizeGrip(self)
        self.size_grip.setFixedSize(16, 16)
        self.size_grip.setVisible(False)

        self.apply_profile(self.active_profile())
        self.set_click_through(config.click_through, emit_signal=False)

    def _position_corner_controls(self) -> None:
        self.drag_handle.move(4, 4)
        self.drag_handle.raise_()
        self.size_grip.move(max(0, self.width() - 18), max(0, self.height() - 18))
        self.size_grip.raise_()

    def active_profile(self) -> OverlayProfile:
        return self.config.fullscreen_profile if self._is_fullscreen_mode else self.config.windowed_profile

    def apply_profile(self, profile: OverlayProfile) -> None:
        self._internal_resize = True
        try:
            self.resize(max(280, profile.width), self.height())
            self.move(profile.x, profile.y)
            self._render_captions()
        finally:
            self._internal_resize = False

    def apply_config(self, cfg: AppConfig) -> None:
        self.config = cfg
        self.set_click_through(cfg.click_through, emit_signal=False)
        self._render_captions()
        self.update()

    def adjust_font_size(self, zh_delta: int, jp_delta: int) -> None:
        prof = self.active_profile()
        prof.zh_font_size = max(12, min(60, prof.zh_font_size + zh_delta))
        prof.jp_font_size = max(10, min(44, prof.jp_font_size + jp_delta))
        self._render_captions()
        self.profile_changed.emit()

    def set_click_through(self, enabled: bool, emit_signal: bool = True) -> None:
        self.config.click_through = enabled
        if enabled:
            self._hovered = False
            self.drag_handle.setVisible(False)
            self.size_grip.setVisible(False)

        hwnd = int(self.winId())
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if enabled:
            ex_style |= WS_EX_LAYERED | WS_EX_TRANSPARENT
        else:
            ex_style &= ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style)
        self.update()
        if emit_signal:
            self.lock_toggled.emit(enabled)

    def clear_captions(self) -> None:
        """清除目前畫面上的殘留字幕（切離影片頁或首頁時呼叫）。"""
        if self._items:
            self._items.clear()
            self._render_captions()

    def update_caption(self, item: CaptionItem) -> None:
        replaced = False
        for i, existing in enumerate(self._items):
            if existing.id == item.id:
                self._items[i] = item
                replaced = True
                break
        if not replaced:
            self._items.append(item)
        max_keep = max(1, min(3, self.config.max_lines))
        if len(self._items) > max_keep:
            self._items = self._items[-max_keep:]
        self._render_captions()

    def _render_captions(self) -> None:
        prof = self.active_profile()
        mode = self.config.display_mode
        target_w = max(280, prof.width)

        lines: list[tuple[str, int, bool, str, float]] = []
        max_keep = max(1, min(3, self.config.max_lines))
        if not self._items:
            lines.append(("LiveJP Caption 已就緒", prof.jp_font_size, True, "#FFFFFF", 0.95))
            if mode == "both":
                lines.append((" ", prof.zh_font_size, True, "#FFFFFF", 0.0))
        else:
            # 固定字幕槽位：缺額先以透明空白行佔位，且中文尚未翻出時保留空白高度，
            # 讓日文與中文位置固定不動，中文出現時直接填進下方空位，絕不會把日文往上頂跳。
            missing_slots = max(0, max_keep - len(self._items))
            for _ in range(missing_slots):
                if mode in ("both", "jp_only"):
                    lines.append((" ", prof.jp_font_size, True, "#F3F4F6", 0.0))
                if mode in ("both", "zh_only"):
                    lines.append((" ", prof.zh_font_size, True, "#FFFFFF", 0.0))

            for idx, it in enumerate(self._items):
                is_latest = idx == len(self._items) - 1
                alpha = 1.0 if is_latest else 0.78
                if mode in ("both", "jp_only"):
                    if it.jp:
                        lines.append((it.jp, prof.jp_font_size, True, "#F3F4F6", alpha))
                    else:
                        lines.append((" ", prof.jp_font_size, True, "#F3F4F6", 0.0))
                if mode in ("both", "zh_only"):
                    if it.zh:
                        lines.append((it.zh, prof.zh_font_size, True, "#FFFFFF", alpha))
                    else:
                        lines.append((" ", prof.zh_font_size, True, "#FFFFFF", 0.0))

        self._internal_resize = True
        try:
            self.setFixedWidth(target_w)
            self.subtitle_widget.set_content(lines, self.config.font_family)
            self.adjustSize()
            self.setMinimumWidth(280)
            self.setMaximumWidth(16777215)
            self._position_corner_controls()
        finally:
            self._internal_resize = False

    def apply_tracked_window(self, win: TrackedWindowInfo | None) -> None:
        self._last_tracked_win = win
        if win is None or not self.config.auto_track_chrome:
            return
        if self._drag_offset is not None or QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            return

        mode_changed = win.is_fullscreen != self._is_fullscreen_mode
        self._is_fullscreen_mode = win.is_fullscreen
        prof = self.active_profile()

        dpr = self.devicePixelRatioF() or 1.0
        w_left = int(win.left / dpr)
        w_right = int(win.right / dpr)
        w_top = int(win.top / dpr)
        w_bottom = int(win.bottom / dpr)
        w_width = max(320, w_right - w_left)
        w_height = max(200, w_bottom - w_top)

        # 每 1.0 秒以 3 條 1px 橫線自動偵測一般模式（左影片+右聊天室）或劇院模式，連續 2 次一致才切換防抖
        if self.config.lock_video_bottom_center and not win.is_fullscreen and w_width >= 1020:
            now = time.monotonic()
            if now - self._last_layout_check >= 1.0:
                self._last_layout_check = now
                detected = detect_chrome_layout_mode(win, dpr=dpr)
                if detected is not None:
                    if detected == self._detected_layout:
                        self._pending_layout = None
                        self._pending_layout_hits = 0
                    else:
                        if detected == self._pending_layout:
                            self._pending_layout_hits += 1
                            if self._pending_layout_hits >= 2:
                                self._detected_layout = detected
                                self._pending_layout = None
                                self._pending_layout_hits = 0
                        else:
                            self._pending_layout = detected
                            self._pending_layout_hits = 1

        is_standard_with_chat = (
            self.config.lock_video_bottom_center
            and (not win.is_fullscreen)
            and self._detected_layout == "standard"
            and w_width >= 1020
        )
        if is_standard_with_chat:
            # 一般模式（左邊影片 + 右邊聊天室）：扣除右側聊天室 ~430px，讓字幕寬度與中心精準貼合左側影片區
            left_pad = 24
            right_chat = 430
            video_w = max(480, w_width - left_pad - right_chat)
            max_allowed_w = max(280, video_w - 32)
        else:
            video_w = w_width
            max_allowed_w = max(280, w_width - 24)

        target_w = min(max(280, prof.width), max_allowed_w)
        if abs(self.width() - target_w) > 4 or mode_changed:
            self._internal_resize = True
            try:
                self.resize(target_w, self.height())
                self._render_captions()
            finally:
                self._internal_resize = False

        if self.config.lock_video_bottom_center:
            if win.is_fullscreen:
                center_x = w_left + w_width // 2
                target_x = center_x - self.width() // 2
                target_y = w_bottom - self.height() - 28
            elif is_standard_with_chat:
                center_x = w_left + 24 + video_w // 2
                target_x = center_x - self.width() // 2
                video_bottom = min(w_bottom - 36, w_top + 132 + int(video_w * 9.0 / 16.0))
                target_y = video_bottom - self.height() - 12
            else:
                center_x = w_left + w_width // 2
                target_x = center_x - self.width() // 2
                video_bottom = w_top + int(w_height * 0.865) if w_height > 500 else w_bottom - 24
                target_y = video_bottom - self.height() - 12
        else:
            center_x = w_left + int(w_width * prof.offset_x_ratio)
            target_x = center_x - self.width() // 2
            target_y = w_bottom - self.height() - prof.bottom_margin

        target_y = max(w_top + 6, target_y)

        if abs(self.x() - target_x) > 3 or abs(self.y() - target_y) > 3:
            self.move(target_x, target_y)

    def _save_current_geometry_to_profile(self) -> None:
        prof = self.active_profile()
        prof.x = self.x()
        prof.y = self.y()
        prof.width = max(280, self.width())

        if self.config.auto_track_chrome and self._last_tracked_win is not None:
            dpr = self.devicePixelRatioF() or 1.0
            w_left = int(self._last_tracked_win.left / dpr)
            w_right = int(self._last_tracked_win.right / dpr)
            w_top = int(self._last_tracked_win.top / dpr)
            w_bottom = int(self._last_tracked_win.bottom / dpr)
            w_width = max(320, w_right - w_left)
            w_height = max(200, w_bottom - w_top)

            ratio = ((self.x() + self.width() / 2.0) - w_left) / w_width
            prof.offset_x_ratio = max(0.05, min(0.95, round(ratio, 4)))
            margin = w_bottom - (self.y() + self.height())
            prof.bottom_margin = max(-80, min(w_height - 40, int(margin)))

        self.profile_changed.emit()

    def _on_handle_drag_start(self, global_pos: QPoint) -> None:
        if not self.config.click_through:
            self._drag_offset = global_pos - self.frameGeometry().topLeft()

    def _on_handle_drag_move(self, global_pos: QPoint) -> None:
        if self._drag_offset is not None:
            self.move(global_pos - self._drag_offset)

    def _on_handle_drag_end(self) -> None:
        if self._drag_offset is not None:
            self._drag_offset = None
            # 手動拖曳後自動記錄新位置；若原本勾著鎖定中央下方，維持自由位置不再被彈回
            if self.config.lock_video_bottom_center:
                self.config.lock_video_bottom_center = False
            self._save_current_geometry_to_profile()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self.config.click_through:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, 10, 10)
        # alpha=1 肉眼完全透明，但能讓 Windows 整個框框範圍都感應得到滑鼠，移向九點手把時絕不消失
        painter.fillPath(path, QColor(0, 0, 0, 1))
        if self._hovered:
            painter.setPen(QPen(QColor(147, 197, 253, 185), 1.5, Qt.PenStyle.DashLine))
            painter.drawPath(path)

    def enterEvent(self, event) -> None:  # noqa: N802
        if not self.config.click_through:
            self._hovered = True
            self.drag_handle.setVisible(True)
            self.size_grip.setVisible(True)
            self._position_corner_controls()
            self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is None and not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
            self._hovered = False
            self.drag_handle.setVisible(False)
            self.size_grip.setVisible(False)
            self.update()
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:  # noqa: N802
        if not self.config.click_through and (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            delta = event.angleDelta().y()
            if delta > 0:
                self.adjust_font_size(2, 1)
            elif delta < 0:
                self.adjust_font_size(-2, -1)
            event.accept()
            return
        super().wheelEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._position_corner_controls()
        if not self._internal_resize and not self.config.click_through:
            prof = self.active_profile()
            prof.width = max(280, self.width())
            if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
                self._save_current_geometry_to_profile()
