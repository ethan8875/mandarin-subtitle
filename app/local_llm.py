"""內嵌本機翻譯引擎管理器：自動托管 bin/llama/llama-server.exe (Vulkan GPU) 與 Qwen3-4B GGUF 模型，免裝 Ollama。"""
from __future__ import annotations

import atexit
import http.client
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from app.config import BASE_DIR

LLAMA_DIR = BASE_DIR / "bin" / "llama"
LLAMA_SERVER_EXE = LLAMA_DIR / "llama-server.exe"
PATCHES_DIR = BASE_DIR / "patches"
VTUBER_PATCH_PATH = PATCHES_DIR / "vtuber_jp" / "vtuber_tw_lora.gguf"
EMBEDDED_MODEL_FILENAME = "qwen3-4b-instruct-2507-q4_K_M.gguf"
EMBEDDED_MODEL_PATH = BASE_DIR / "models" / EMBEDDED_MODEL_FILENAME
EMBEDDED_MODEL_URL = (
    "https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/"
    "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
)
EMBEDDED_MODEL_LABEL = "qwen3:4b (內建)"
_GITHUB_RELEASES_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10"
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
_UNUSED_LLAMA_DLLS = frozenset({
    "llama-bench-impl.dll",
    "llama-batched-bench-impl.dll",
    "llama-cli-impl.dll",
    "llama-completion-impl.dll",
    "llama-fit-params-impl.dll",
    "llama-perplexity-impl.dll",
    "llama-quantize-impl.dll",
})


def is_embedded_ready() -> tuple[bool, bool]:
    """回傳 (是否有 llama-server.exe, 是否有內建 GGUF 模型)。"""
    has_exe = LLAMA_SERVER_EXE.is_file()
    has_model = EMBEDDED_MODEL_PATH.is_file() and EMBEDDED_MODEL_PATH.stat().st_size > 100 * 1024 * 1024
    return has_exe, has_model


def is_vtuber_patch_available() -> bool:
    """檢查 patches/vtuber_jp/vtuber_tw_lora.gguf 是否存在且大於 1 MB。"""
    return VTUBER_PATCH_PATH.is_file() and VTUBER_PATCH_PATH.stat().st_size > 1024 * 1024


def _find_free_port(preferred: int = 18434) -> int:
    for port in (preferred, 0):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
        except OSError:
            continue
    return preferred


def _copy_from_local_ollama(dst: Path) -> bool:
    """若本機 Ollama 已下載過 qwen3:4b-instruct-2507-q4_K_M，直接複製其 GGUF blob 免重抓。"""
    try:
        ollama_root = Path(os.path.expanduser("~")) / ".ollama" / "models"
        mf_path = ollama_root / "manifests" / "registry.ollama.ai" / "library" / "qwen3" / "4b-instruct-2507-q4_K_M"
        if not mf_path.is_file():
            return False
        mf = json.loads(mf_path.read_text("utf-8"))
        for layer in mf.get("layers", []):
            if layer.get("mediaType") == "application/vnd.ollama.image.model":
                blob = ollama_root / "blobs" / layer["digest"].replace(":", "-")
                if blob.is_file() and blob.stat().st_size > 100 * 1024 * 1024:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    tmp = dst.with_suffix(".gguf.part")
                    shutil.copy2(blob, tmp)
                    tmp.replace(dst)
                    return True
    except Exception:
        pass
    return False


