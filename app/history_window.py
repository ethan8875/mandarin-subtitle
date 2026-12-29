"""字幕歷史紀錄視窗與 .txt 匯出。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.pipeline import CaptionItem


class HistoryWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("字幕歷史紀錄 — LiveJP Caption")
        self.resize(680, 480)
        self._records: list[CaptionItem] = []

        self.setStyleSheet(
            """
            QWidget { background-color: #161922; color: #E5E7EB; font-family: 'Microsoft JhengHei UI'; }
            QPlainTextEdit {
                background-color: #0F1117; color: #F3F4F6; border: 1px solid #2D3343;
                border-radius: 6px; padding: 8px; font-size: 13px;
            }
            QPushButton {
                background-color: #2563EB; color: white; border: none;
                border-radius: 6px; padding: 6px 14px; font-size: 13px;
            }
            QPushButton:hover { background-color: #1D4ED8; }
            QPushButton#secondary { background-color: #374151; }
            QPushButton#secondary:hover { background-color: #4B5563; }
            """
        )

        layout = QVBoxLayout(self)
        self.text_edit = QPlainTextEdit()
        self.text_edit.setReadOnly(True)
        layout.addWidget(self.text_edit)

        btn_row = QHBoxLayout()
        btn_export_txt = QPushButton("匯出 .txt")
        btn_export_txt.setObjectName("secondary")
        btn_export_txt.clicked.connect(self._export_txt)
        btn_export_srt = QPushButton("匯出 .srt")
        btn_export_srt.clicked.connect(self._export_srt)
        btn_clear = QPushButton("清空紀錄")
        btn_clear.setObjectName("secondary")
        btn_clear.clicked.connect(self.clear)
        btn_row.addStretch()
        btn_row.addWidget(btn_clear)
        btn_row.addWidget(btn_export_txt)
        btn_row.addWidget(btn_export_srt)
        layout.addLayout(btn_row)

    def add_record(self, item: CaptionItem) -> None:
        if not item.is_final:
            return
        spk = f"[{item.speaker_tag}] " if item.speaker_tag else ""
        if item.is_refinement:
            for i, rec in enumerate(self._records):
                if rec.id == item.id:
                    self._records[i] = item
                    break
            self.text_edit.appendPlainText(f"[{item.timestamp}] 修正前句 → {spk}{item.zh}\n")
        else:
            self._records.append(item)
            block = f"[{item.timestamp}] {spk}{item.jp}"
            if item.zh:
                block += f"\n    → {item.zh}"
            self.text_edit.appendPlainText(block + "\n")
        sb = self.text_edit.verticalScrollBar()
        sb.setValue(sb.maximum())

    def clear(self) -> None:
        self._records.clear()
        self.text_edit.clear()

    def _export_txt(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "匯出字幕紀錄",
            str(Path.home() / "Desktop" / "livejp_captions.txt"),
            "Text Files (*.txt)",
        )
        if not path_str:
            return
        lines = []
        for item in self._records:
            spk = f"[{item.speaker_tag}] " if item.speaker_tag else ""
            lines.append(f"[{item.timestamp}] {spk}{item.jp}")
            if item.zh:
                lines.append(f"  {item.zh}")
        Path(path_str).write_text("\n".join(lines), encoding="utf-8")

    @staticmethod
    def _sec_to_srt_time(total_sec: float) -> str:
        ms = int(round((total_sec % 1.0) * 1000))
        s = int(total_sec) % 60
        m = (int(total_sec) // 60) % 60
        h = int(total_sec) // 3600
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    def _export_srt(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "匯出 SRT 字幕檔",
            str(Path.home() / "Desktop" / "livejp_captions.srt"),
            "SubRip Subtitle (*.srt)",
        )
        if not path_str:
            return
        blocks: list[str] = []
        # 以第一句時間為 00:00:00 基準建立標準 SRT 時間軸
        base_sec: int | None = None
        parsed_secs: list[int] = []
        for item in self._records:
            parts = item.timestamp.split(":")
            sec = int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2]) if len(parts) == 3 else 0
            if base_sec is None:
                base_sec = sec
            rel = sec - base_sec
            if rel < 0:
                rel += 86400
            parsed_secs.append(rel)

        for idx, item in enumerate(self._records):
            start_s = float(parsed_secs[idx])
            end_s = float(parsed_secs[idx + 1]) if idx + 1 < len(parsed_secs) else start_s + 3.5
            end_s = min(start_s + 5.0, max(start_s + 1.5, end_s))
            spk = f"[{item.speaker_tag}] " if item.speaker_tag else ""
            text_lines = [f"{spk}{item.jp}"]
            if item.zh:
                text_lines.append(item.zh)
            blocks.append(
                f"{idx + 1}\n"
                f"{self._sec_to_srt_time(start_s)} --> {self._sec_to_srt_time(end_s)}\n"
                + "\n".join(text_lines)
            )
        Path(path_str).write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
