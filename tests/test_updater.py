"""Task N13 驗收測試：版本解析、GitHub 更新檢查、白名單防 Zip Slip 套用、UI 零溢出與 UpdateOnly.zip 驗證。"""
from __future__ import annotations

import functools
import http.server
import json
import os
import py_compile
import socketserver
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path
from unittest.mock import patch

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))

from app.config import AppConfig
from app.updater import (
    ReleaseInfo,
    apply_update_zip,
    check_for_update,
    is_allowed_update_path,
    relaunch_app,
)
from app.version import APP_VERSION, GITHUB_REPO, parse_version
from scripts.build_releases import VERSION as BUILD_VERSION, build_update_only_zip


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


def test_parse_version() -> None:
    print("=== [1] parse_version Boundary Tests ===")
    assert parse_version("v3.5.0") > parse_version("v3.4.2")
    assert parse_version("v3.5.0") > parse_version("v3.5.0-beta.1")
    assert parse_version("v3.10.0") > parse_version("v3.9.9")
    assert parse_version("3.5.1") > parse_version("v3.5.0")
    assert parse_version("v3.5.0") == parse_version("3.5.0") == (3, 5, 0, 1)
    assert parse_version("v3.5.0-beta.1") == (3, 5, 0, 0)
    assert parse_version("v3.5.1-rc.1") > parse_version("v3.5.0")
    assert parse_version("v3.5") == (3, 5, 0, 1)
    assert parse_version("") == (0, 0, 0, 0)
    assert parse_version("invalid") == (0, 0, 0, 0)
    assert APP_VERSION.startswith("v") and parse_version(APP_VERSION) >= (3, 5, 1, 1)
    assert GITHUB_REPO == "ethan8875/mandarin-subtitle"
    assert BUILD_VERSION == APP_VERSION
    print(f"  PASS parse_version: v3.5.0={parse_version('v3.5.0')}, v3.5.0-beta.1={parse_version('v3.5.0-beta.1')}, v3.10.0={parse_version('v3.10.0')}")