def ensure_llama_server(on_status=None) -> Path:
    if LLAMA_SERVER_EXE.is_file():
        return LLAMA_SERVER_EXE
    if on_status:
        on_status("下載內建翻譯引擎 (llama.cpp Vulkan)...")
    req = urllib.request.Request(_GITHUB_RELEASES_API, headers={"User-Agent": "StreamCaption"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        rels = json.loads(resp.read().decode("utf-8"))
    url = None
    for rel in rels:
        for asset in rel.get("assets", []):
            if asset.get("name", "").endswith("win-vulkan-x64.zip"):
                url = asset["browser_download_url"]
                break
        if url:
            break
    if not url:
        raise RuntimeError("找不到 llama.cpp Windows Vulkan 發行檔")
    LLAMA_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = LLAMA_DIR / "_llama_vulkan.zip"
    try:
        req2 = urllib.request.Request(url, headers={"User-Agent": "StreamCaption"})
        with urllib.request.urlopen(req2, timeout=120) as r, open(zip_path, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done, last_pct = 0, -1
            while chunk := r.read(1024 * 256):
                f.write(chunk)
                done += len(chunk)
                if total > 0 and on_status:
                    pct = int(done * 100 / total)
                    if pct != last_pct and pct % 2 == 0:
                        last_pct = pct
                        on_status(f"下載內建翻譯引擎 {pct}% ({done // 1048576}/{total // 1048576} MB)...")
        with zipfile.ZipFile(zip_path) as zf:
            for info in zf.infolist():
                name = Path(info.filename).name
                low = name.lower()
                if name == "llama-server.exe" or (low.endswith(".dll") and low not in _UNUSED_LLAMA_DLLS):
                    with zf.open(info) as src, open(LLAMA_DIR / name, "wb") as dst:
                        shutil.copyfileobj(src, dst)
    finally:
        zip_path.unlink(missing_ok=True)
    if not LLAMA_SERVER_EXE.is_file():
        raise RuntimeError("解壓 llama-server.exe 失敗")
    return LLAMA_SERVER_EXE


def ensure_embedded_model(on_status=None) -> Path:
    if EMBEDDED_MODEL_PATH.is_file() and EMBEDDED_MODEL_PATH.stat().st_size > 100 * 1024 * 1024:
        return EMBEDDED_MODEL_PATH
    if on_status:
        on_status("準備內建 Qwen3-4B 模型...")
    if _copy_from_local_ollama(EMBEDDED_MODEL_PATH):
        return EMBEDDED_MODEL_PATH
    EMBEDDED_MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = EMBEDDED_MODEL_PATH.with_suffix(".gguf.part")
    req = urllib.request.Request(EMBEDDED_MODEL_URL, headers={"User-Agent": "StreamCaption"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done, last_pct = 0, -1
        while chunk := resp.read(1024 * 512):
            out.write(chunk)
            done += len(chunk)
            if total > 0 and on_status:
                pct = int(done * 100 / total)
                if pct != last_pct:
                    last_pct = pct
                    on_status(f"下載內建翻譯模型 {pct}% ({done // 1048576}/{total // 1048576} MB)...")
    tmp.replace(EMBEDDED_MODEL_PATH)
    return EMBEDDED_MODEL_PATH


class EmbeddedLLMServer:
    """背景托管 llama-server.exe 的單例控制器。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._log_file = Path(tempfile.gettempdir()) / "stream_caption_llama_server.log"
        self._port: int = 18434
        self._url: str = ""
        self._active_lora: str = ""
        atexit.register(self.stop)

    @property
    def base_url(self) -> str:
        return self._url

    @property
    def active_lora(self) -> str:
        return self._active_lora

    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None and self._check_health(timeout=0.5)

    def _check_health(self, timeout: float = 1.0) -> bool:
        if not self._port:
            return False
        conn = None
        try:
            conn = http.client.HTTPConnection("127.0.0.1", self._port, timeout=timeout)
            conn.request("GET", "/health")
            resp = conn.getresponse()
            resp.read()
            return resp.status == 200
        except Exception:
            return False
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    def start(self, on_status=None, lora_path: Path | None = None) -> str:
        with self._lock:
            target = str(Path(lora_path)) if (lora_path and Path(lora_path).is_file()) else ""
            if self.is_alive() and self._active_lora == target:
                return self._url
            self._stop_locked()
            exe = ensure_llama_server(on_status)
            model = ensure_embedded_model(on_status)
            self._port = _find_free_port(18434)
            self._url = f"http://127.0.0.1:{self._port}"
            if on_status:
                on_status("啟動內建翻譯引擎 (Qwen3-4B + VTuber 補丁)..." if target else "啟動內建翻譯引擎 (Qwen3-4B)...")
            cmd = [
                str(exe),
                "-m", str(model),
                "--host", "127.0.0.1",
                "--port", str(self._port),
                "-ngl", "99",
                "-c", "2048",
                "-np", "2",
                "--flash-attn", "on",
                "--no-webui",
            ]
            if target:
                cmd.extend(["--lora", target])
            with open(self._log_file, "wb") as lf:
                self._proc = subprocess.Popen(
                    cmd,
                    cwd=str(LLAMA_DIR),
                    stdout=subprocess.DEVNULL,
                    stderr=lf,
                    creationflags=_CREATE_NO_WINDOW,
                )
            deadline = time.monotonic() + 60.0
            while time.monotonic() < deadline:
                if self._proc.poll() is not None:
                    err = ""
                    try:
                        err = self._log_file.read_text("utf-8", errors="replace")[-300:]
                    except Exception:
                        pass
                    self._proc = None
                    self._active_lora = ""
                    raise RuntimeError(f"內建翻譯引擎啟動失敗: {err.strip() or '未知錯誤'}")
                if self._check_health(timeout=0.5):
                    self._active_lora = target
                    threading.Thread(target=self._warmup, daemon=True).start()
                    return self._url
                time.sleep(0.15)
            self._stop_locked()
            raise RuntimeError("內建翻譯引擎啟動逾時 (60s)")

    def _warmup(self) -> None:
        conn = None
        try:
            conn = http.client.HTTPConnection("127.0.0.1", self._port, timeout=30)
            body = json.dumps({"model": "qwen3-4b", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 1})
            conn.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json"})
            conn.getresponse().read()
        except Exception:
            pass
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    def _stop_locked(self) -> None:
        p, self._proc, self._active_lora = self._proc, None, ""
        if p is not None:
            try:
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(timeout=3.0)
                    except subprocess.TimeoutExpired:
                        p.kill()
                        p.wait(timeout=2.0)
            except Exception:
                pass

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()


_INSTANCE: EmbeddedLLMServer | None = None
_INST_LOCK = threading.Lock()


def get_embedded_server() -> EmbeddedLLMServer:
    global _INSTANCE
    with _INST_LOCK:
        if _INSTANCE is None:
            _INSTANCE = EmbeddedLLMServer()
        return _INSTANCE
