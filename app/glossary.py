"""Excel VTuber 詞彙表載入、日文辨識自動校正、Whisper Hotwords 與動態關鍵字檢索。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

import openpyxl


@dataclass(frozen=True)
class GlossaryEntry:
    source: str
    aliases: tuple[str, ...]
    target: str
    note: str
    category: str


class GlossaryManager:
    """
    自動掃描 glossary/ 資料夾內所有 .xlsx 檔案：
    - 一般工作表（Hololive / VSPO / 直播與宅文化用語 / 自訂補充）：供翻譯動態對照 + Whisper hotwords。
    - 含「校正」字樣的工作表（例如「語音辨識校正」）：直接把 Whisper 容易聽錯的日文原文校正為正確日文。
    """

    def __init__(self, glossary_dir_or_file: str | Path) -> None:
        self.path = Path(glossary_dir_or_file)
        self.entries: list[GlossaryEntry] = []
        self.loaded_files: list[str] = []
        self._keyword_index: list[tuple[str, int]] = []
        # (wrong_text, correct_jp) — 長詞優先取代
        self._jp_corrections: list[tuple[str, str]] = []
        self.load()

    def _iter_excel_files(self) -> list[Path]:
        if not self.path.exists():
            return []
        if self.path.is_file() and self.path.suffix.lower() == ".xlsx":
            return [self.path]
        if self.path.is_dir():
            return sorted(
                p for p in self.path.glob("*.xlsx")
                if not p.name.startswith("~$")
            )
        return []

    def load(self) -> int:
        self.entries.clear()
        self.loaded_files.clear()
        self._keyword_index.clear()
        self._jp_corrections.clear()
        seen_corr: set[str] = set()

        for xlsx_path in self._iter_excel_files():
            try:
                wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
            except Exception:
                continue
            self.loaded_files.append(xlsx_path.name)
            try:
                for sheet_name in wb.sheetnames:
                    ws = wb[sheet_name]
                    is_correction_sheet = ("校正" in sheet_name) or ("修正" in sheet_name)
                    for row_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                        if row_idx == 1:
                            continue
                        if not row or not row[0] or not row[2]:
                            continue
                        src = str(row[0]).strip()
                        if src.startswith("（範例）") or src.startswith("(範例)"):
                            continue
                        alias_raw = str(row[1]).strip() if len(row) > 1 and row[1] else ""
                        target = str(row[2]).strip()
                        note = str(row[3]).strip() if len(row) > 3 and row[3] else ""

                        aliases = tuple(
                            a.strip()
                            for a in re.split(r"[,，、/]", alias_raw)
                            if a.strip()
                        )

                        if is_correction_sheet:
                            for wrong in (src, *aliases):
                                if wrong and wrong != target and wrong not in seen_corr:
                                    seen_corr.add(wrong)
                                    self._jp_corrections.append((wrong, target))
                            continue

                        idx = len(self.entries)
                        entry = GlossaryEntry(
                            source=src,
                            aliases=aliases,
                            target=target,
                            note=note,
                            category=f"{xlsx_path.stem}/{sheet_name}",
                        )
                        self.entries.append(entry)

                        for kw in {src, *aliases}:
                            norm = kw.lower().strip()
                            if len(norm) >= 1:
                                self._keyword_index.append((norm, idx))
            finally:
                wb.close()

        self._keyword_index.sort(key=lambda x: len(x[0]), reverse=True)
        self._jp_corrections.sort(key=lambda x: len(x[0]), reverse=True)
        return len(self.entries)

    def correct_jp_text(self, jp_text: str) -> str:
        """依「語音辨識校正」工作表自動修正 Whisper 辨識出的日文原文。"""
        if not jp_text or not self._jp_corrections:
            return jp_text
        out = jp_text
        for wrong, correct in self._jp_corrections:
            if wrong in out:
                out = out.replace(wrong, correct)
        return out

    def get_hotwords(self, title_hint: str = "", max_words: int = 8) -> str:
        """根據目前直播標題，從詞彙表挑出最相關的日文專有名詞給 Whisper 當作 hotwords。"""
        if not self.entries:
            return ""
        words: list[str] = []
        seen: set[str] = set()

        # 先把直播標題命中的人名/詞條放最前面（含其主要別稱）
        if title_hint:
            matched = self.match(title_hint, max_entries=8)
            for e in matched:
                for w in (e.source, *e.aliases[:2]):
                    if w not in seen and len(w) >= 2:
                        seen.add(w)
                        words.append(w)
                        if len(words) >= max_words:
                            return " ".join(words)

        # 補上幾個最常見直播詞協助 Whisper 鎖定語境
        for fallback in ("スパチャ", "雑談", "歌枠", "コラボ", "ぶいすぽ", "ホロライブ"):
            if fallback not in seen and len(words) < max_words:
                seen.add(fallback)
                words.append(fallback)
        return " ".join(words)

    def match(
        self,
        text: str,
        context_texts: list[str] | None = None,
        streamer_hint: str = "",
        max_entries: int = 15,
    ) -> list[GlossaryEntry]:
        if not self.entries:
            return []

        combined = text.lower()
        if context_texts:
            combined += " " + " ".join(t.lower() for t in context_texts[-3:])
        if streamer_hint:
            combined += " " + streamer_hint.lower()

        matched_indices: list[int] = []
        seen: set[int] = set()

        for kw, idx in self._keyword_index:
            if len(kw) == 1 and kw.isascii():
                continue
            if kw in combined and idx not in seen:
                seen.add(idx)
                matched_indices.append(idx)
                if len(matched_indices) >= max_entries:
                    break

        return [self.entries[i] for i in matched_indices]

    @staticmethod
    def format_for_prompt(entries: list[GlossaryEntry]) -> str:
        if not entries:
            return ""
        lines = []
        for e in entries:
            alias_part = f"（別稱：{', '.join(e.aliases[:3])}）" if e.aliases else ""
            lines.append(f"- {e.source}{alias_part} → {e.target}")
        return "\n".join(lines)
