"""一鍵產出 Stream Caption 發行包（三完整版 + UpdateOnly 輕量更新包 + 可選獨立 VTuber 補丁包，零個資、零 API Key）。"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))

from app.config import AppConfig
from app.local_llm import PATCHES_DIR, _UNUSED_LLAMA_DLLS
from app.version import APP_VERSION as VERSION

DIST_DIR = BASE_DIR / "dist"

COMMON_FILES = [
    "main.py",
    "README.md",
    "操作手冊.md",
    "LICENSE",
    "Stream_Caption.exe",
    "bin/chrome_audio.exe",
    "glossary/vtuber_glossary.xlsx",
    "scripts/build_glossary.py",
    "scripts/chrome_audio.cs",
    "scripts/launcher.cs",
    "scripts/app_icon.ico",
    "extension/manifest.json",
    "extension/content.js",
    "extension/安裝說明.txt",
]

CPU_REQUIREMENTS = "\n".join([
    "PySide6-Essentials>=6.7.0",
    "onnxruntime>=1.18.0",
    "PyAudioWPatch>=0.2.12.6",
    "numpy>=1.26.0",
    "pykakasi>=2.3.0",
]) + "\n"

SETUP_COMMON_HEAD = """@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo [1/5] Checking Python 3.11 / 3.12 environment...
set "P="
set "USE_UV="
set "UV_CMD="

for %%v in (3.11 3.12) do (
  if not defined P (
    py -%%v -c "import sys; raise SystemExit(0 if (3,11)<=sys.version_info[:2]<=(3,12) else 1)" >nul 2>nul && set "P=py -%%v"
  )
)

if not defined P (
  for /f "delims=" %%I in ('where python 2^>nul') do (
    if not defined P (
      echo "%%I" | findstr /i "WindowsApps" >nul || (
        "%%I" -c "import sys; raise SystemExit(0 if (3,11)<=sys.version_info[:2]<=(3,12) else 1)" >nul 2>nul && set P="%%I"
      )
    )
  )
)

if not defined P (
  echo [Info] Python 3.11/3.12 not found ^(or only newer 3.13+ installed^).
  echo [Info] Auto-downloading standalone Python 3.11 via uv ^(will NOT affect your system Python^)...
  where uv >nul 2>nul && set "UV_CMD=uv"
  if not defined UV_CMD (
    if not exist "%TEMP%\\stream_caption_uv\\uv.exe" (
      mkdir "%TEMP%\\stream_caption_uv" 2>nul
      curl.exe -fsSL -o "%TEMP%\\stream_caption_uv\\uv.zip" "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" || goto E_UV
      tar -xf "%TEMP%\\stream_caption_uv\\uv.zip" -C "%TEMP%\\stream_caption_uv" || goto E_UV
      del /q "%TEMP%\\stream_caption_uv\\uv.zip" 2>nul
    )
    set UV_CMD="%TEMP%\\stream_caption_uv\\uv.exe"
  )
  set "USE_UV=1"
)

echo [2/5] Preparing virtual environment ^(.venv^)...
set "PY=.venv\\Scripts\\python.exe"
if exist ".venv" if not exist "%PY%" rmdir /s /q ".venv"
if not exist "%PY%" (
  if defined USE_UV (
    %UV_CMD% venv .venv --python 3.11 --managed-python --seed || goto E_VENV
  ) else (
    %P% -m venv .venv || goto E_VENV
  )
)

