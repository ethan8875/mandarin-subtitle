"""日文漢字假名標音 (Furigana) 模組，使用輕量 pykakasi（<1ms/句）。"""
from __future__ import annotations

import re

_KANJI_RE = re.compile(r"[\u4e00-\u9fff々]")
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


def add_furigana(jp_text: str) -> str:
    """為含日文漢字的詞彙加上平假名讀音，例如「雑談」→「雑談(ざつだん)」。"""
    if not jp_text or not _KANJI_RE.search(jp_text):
        return jp_text
    kks = _get_kakasi()
    if kks is None:
        return jp_text

    out: list[str] = []
    for item in kks.convert(jp_text):
        orig = item.get("orig", "")
        hira = item.get("hira", "")
        if orig and hira and _KANJI_RE.search(orig) and orig != hira:
            out.append(f"{orig}({hira})")
        else:
            out.append(orig)
    return "".join(out)
