"""Stream Caption 版本常數與 SemVer 比較工具。"""
from __future__ import annotations

import re

APP_VERSION = "v3.5.1"
GITHUB_REPO = "ethan8875/mandarin-subtitle"

_VER_RE = re.compile(r"^[vV]?(\d+(?:\.\d+)*)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")
_FALLBACK_RE = re.compile(r"(\d+(?:\.\d+)*)(?:-([0-9A-Za-z.-]+))?")


def parse_version(tag: str) -> tuple[int, ...]:
    """將版本標籤（如 'v3.5.0'、'3.5.1'、'v3.5.0-beta.1'）解析為可比較的整數 tuple。

    正式版末尾帶 1，pre-release（含 `-...` 後綴）末尾帶 0：
    例如 `v3.5.0-beta.1` -> `(3, 5, 0, 0)` < `v3.5.0` -> `(3, 5, 0, 1)`。
    """
    s = (tag or "").strip()
    if not s:
        return (0, 0, 0, 0)
    m = _VER_RE.match(s) or _FALLBACK_RE.search(s)
    if not m:
        return (0, 0, 0, 0)
    nums = [int(p) for p in m.group(1).split(".")]
    while len(nums) < 3:
        nums.append(0)
    is_final = 0 if m.group(2) else 1
    return tuple(nums + [is_final])
