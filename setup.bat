@echo off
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
    if not exist "%TEMP%\stream_caption_uv\uv.exe" (
      mkdir "%TEMP%\stream_caption_uv" 2>nul
      curl.exe -fsSL -o "%TEMP%\stream_caption_uv\uv.zip" "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" || goto E_UV
      tar -xf "%TEMP%\stream_caption_uv\uv.zip" -C "%TEMP%\stream_caption_uv" || goto E_UV
      del /q "%TEMP%\stream_caption_uv\uv.zip" 2>nul
    )
    set UV_CMD="%TEMP%\stream_caption_uv\uv.exe"
  )
  set "USE_UV=1"
)

echo [2/5] Preparing virtual environment ^(.venv^)...
set "PY=.venv\Scripts\python.exe"
if exist ".venv" if not exist "%PY%" rmdir /s /q ".venv"
if not exist "%PY%" (
  if defined USE_UV (
    %UV_CMD% venv .venv --python 3.11 --managed-python --seed || goto E_VENV
  ) else (
    %P% -m venv .venv || goto E_VENV
  )
)

echo [3/5] Installing required packages...
if defined USE_UV (
  %UV_CMD% pip install --python "%PY%" --no-cache -r requirements.txt || goto E_PIP
  %UV_CMD% pip install --python "%PY%" --no-cache --no-deps nvidia-cublas-cu12
) else (
  "%PY%" -m pip install --no-cache-dir -r requirements.txt || goto E_PIP
  "%PY%" -m pip install --no-cache-dir --no-deps nvidia-cublas-cu12
)

echo [4/5] Trimming Qt and preparing base speech models...
"%PY%" -c "import shutil as S,pathlib as P;d=P.Path('.venv/Lib/site-packages/PySide6');m='Core Gui Widgets Svg SvgWidgets'.split();k={*'__init__.py _config.py _git_pyside_version.py py.typed pyside6.abi3.dll support plugins'.split(),*(f'Qt{x}.pyd'for x in m),*(f'Qt6{x}.dll'for x in m)};[S.rmtree(x,1)if x.is_dir()else x.unlink(1)for x in d.iterdir()if x.name not in k and x.name.lower()[:5]not in{'msvcp','vcrun','concr','d3dco'}];[S.rmtree(x,1)for x in(d/'plugins').iterdir()if x.name not in'platforms styles imageformats iconengines'.split()]"
"%PY%" -c "import app.asr as a,app.vad as v,app.local_llm as l;a.ensure_sensevoice_model();v.AdaptiveVADSegmenter();l.ensure_llama_server()" || goto E_MODEL

echo [5/5] Checking glossary and launcher...
if not exist glossary\vtuber_glossary.xlsx "%PY%" scripts\build_glossary.py
set "C=C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if exist "%C%" (
  if not exist bin mkdir bin
  if not exist bin\chrome_audio.exe "%C%" /nologo /t:exe /out:bin\chrome_audio.exe scripts\chrome_audio.cs
  if not exist Stream_Caption.exe "%C%" /nologo /t:winexe /r:System.Windows.Forms.dll /win32icon:scripts\app_icon.ico /out:Stream_Caption.exe scripts\launcher.cs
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
