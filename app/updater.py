"""Stream Caption 輕量級自動更新器（純 Python 標準庫，白名單安全覆蓋 + 自動重啟）。"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.config import BASE_DIR
from app.version import APP_VERSION, GITHUB_REPO, parse_version

USER_AGENT = "StreamCaption"
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"

_ROOT_ALLOWED = frozenset({"main.py", "README.md", "操作手冊.md", "requirements.txt"})
_FORBIDDEN_ROOTS = frozenset({
    "config.json",
    "models",
    ".venv",
    "glossary",
    "patches",
    "bin",
    "training_cache",
})
_DRIVE_RE = re.compile(r"^[A-Za-z]:")


@dataclass
class ReleaseInfo:
    tag: str
    name: str
    notes: str
    update_zip_url: str
    html_url: str


def _urlopen(req: urllib.request.Request, timeout: float):
    host = (urllib.parse.urlsplit(req.full_url).hostname or "").lower()
    if host in ("127.0.0.1", "localhost", "::1"):
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def check_for_update(current_version: str = APP_VERSION, timeout: float = 4.0) -> ReleaseInfo | None:
    """背景檢查 GitHub Releases 最新版本；無更新或網路異常時靜默回傳 None。"""
    try:
        req = urllib.request.Request(
            RELEASES_API_URL,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/vnd.github+json",
            },
        )
        with _urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        if not isinstance(data, dict):
            return None

        latest_tag = str(data.get("tag_name") or "").strip()
        if not latest_tag or parse_version(latest_tag) <= parse_version(current_version):
            return None

        update_zip_url = ""
        for asset in data.get("assets") or []:
            if not isinstance(asset, dict):
                continue
            aname = str(asset.get("name") or "")
            if "updateonly" in aname.lower() and aname.lower().endswith(".zip"):
                update_zip_url = str(asset.get("browser_download_url") or "").strip()
                if update_zip_url:
                    break

        name = str(data.get("name") or latest_tag).strip()
        notes = str(data.get("body") or "").strip()
        html_url = str(data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases/tag/{latest_tag}").strip()
        return ReleaseInfo(
            tag=latest_tag,
            name=name,
            notes=notes,
            update_zip_url=update_zip_url,
            html_url=html_url,
        )
    except Exception:
        return None


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    return ((info.external_attr >> 16) & 0o170000) == 0o120000


def _detect_wrapper_prefix(names: list[str]) -> str:
    """僅當壓縮檔內有單一頂層資料夾且其內直接包含 main.py 時，才剝離該頂層目錄。"""
    tops: set[str] = set()
    norm_names: set[str] = set()
    for raw in names:
        norm = raw.replace("\\", "/")
        if not norm or norm.startswith("/") or _DRIVE_RE.match(norm):
            continue
        parts = [p for p in norm.split("/") if p]
        if not parts or any(p in (".", "..") for p in parts):
            continue
        tops.add(parts[0])
        norm_names.add("/".join(parts))
    if len(tops) == 1:
        top = next(iter(tops))
        if top not in _FORBIDDEN_ROOTS and top not in {"app", "extension", "scripts"}:
            if f"{top}/main.py" in norm_names:
                return f"{top}/"
    return ""


def is_allowed_update_path(raw_name: str, strip_prefix: str = "") -> tuple[str, ...] | None:
    """嚴格白名單路徑檢核與防 Zip Slip；合法時回傳相對路徑段落 tuple，否則回傳 None。"""
    if not raw_name or "\x00" in raw_name or raw_name.endswith(("/", "\\")):
        return None
    norm = raw_name.replace("\\", "/")
    if norm.startswith("/") or _DRIVE_RE.match(norm):
        return None
    if strip_prefix and norm.startswith(strip_prefix):
        norm = norm[len(strip_prefix):]
    if not norm or norm.startswith("/") or _DRIVE_RE.match(norm):
        return None

    parts = norm.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None

    root = parts[0]
    if root.lower() in _FORBIDDEN_ROOTS or root in _FORBIDDEN_ROOTS:
        return None

    if len(parts) == 1:
        return tuple(parts) if root in _ROOT_ALLOWED else None
    if len(parts) == 2:
        if root == "app" and parts[1].endswith(".py"):
            return tuple(parts)
        if root == "scripts" and (parts[1].endswith(".py") or parts[1].endswith(".cs")):
            return tuple(parts)
    if len(parts) == 3 and root == "app" and parts[1] == "icons" and parts[2].endswith(".svg"):
        return tuple(parts)
    if root == "extension" and len(parts) >= 2 and all(not p.startswith(".") for p in parts[1:]):
        return tuple(parts)
    return None


def apply_update_zip(
    zip_url: str,
    base_dir: Path = BASE_DIR,
    on_status: Callable[[str], None] | None = None,
) -> int:
    """下載 UpdateOnly.zip 並依嚴格白名單安全覆蓋程式碼，絕不動使用者設定與資料。"""
    def _emit(msg: str) -> None:
        if on_status is not None:
            try:
                on_status(msg)
            except Exception:
                pass

    if not zip_url or not zip_url.lower().startswith(("http://", "https://")):
        raise ValueError("無效的更新檔網址")

    base_resolved = Path(base_dir).resolve()
    tmp_zip_path: Path | None = None
    try:
        _emit("下載更新檔...")
        req = urllib.request.Request(zip_url, headers={"User-Agent": USER_AGENT})
        with tempfile.NamedTemporaryFile(prefix="stream_caption_upd_", suffix=".zip", delete=False) as tf:
            tmp_zip_path = Path(tf.name)
            with _urlopen(req, timeout=30.0) as resp:
                while chunk := resp.read(65536):
                    tf.write(chunk)

        _emit("正在套用更新...")
        updated = 0
        with zipfile.ZipFile(tmp_zip_path, "r") as zf:
            infos = zf.infolist()
            strip_prefix = _detect_wrapper_prefix([i.filename for i in infos])
            for info in infos:
                if info.is_dir() or _is_zip_symlink(info):
                    continue
                rel_parts = is_allowed_update_path(info.filename, strip_prefix=strip_prefix)
                if rel_parts is None:
                    continue

                dest = (base_resolved / Path(*rel_parts)).resolve()
                if not dest.is_relative_to(base_resolved) or dest == base_resolved:
                    continue

                dest.parent.mkdir(parents=True, exist_ok=True)
                payload = zf.read(info)
                with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".upd_", delete=False) as out_f:
                    tmp_dest = Path(out_f.name)
                    out_f.write(payload)
                try:
                    os.replace(tmp_dest, dest)
                except Exception:
                    tmp_dest.unlink(missing_ok=True)
                    raise
                updated += 1

        _emit(f"更新完成（{updated} 個檔案），即將重啟...")
        return updated
    finally:
        if tmp_zip_path is not None:
            tmp_zip_path.unlink(missing_ok=True)


def relaunch_app(base_dir: Path = BASE_DIR) -> None:
    """延遲 0.6s 等舊行程釋放單例 Mutex 後，以獨立無主控台行程重啟 Stream Caption。"""
    base = Path(base_dir).resolve()
    exe = base / "Stream_Caption.exe"
    if not exe.is_file():
        exe = base / "LiveJP_Caption.exe"
    pyw = base / ".venv" / "Scripts" / "pythonw.exe"
    py_fallback = str(pyw) if pyw.is_file() else sys.executable

    if exe.is_file():
        target_cmd = [str(exe)]
    else:
        target_cmd = [py_fallback, str(base / "main.py")]

    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    helper_code = (
        "import subprocess,time;"
        "time.sleep(0.6);"
        f"subprocess.Popen({target_cmd!r},cwd={str(base)!r},creationflags={flags},close_fds=True)"
    )
    subprocess.Popen(
        [py_fallback, "-c", helper_code],
        cwd=str(base),
        creationflags=flags,
        close_fds=True,
    )