echo [3/5] Installing required packages...
"""

SETUP_TRIM_QT = (
    'echo [4/5] Trimming Qt and preparing base speech models...\n'
    '"%PY%" -c "import shutil as S,pathlib as P;d=P.Path(\'.venv/Lib/site-packages/PySide6\');'
    'm=\'Core Gui Widgets Svg SvgWidgets\'.split();'
    'k={*\'__init__.py _config.py _git_pyside_version.py py.typed pyside6.abi3.dll support plugins\'.split(),'
    '*(f\'Qt{x}.pyd\'for x in m),*(f\'Qt6{x}.dll\'for x in m)};'
    '[S.rmtree(x,1)if x.is_dir()else x.unlink(1)for x in d.iterdir()if x.name not in k and x.name.lower()[:5]not in{\'msvcp\',\'vcrun\',\'concr\',\'d3dco\'}];'
    '[S.rmtree(x,1)for x in(d/\'plugins\').iterdir()if x.name not in\'platforms styles imageformats iconengines\'.split()]"\n'
)

SETUP_TAIL = """echo [5/5] Checking glossary and launcher...
if not exist glossary\\vtuber_glossary.xlsx "%PY%" scripts\\build_glossary.py
set "C=C:\\Windows\\Microsoft.NET\\Framework64\\v4.0.30319\\csc.exe"
if exist "%C%" (
  if not exist bin mkdir bin
  if not exist bin\\chrome_audio.exe "%C%" /nologo /t:exe /out:bin\\chrome_audio.exe scripts\\chrome_audio.cs
  if not exist Stream_Caption.exe "%C%" /nologo /t:winexe /r:System.Windows.Forms.dll /win32icon:scripts\\app_icon.ico /out:Stream_Caption.exe scripts\\launcher.cs
)
echo.
echo Setup Complete! Double-click Stream_Caption.exe to start.
pause & exit /b 0

