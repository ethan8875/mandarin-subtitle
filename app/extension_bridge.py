"""本機零相依瀏覽器擴充功能 HTTP 橋接伺服器（127.0.0.1:18435，含 CORS 與 Private Network Access 標頭）。"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18435
_MAX_BODY_BYTES = 65536


@dataclass
class ExtensionVideoRect:
    """瀏覽器擴充回報的 1px 精準影片邏輯螢幕座標。"""
    left: int
    top: int
    width: int
    height: int
    is_fullscreen: bool = False
    title: str = ""
    url: str = ""
    updated_at: float = 0.0


class _BridgeHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True


class ExtensionBridge:
    """接收瀏覽器擴充 POST /video_rect 心跳與影片 DOM 座標的本機輕量伺服器。"""

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
        self.host = host
        self.port = port
        self._lock = threading.Lock()
        self._server: _BridgeHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._last_seen: float = 0.0
        self._rect: ExtensionVideoRect | None = None

    @property
    def is_running(self) -> bool:
        return self._server is not None

    def _update_payload(self, data: dict) -> None:
        now = time.monotonic()
        has_video = bool(data.get("has_video", False))
        rect: ExtensionVideoRect | None = None
        if has_video:
            try:
                left = int(round(float(data["left"])))
                top = int(round(float(data["top"])))
                width = int(round(float(data["width"])))
                height = int(round(float(data["height"])))
                if width > 0 and height > 0:
                    rect = ExtensionVideoRect(
                        left=left,
                        top=top,
                        width=width,
                        height=height,
                        is_fullscreen=bool(data.get("is_fullscreen", False)),
                        title=str(data.get("title", "") or ""),
                        url=str(data.get("url", "") or ""),
                        updated_at=now,
                    )
            except (KeyError, TypeError, ValueError):
                rect = None
        with self._lock:
            self._last_seen = now
            self._rect = rect

    def is_connected(self, max_age: float = 4.0) -> bool:
        with self._lock:
            return self._last_seen > 0.0 and (time.monotonic() - self._last_seen) <= max_age

    def get_video_rect(self, max_age: float = 2.0) -> ExtensionVideoRect | None:
        with self._lock:
            r = self._rect
            if r is None or (time.monotonic() - r.updated_at) > max_age:
                return None
            return r

    def start(self) -> bool:
        with self._lock:
            if self._server is not None:
                return True
            bridge = self

            class _Handler(BaseHTTPRequestHandler):
                def _send_cors_headers(self) -> None:
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type")
                    self.send_header("Access-Control-Allow-Private-Network", "true")

                def _send_json(self, code: int, obj: dict) -> None:
                    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                    self.send_response(code)
                    self._send_cors_headers()
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def do_OPTIONS(self) -> None:
                    self.send_response(204)
                    self._send_cors_headers()
                    self.send_header("Content-Length", "0")
                    self.end_headers()

                def do_GET(self) -> None:
                    path = self.path.split("?", 1)[0]
                    if path in ("/", "/health", "/status"):
                        self._send_json(200, {"ok": True, "connected": bridge.is_connected()})
                    else:
                        self._send_json(404, {"ok": False, "error": "not_found"})

                def do_POST(self) -> None:
                    path = self.path.split("?", 1)[0]
                    if path != "/video_rect":
                        self._send_json(404, {"ok": False, "error": "not_found"})
                        return
                    try:
                        length = int(self.headers.get("Content-Length", "0"))
                    except ValueError:
                        length = 0
                    if length <= 0 or length > _MAX_BODY_BYTES:
                        self._send_json(400, {"ok": False, "error": "invalid_length"})
                        return
                    try:
                        raw = self.rfile.read(length)
                        data = json.loads(raw.decode("utf-8"))
                        if not isinstance(data, dict):
                            raise ValueError("JSON body must be an object")
                    except Exception:
                        self._send_json(400, {"ok": False, "error": "invalid_json"})
                        return
                    bridge._update_payload(data)
                    self._send_json(200, {"ok": True})

                def log_message(self, format: str, *args) -> None:
                    return

            try:
                srv = _BridgeHTTPServer((self.host, self.port), _Handler)
            except OSError:
                return False
            th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.25}, name="ExtensionBridge", daemon=True)
            self._server = srv
            self._thread = th
            th.start()
            return True

    def stop(self) -> None:
        with self._lock:
            srv, th = self._server, self._thread
            self._server = None
            self._thread = None
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass
        if th is not None and th.is_alive():
            th.join(timeout=1.5)


_BRIDGE_LOCK = threading.Lock()
_BRIDGE: ExtensionBridge | None = None


def get_extension_bridge() -> ExtensionBridge:
    global _BRIDGE
    with _BRIDGE_LOCK:
        if _BRIDGE is None:
            _BRIDGE = ExtensionBridge()
        return _BRIDGE