def test_check_for_update() -> None:
    print("\n=== [2] check_for_update Mock API & Offline Silence Tests ===")
    payload_box: list[dict] = []

    class _ApiHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps(payload_box[0]).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    srv = socketserver.TCPServer(("127.0.0.1", 0), _ApiHandler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        api_url = f"http://127.0.0.1:{port}/releases/latest"
        # 2a. Newer release with UpdateOnly.zip
        payload_box[:] = [{
            "tag_name": "v3.6.0",
            "name": "Stream Caption v3.6.0",
            "body": "- 修正字幕穩定度\n- 加速翻譯",
            "html_url": "https://github.com/ethan8875/mandarin-subtitle/releases/tag/v3.6.0",
            "assets": [
                {"name": "Stream_Caption-v3.6.0-Embedded-GPU.zip", "browser_download_url": "https://example.com/full.zip"},
                {"name": "Stream_Caption-v3.6.0-UpdateOnly.zip", "browser_download_url": "https://example.com/UpdateOnly.zip"},
            ],
        }]
        with patch("app.updater.RELEASES_API_URL", api_url):
            info = check_for_update("v3.5.0", timeout=2.0)
        assert info is not None and info.tag == "v3.6.0"
        assert info.update_zip_url == "https://example.com/UpdateOnly.zip"
        assert "修正字幕穩定度" in info.notes

        # 2b. Newer release without UpdateOnly.zip -> empty update_zip_url, keep html_url
        payload_box[:] = [{
            "tag_name": "v3.6.1",
            "name": "v3.6.1",
            "body": "hotfix",
            "html_url": "https://github.com/ethan8875/mandarin-subtitle/releases/tag/v3.6.1",
            "assets": [{"name": "Stream_Caption-v3.6.1-CPU-Laptop.zip", "browser_download_url": "https://example.com/cpu.zip"}],
        }]
        with patch("app.updater.RELEASES_API_URL", api_url):
            info2 = check_for_update("v3.5.0", timeout=2.0)
        assert info2 is not None and info2.update_zip_url == "" and info2.html_url.endswith("/v3.6.1")

        # 2c. Same version -> None
        payload_box[:] = [{"tag_name": "v3.5.0", "name": "v3.5.0", "body": "", "html_url": "", "assets": []}]
        with patch("app.updater.RELEASES_API_URL", api_url):
            assert check_for_update("v3.5.0", timeout=2.0) is None

        # 2d. Offline / unreachable -> silently None
        with patch("app.updater.RELEASES_API_URL", "http://127.0.0.1:1/unreachable"):
            assert check_for_update("v3.5.0", timeout=0.5) is None
    finally:
        srv.shutdown()
        srv.server_close()
    print("  PASS check_for_update: UpdateOnly asset, fallback html_url, up-to-date, offline silence")


def test_apply_update_zip_and_relaunch() -> None:
    print("\n=== [3] apply_update_zip Security Whitelist, Config/Glossary Preservation & Zip Slip Tests ===")
    with tempfile.TemporaryDirectory(prefix="livejp_upd_test_") as tmp_root:
        root = Path(tmp_root)
        sandbox = root / "install"
        serve_dir = root / "http"
        sandbox.mkdir()
        serve_dir.mkdir()

        # 建立既有安裝檔（含使用者 config.json 與自訂詞庫）
        (sandbox / "app").mkdir(parents=True)
        (sandbox / "glossary").mkdir(parents=True)
        orig_ver = 'APP_VERSION = "v3.5.0"\n'
        orig_cfg = '{"cloud_api_key": "MY-SECRET-USER-KEY", "max_lines": 3}\n'
        orig_glossary = b"USER_CUSTOM_GLOSSARY_XLSX_BYTES_12345"
        (sandbox / "app" / "version.py").write_text(orig_ver, encoding="utf-8")
        (sandbox / "config.json").write_text(orig_cfg, encoding="utf-8")
        (sandbox / "glossary" / "vtuber_glossary.xlsx").write_bytes(orig_glossary)

        # 建立含合法更新 + 違規檔案 + Zip Slip 攻擊的 mock UpdateOnly.zip
        zip_path = serve_dir / "Stream_Caption-v3.6.0-UpdateOnly.zip"
        new_ver = 'APP_VERSION = "v3.6.0"\n'
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            # 合法白名單檔案 (5 files)
            zf.writestr("app/version.py", new_ver)
            zf.writestr("app/icons/arrow_up.svg", "<svg/>")
            zf.writestr("extension/content.js", "// updated v3.6.0\n")
            zf.writestr("scripts/build_glossary.py", "# updated\n")
            zf.writestr("README.md", "# Stream Caption v3.6.0\n")
            # 禁止覆蓋之使用者資料與目錄
            zf.writestr("config.json", '{"cloud_api_key": "WIPED"}\n')
            zf.writestr("glossary/vtuber_glossary.xlsx", b"OVERWRITTEN_GLOSSARY")
            zf.writestr("models/sensevoice/model.onnx", b"FAKE")
            zf.writestr(".venv/Scripts/python.exe", b"FAKE")
            zf.writestr("patches/vtuber_jp/patch.json", "{}")
            zf.writestr("bin/chrome_audio.exe", b"FAKE")
            zf.writestr("training_cache/leak.jsonl", "{}")
            # Zip Slip 路徑穿越攻擊
            zf.writestr("../evil.txt", "PWNED")
            zf.writestr("app/../../evil2.py", "PWNED")
            zf.writestr("C:/Windows/Temp/evil3.py", "PWNED")

        handler = functools.partial(_QuietHandler, directory=str(serve_dir))
        srv = socketserver.TCPServer(("127.0.0.1", 0), handler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        statuses: list[str] = []
        try:
            url = f"http://127.0.0.1:{port}/{zip_path.name}"
            updated_count = apply_update_zip(url, base_dir=sandbox, on_status=statuses.append)
        finally:
            srv.shutdown()
            srv.server_close()

        assert updated_count == 5, f"Expected 5 allowed files updated, got {updated_count}"
        assert (sandbox / "app" / "version.py").read_text("utf-8") == new_ver
        assert (sandbox / "app" / "icons" / "arrow_up.svg").read_text("utf-8") == "<svg/>"
        assert (sandbox / "extension" / "content.js").read_text("utf-8") == "// updated v3.6.0\n"
        assert (sandbox / "scripts" / "build_glossary.py").read_text("utf-8") == "# updated\n"
        assert (sandbox / "README.md").read_text("utf-8") == "# Stream Caption v3.6.0\n"

        # 驗證使用者 config.json 與 glossary 原封不動！
        assert (sandbox / "config.json").read_text("utf-8") == orig_cfg, "config.json was overwritten!"
        assert (sandbox / "glossary" / "vtuber_glossary.xlsx").read_bytes() == orig_glossary, "glossary was overwritten!"

        # 驗證所有禁止目錄與 Zip Slip 檔案均不存在！
        for forbidden_rel in (
            "models/sensevoice/model.onnx",
            ".venv/Scripts/python.exe",
            "patches/vtuber_jp/patch.json",
            "bin/chrome_audio.exe",
            "training_cache/leak.jsonl",
        ):
            assert not (sandbox / forbidden_rel).exists(), f"Forbidden file created: {forbidden_rel}"
        assert not (root / "evil.txt").exists(), "Zip Slip ../evil.txt escaped!"
        assert not (root / "evil2.py").exists(), "Zip Slip app/../../evil2.py escaped!"
        assert any("下載更新檔" in s for s in statuses), f"Missing download status: {statuses}"

        # 驗證 relaunch_app 參數（exe 存在 vs fallback pythonw.exe main.py）
        with patch("app.updater.subprocess.Popen") as m_popen:
            relaunch_app(sandbox)
            assert m_popen.called
            cmd, kwargs = m_popen.call_args[0][0], m_popen.call_args[1]
            expected_flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            assert kwargs["creationflags"] == expected_flags
            assert "time.sleep(0.6)" in cmd[2]
            assert "main.py" in cmd[2]

        (sandbox / "LiveJP_Caption.exe").write_bytes(b"MZ")
        with patch("app.updater.subprocess.Popen") as m_popen:
            relaunch_app(sandbox)
            cmd = m_popen.call_args[0][0]
            assert "LiveJP_Caption.exe" in cmd[2]

        (sandbox / "Stream_Caption.exe").write_bytes(b"MZ")
        with patch("app.updater.subprocess.Popen") as m_popen:
            relaunch_app(sandbox)
            cmd = m_popen.call_args[0][0]
            assert "Stream_Caption.exe" in cmd[2]

        print(f"  PASS apply_update_zip: updated={updated_count} allowed files, config.json & glossary preserved, Zip Slip blocked, statuses={statuses}")


def test_settings_window_ui() -> None:
    print("\n=== [4] SettingsWindow.show_update_available() Visibility & Zero-Overflow UI Tests ===")
    from PySide6.QtWidgets import QApplication
    from app.settings_window import SettingsWindow

    app = QApplication.instance() or QApplication([])
    cfg = AppConfig()
    sw = SettingsWindow(cfg)
    sw.show()
    app.processEvents()

    # 初始狀態：版本標籤顯示 APP_VERSION，更新按鈕隱藏
    assert sw._lbl_ver.text() == APP_VERSION
    assert not sw._btn_upd.isVisible(), "Update button should be hidden initially"

    # 呼叫 show_update_available()
    info = ReleaseInfo(
        tag="v3.10.0",
        name="Stream Caption v3.10.0",
        notes="新增即時更新與效能優化",
        update_zip_url="https://example.com/Stream_Caption-v3.10.0-UpdateOnly.zip",
        html_url="https://github.com/ethan8875/mandarin-subtitle/releases/tag/v3.10.0",
    )
    sw.show_update_available(info)
    app.processEvents()

    assert sw._btn_upd.isVisible(), "Update button should become visible"
    assert sw._btn_upd.text() == "更新 v3.10.0"
    assert "新增即時更新" in sw._btn_upd.toolTip()

    # 零橫向溢出驗證：同時檢查預設寬度 (580px) 與最小寬度 (540px)
    for target_w in (580, 540):
        sw.resize(target_w, 748)
        app.processEvents()
        ft = sw._footer
        ft_w = ft.width()
        ft_hint_w = ft.sizeHint().width()
        btn_right = sw._btn_upd.geometry().right()
        ver_right = sw._lbl_ver.geometry().right()
        print(
            f"  Width={target_w}px -> window={sw.width()}px, footer={ft_w}px, "
            f"footer_hint={ft_hint_w}px, ver_right={ver_right}px, btn_right={btn_right}px"
        )
        assert sw.width() == target_w, f"Window forced wider than {target_w}px -> {sw.width()}px"
        assert ft_hint_w <= ft_w, f"Footer horizontal overflow: sizeHint {ft_hint_w}px > width {ft_w}px"
        assert btn_right < ft_w, f"Update button clipped: right={btn_right}px >= footer={ft_w}px"

    # 點擊按鈕發出 update_requested signal（帶 ReleaseInfo）
    emitted: list[ReleaseInfo] = []
    sw.update_requested.connect(emitted.append)
    sw._btn_upd.click()
    app.processEvents()
    assert len(emitted) == 1 and emitted[0].tag == "v3.10.0"
    assert not sw._btn_upd.isEnabled() and sw._btn_upd.text() == "更新中..."

    # 無 update_zip_url 時改開瀏覽器
    sw.reset_update_button()
    info_web = ReleaseInfo(
        tag="v3.10.1",
        name="v3.10.1",
        notes="",
        update_zip_url="",
        html_url="https://github.com/ethan8875/mandarin-subtitle/releases/tag/v3.10.1",
    )
    sw.show_update_available(info_web)
    with patch("app.settings_window.webbrowser.open") as m_open:
        sw._btn_upd.click()
        m_open.assert_called_once_with(info_web.html_url)
    assert len(emitted) == 1, "Fallback browser click should not emit update_requested"

    sw.close()
    print("  PASS SettingsWindow UI: visibility, tooltip, signal, browser fallback, 0px horizontal overflow at 580px & 540px")


def test_build_update_only_zip() -> None:
    print("\n=== [5] scripts/build_releases.py UpdateOnly.zip Verification ===")
    with tempfile.TemporaryDirectory(prefix="livejp_dist_test_") as td:
        zpath = build_update_only_zip(Path(td))
        assert zpath.is_file()
        assert zpath.name == f"Stream_Caption-{APP_VERSION}-UpdateOnly.zip"
        size_kb = zpath.stat().st_size / 1024.0
        with zipfile.ZipFile(zpath, "r") as zf:
            names = zf.namelist()
        assert "main.py" in names
        assert "app/version.py" in names
        assert "app/updater.py" in names
        assert "app/settings_window.py" in names
        assert "requirements.txt" in names
        assert any(n.startswith("app/icons/") and n.endswith(".svg") for n in names)
        assert any(n.startswith("extension/") for n in names)
        assert any(n.startswith("scripts/") and n.endswith(".py") for n in names)
        assert any(n.startswith("scripts/") and n.endswith(".cs") for n in names)

        # 所有收錄檔案必須 100% 通過 updater 白名單！
        rejected = [n for n in names if is_allowed_update_path(n) is None]
        assert not rejected, f"UpdateOnly.zip contains files rejected by updater whitelist: {rejected}"

        # 絕不含 config.json、glossary、個資、模型、.venv、bin、patches
        forbidden = [
            n for n in names
            if n == "config.json"
            or any(b in n for b in ("glossary/", "bin/", "models/", ".venv/", "patches/", "training_cache/", "PROGRESS.md", "tasks/", "研發歷程"))
        ]
        assert not forbidden, f"Forbidden/private files found in UpdateOnly.zip: {forbidden}"
        print(f"  PASS UpdateOnly.zip: {zpath.name}, {len(names)} files, {size_kb:.1f} KB, 0 forbidden/private files")


def test_py_compile_all() -> None:
    print("\n=== [6] Full Project py_compile Verification ===")
    targets = [BASE_DIR / "main.py"]
    for folder in ("app", "scripts", "tests"):
        targets.extend(sorted((BASE_DIR / folder).glob("*.py")))
    for p in targets:
        py_compile.compile(str(p), doraise=True)
    print(f"  PASS py_compile: {len(targets)} Python files compiled with 0 errors")


if __name__ == "__main__":
    test_parse_version()
    test_check_for_update()
    test_apply_update_zip_and_relaunch()
    test_settings_window_ui()
    test_build_update_only_zip()
    test_py_compile_all()
    print("\nALL UPDATER ACCEPTANCE TESTS PASSED!")