:E_UV
echo [ERR] Failed to download uv / standalone Python 3.11. Check internet connection or firewall.
pause & exit /b 1
:E_VENV
echo [ERR] Failed to create .venv virtual environment. Make sure you extracted the .zip first.
pause & exit /b 1
:E_PIP
echo [ERR] Failed to install Python packages. Check internet connection and try again.
pause & exit /b 1
:E_MODEL
echo [ERR] Failed to download base speech models. Check internet connection and try again.
pause & exit /b 1
"""


def _make_setup_bat(cuda: bool, embedded_llm: bool) -> str:
    parts = [SETUP_COMMON_HEAD]
    if cuda:
        parts.append(
            'if defined USE_UV (\n'
            '  %UV_CMD% pip install --python "%PY%" --no-cache -r requirements.txt || goto E_PIP\n'
            '  %UV_CMD% pip install --python "%PY%" --no-cache --no-deps nvidia-cublas-cu12\n'
            ') else (\n'
            '  "%PY%" -m pip install --no-cache-dir -r requirements.txt || goto E_PIP\n'
            '  "%PY%" -m pip install --no-cache-dir --no-deps nvidia-cublas-cu12\n'
            ')\n'
        )
    else:
        parts.append(
            'if defined USE_UV (\n'
            '  %UV_CMD% pip install --python "%PY%" --no-cache -r requirements.txt || goto E_PIP\n'
            ') else (\n'
            '  "%PY%" -m pip install --no-cache-dir -r requirements.txt || goto E_PIP\n'
            ')\n'
        )
    parts.append(SETUP_TRIM_QT)
    if embedded_llm:
        parts.append('"%PY%" -c "import app.asr as a,app.vad as v,app.local_llm as l;a.ensure_sensevoice_model();v.AdaptiveVADSegmenter();l.ensure_llama_server()" || goto E_MODEL\n')
    else:
        parts.append('"%PY%" -c "import app.asr as a,app.vad as v;a.ensure_sensevoice_model();v.AdaptiveVADSegmenter()" || goto E_MODEL\n')
    parts.append(SETUP_TAIL)
    return "".join(parts)


def _clean_config_json(**overrides) -> str:
    cfg = AppConfig()
    for k, v in overrides.items():
        setattr(cfg, k, v)
    cfg.cloud_api_key = ""
    return json.dumps(dataclasses.asdict(cfg), ensure_ascii=False, indent=2) + "\n"


def _add_common(zf: zipfile.ZipFile, root_name: str) -> None:
    for rel in COMMON_FILES:
        p = BASE_DIR / rel
        if p.is_file():
            zf.write(p, f"{root_name}/{rel}")
    for p in sorted((BASE_DIR / "app").glob("*.py")):
        zf.write(p, f"{root_name}/app/{p.name}")
    for p in sorted((BASE_DIR / "app" / "icons").glob("*.svg")):
        zf.write(p, f"{root_name}/app/icons/{p.name}")


def _add_vtuber_patch(zf: zipfile.ZipFile, prefix: str = "") -> int:
    patch_dir = PATCHES_DIR / "vtuber_jp"
    count = 0
    if not patch_dir.is_dir():
        return 0
    for f in sorted(patch_dir.iterdir()):
        if f.is_file() and f.name in ("vtuber_tw_lora.gguf", "patch.json"):
            arc = f"{prefix}patches/vtuber_jp/{f.name}" if prefix else f"patches/vtuber_jp/{f.name}"
            zf.write(f, arc)
            count += 1
    return count


def build_update_only_zip(dist_dir: Path = DIST_DIR) -> Path:
    """產出超輕量程式碼更新包 Stream_Caption-{VERSION}-UpdateOnly.zip（不含 config.json / glossary / bin / models）。"""
    dist_dir.mkdir(parents=True, exist_ok=True)
    out_zip = dist_dir / f"Stream_Caption-{VERSION}-UpdateOnly.zip"
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel in ("main.py", "README.md", "操作手冊.md", "requirements.txt"):
            p = BASE_DIR / rel
            if p.is_file():
                zf.write(p, rel)
        for p in sorted((BASE_DIR / "app").glob("*.py")):
            zf.write(p, f"app/{p.name}")
        for p in sorted((BASE_DIR / "app" / "icons").glob("*.svg")):
            zf.write(p, f"app/icons/{p.name}")
        ext_dir = BASE_DIR / "extension"
        if ext_dir.is_dir():
            for p in sorted(ext_dir.rglob("*")):
                if p.is_file() and not any(part.startswith(".") for part in p.relative_to(ext_dir).parts):
                    zf.write(p, p.relative_to(BASE_DIR).as_posix())
        for ext in ("*.py", "*.cs"):
            for p in sorted((BASE_DIR / "scripts").glob(ext)):
                zf.write(p, f"scripts/{p.name}")
    return out_zip


def build_patch_zip() -> Path | None:
    """產出獨立外掛包 Stream_Caption-VTuber-Patch-v{patch_ver}.zip（與主程式版本解耦，解壓至主程式目錄即啟用）。"""
    patch_dir = PATCHES_DIR / "vtuber_jp"
    if not (patch_dir / "vtuber_tw_lora.gguf").is_file():
        return None
    patch_ver = "1.0.0"
    meta_file = patch_dir / "patch.json"
    if meta_file.is_file():
        try:
            patch_ver = str(json.loads(meta_file.read_text("utf-8")).get("version") or patch_ver).lstrip("vV")
        except Exception:
            pass
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    out_zip = DIST_DIR / f"Stream_Caption-VTuber-Patch-v{patch_ver}.zip"
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        _add_vtuber_patch(zf, prefix="")
    return out_zip


def build_all(include_patch_in_embedded: bool = False, include_standalone_patch: bool = False) -> list[Path]:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    specs = [
        (
            f"Stream_Caption-{VERSION}-Embedded-GPU",
            dict(
                include_llama=True,
                include_patch=include_patch_in_embedded,
                req_text=(BASE_DIR / "requirements.txt").read_text("utf-8"),
                setup_text=_make_setup_bat(cuda=True, embedded_llm=True),
                cfg_text=_clean_config_json(
                    translator_backend="embedded",
                    whisper_model="auto",
                    vtuber_lora_enabled=True,
                ),
            ),
        ),
        (
            f"Stream_Caption-{VERSION}-Ollama-Cloud",
            dict(
                include_llama=False,
                include_patch=False,
                req_text=(BASE_DIR / "requirements.txt").read_text("utf-8"),
                setup_text=_make_setup_bat(cuda=True, embedded_llm=False),
                cfg_text=_clean_config_json(translator_backend="ollama", whisper_model="auto"),
            ),
        ),
        (
            f"Stream_Caption-{VERSION}-CPU-Laptop",
            dict(
                include_llama=False,
                include_patch=False,
                req_text=CPU_REQUIREMENTS,
                setup_text=_make_setup_bat(cuda=False, embedded_llm=False),
                cfg_text=_clean_config_json(
                    translator_backend="cloud_api",
                    whisper_model="sensevoice-small",
                    whisper_device="cpu",
                    whisper_compute_type="int8",
                ),
            ),
        ),
    ]

    outputs: list[Path] = []
    for name, opt in specs:
        out_zip = DIST_DIR / f"{name}.zip"
        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            _add_common(zf, name)
            zf.writestr(f"{name}/requirements.txt", opt["req_text"])
            zf.writestr(f"{name}/setup.bat", opt["setup_text"].replace("\n", "\r\n"))
            zf.writestr(f"{name}/config.json", opt["cfg_text"])
            if opt["include_llama"]:
                llama_dir = BASE_DIR / "bin" / "llama"
                if not (llama_dir / "llama-server.exe").is_file():
                    raise FileNotFoundError("找不到 bin/llama/llama-server.exe")
                for f in sorted(llama_dir.iterdir()):
                    low = f.name.lower()
                    if f.is_file() and (f.name == "llama-server.exe" or (low.endswith(".dll") and low not in _UNUSED_LLAMA_DLLS)):
                        zf.write(f, f"{name}/bin/llama/{f.name}")
            if opt["include_patch"]:
                _add_vtuber_patch(zf, prefix=f"{name}/")
        outputs.append(out_zip)
    outputs.append(build_update_only_zip(DIST_DIR))
    if include_standalone_patch:
        pz = build_patch_zip()
        if pz is not None:
            outputs.append(pz)
    return outputs


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-patch-in-embedded", action="store_true", help="將 patches/vtuber_jp/ 一併打包進 Embedded-GPU.zip")
    ap.add_argument("--with-patch-zip", action="store_true", help="額外產出獨立 VTuber-Patch.zip")
    ap.add_argument("--update-only", action="store_true", help="僅產出 UpdateOnly.zip 輕量更新包")
    args = ap.parse_args()
    if args.update_only:
        zips = [build_update_only_zip(DIST_DIR)]
    else:
        zips = build_all(
            include_patch_in_embedded=args.with_patch_in_embedded,
            include_standalone_patch=args.with_patch_zip,
        )
    for z in zips:
        size_bytes = z.stat().st_size
        mb = size_bytes / (1024 * 1024)
        with zipfile.ZipFile(z) as zf:
            names = zf.namelist()
            bad = [n for n in names if any(b in n for b in ("PROGRESS.md", "tasks/", "研發歷程", ".venv/", "models/", "training_cache/"))]
            assert not bad, f"Leaked private files in {z.name}: {bad}"
            cfg_name = f"{z.stem}/config.json"
            if "UpdateOnly" in z.name:
                forbidden = [n for n in names if n == "config.json" or n.startswith(("glossary/", "bin/", "patches/", "models/", ".venv/"))]
                assert not forbidden, f"Forbidden files in {z.name}: {forbidden}"
                extra = f", update-only ({size_bytes / 1024:.1f} KB)"
            elif cfg_name in names:
                cfg = json.loads(zf.read(cfg_name).decode("utf-8"))
                assert cfg.get("cloud_api_key", "") == "", f"Non-empty API key in {z.name}!"
                extra = f", backend={cfg['translator_backend']}, asr={cfg['whisper_model']}, lora={cfg.get('vtuber_lora_enabled')}"
            else:
                extra = ", standalone patch"
        print(f"BUILT: {z.name} ({mb:.2f} MB, {len(names)} files{extra})")
