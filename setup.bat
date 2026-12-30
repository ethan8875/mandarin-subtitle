@echo off
cd /d "%~dp0"
echo ============================================
echo   LiveJP Caption - One-Click Setup
echo ============================================
echo.

set "PY_CMD="
where py >nul 2>nul
if %errorlevel%==0 (
    py -3.11 --version >nul 2>nul && set "PY_CMD=py -3.11"
    if not defined PY_CMD (
        py -3.12 --version >nul 2>nul && set "PY_CMD=py -3.12"
    )
)
if not defined PY_CMD (
    where python >nul 2>nul && set "PY_CMD=python"
)
if not defined PY_CMD (
    echo [ERROR] Python 3.11 or 3.12 not found.
    echo Please install Python 3.11 from https://www.python.org/downloads/
    pause
    exit /b 1
)

echo [1/5] Creating virtual environment (.venv)...
if not exist ".venv\Scripts\python.exe" (
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create .venv.
        pause
        exit /b 1
    )
)

echo [2/5] Installing Python dependencies (lightweight ONNX stack)...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install dependencies.
    pause
    exit /b 1
)

echo [3/5] Pre-downloading SenseVoice-Small (multi-language) and Silero VAD models...
".venv\Scripts\python.exe" -c "from app.asr import ensure_sensevoice_model; from app.vad import AdaptiveVADSegmenter; ensure_sensevoice_model(); AdaptiveVADSegmenter(); print('Models ready!')"
if errorlevel 1 (
    echo [ERROR] Failed to download ASR/VAD models.
    pause
    exit /b 1
)

echo [4/5] Generating default Excel glossary...
if not exist "glossary\vtuber_glossary.xlsx" (
    ".venv\Scripts\python.exe" scripts\build_glossary.py
)

echo [5/5] Checking Windows native helpers...
set "CSC=C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if exist "%CSC%" (
    if not exist "bin" mkdir bin
    if not exist "bin\chrome_audio.exe" (
        "%CSC%" /nologo /target:exe /out:bin\chrome_audio.exe scripts\chrome_audio.cs
    )
    if not exist "LiveJP_Caption.exe" (
        "%CSC%" /nologo /target:winexe /r:System.Windows.Forms.dll /win32icon:scripts\app_icon.ico /out:LiveJP_Caption.exe scripts\launcher.cs
    )
)

echo.
echo ============================================
echo   Setup Complete! Double-click LiveJP_Caption.exe to run.
echo ============================================
pause