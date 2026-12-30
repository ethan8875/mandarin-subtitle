"""Excel VTuber/遊戲詞彙表載入、平假名讀音模糊校正（自動保留ちゃん/くん/さん敬稱）與動態關鍵字檢索。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

import openpyxl

_HONORIFICS = ("ちゃん", "くん", "さん", "たん", "さま", "様", "先輩", "氏")
_KAKASI = None


def _get_kakasi():
    global _KAKASI
    if _KAKASI is None:
        try:
            import pykakasi

            _KAKASI = pykakasi.kakasi()
        except Exception:
            _KAKASI = False
    return _KAKASI if _KAKASI is not False else None


def _to_hiragana(text: str) -> str:
    kks = _get_kakasi()
    if kks is None or not text:
        return text
    return "".join(item.get("hira", item.get("orig", "")) for item in kks.convert(text))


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
    - 含「校正/修正」字樣的工作表：直接取代常見聽錯字。
    - Hololive / VSPO 成員表：自動建立平假名讀音索引，即使 ASR 把漢字寫錯（例如「猫田つなちゃん」），
      也能 <0.5ms 自動修成「猫汰つなちゃん」並完整保留敬稱（ちゃん/くん/さん/たん/様），不需在 Excel 窮舉敬稱。
    """

    def __init__(self, glossary_dir_or_file: str | Path) -> None:
        self.path = Path(glossary_dir_or_file)
        self.entries: list[GlossaryEntry] = []
        self.loaded_files: list[str] = []
        self._keyword_index: list[tuple[str, int]] = []
        self._jp_corrections: list[tuple[str, str]] = []
        # (hiragana_reading, canonical_jp_name) — 僅收錄讀音 >= 4 字的成員全名，避免短詞誤改
        self._phonetic_names: list[tuple[str, str]] = []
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
        self._phonetic_names.clear()
        seen_corr: set[str] = set()
        seen_phonetic: set[str] = set()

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
                    is_member_sheet = any(k in sheet_name.lower() for k in ("hololive", "vspo"))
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

                        # 自動為 Hololive / VSPO 成員建立平假名讀音索引（用於同音錯字自動校正）
                        if is_member_sheet and src == target and not src.isascii():
                            hira = _to_hiragana(src)
                            if len(hira) >= 4 and hira not in seen_phonetic:
                                seen_phonetic.add(hira)
                                self._phonetic_names.append((hira, src))

                        for kw in {src, *aliases}:
                            norm = kw.lower().strip()
                            if len(norm) >= 1:
                                self._keyword_index.append((norm, idx))
            finally:
                wb.close()

        self._keyword_index.sort(key=lambda x: len(x[0]), reverse=True)
        self._jp_corrections.sort(key=lambda x: len(x[0]), reverse=True)
        self._phonetic_names.sort(key=lambda x: len(x[0]), reverse=True)
        return len(self.entries)

    def _phonetic_correct_names(self, jp_text: str) -> str:
        """透過平假名讀音比對修正同音異字成員名，並完整保留後方的 ちゃん/くん/さん/様 敬稱。"""
        kks = _get_kakasi()
        if kks is None or not self._phonetic_names or not jp_text:
            return jp_text

        tokens = kks.convert(jp_text)
        if not tokens:
            return jp_text

        origs = [t.get("orig", "") for t in tokens]
        hiras = [t.get("hira", t.get("orig", "")) for t in tokens]
        n = len(tokens)
        out: list[str] = []
        i = 0

        while i < n:
            matched = False
            # 最多合併連續 4 個 token 檢查是否與某成員全名讀音完全一致
            acc_hira = ""
            acc_orig = ""
            max_end = min(n, i + 4)
            for j in range(i, max_end):
                acc_hira += hiras[j]
                acc_orig += origs[j]
                # 若結尾帶敬稱（例如「つなちゃん」被切在同一個 token），先拆開比對再把敬稱接回去
                suffix = ""
                core_hira = acc_hira
                for hon in _HONORIFICS:
                    hon_hira = _to_hiragana(hon)
                    if core_hira.endswith(hon_hira) and len(core_hira) > len(hon_hira) + 3:
                        core_hira = core_hira[: -len(hon_hira)]
                        suffix = hon if acc_orig.endswith(hon) else hon_hira
                        break

                for name_hira, canonical in self._phonetic_names:
                    if core_hira == name_hira:
                        out.append(canonical + suffix)
                        i = j + 1
                        matched = True
                        break
                if matched:
                    break

            if not matched:
                out.append(origs[i])
                i += 1

        return "".join(out)

    def correct_jp_text(self, jp_text: str) -> str:
        """先套用 Excel 明確校正表，再套用平假名讀音模糊校正（自動保留敬稱）。"""
        if not jp_text:
            return jp_text
        out = jp_text
        for wrong, correct in self._jp_corrections:
            if wrong in out:
                out = out.replace(wrong, correct)
        out = self._phonetic_correct_names(out)
        return out

    def get_hotwords(self, title_hint: str = "", max_words: int = 8) -> str:
        """根據目前直播標題，從詞彙表挑出最相關的日文專有名詞給 Whisper 當作 hotwords。"""
        if not self.entries:
            return ""
        words: list[str] = []
        seen: set[str] = set()
        if title_hint:
            for e in self.match(title_hint, max_entries=6):
                for w in (e.source, *e.aliases[:2]):
                    if w not in seen and len(w) >= 2:
                        seen.add(w)
                        words.append(w)
                        if len(words) >= max_words:
                            return " ".join(words)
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
