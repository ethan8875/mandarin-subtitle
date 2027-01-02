@echo off
cd /d "%~dp0"
set "P="
for %%v in (3.11 3.12) do if not defined P py -%%v --version >nul 2>nul && set "P=py -%%v"
if not defined P where python >nul 2>nul && set "P=python"
if not defined P goto E
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (%P% -m venv .venv || goto E)
set PI="%PY%" -m pip install --no-cache-dir
%PI% -r requirements.txt || goto E
%PI% --no-deps nvidia-cublas-cu12
"%PY%" -c "import shutil as S,pathlib as P;d=P.Path('.venv/Lib/site-packages/PySide6');m='Core Gui Widgets Svg SvgWidgets'.split();k={*'__init__.py _config.py _git_pyside_version.py py.typed pyside6.abi3.dll support plugins'.split(),*(f'Qt{x}.pyd'for x in m),*(f'Qt6{x}.dll'for x in m)};[S.rmtree(x,1)if x.is_dir()else x.unlink(1)for x in d.iterdir()if x.name not in k and x.name.lower()[:5]not in{'msvcp','vcrun','concr','d3dco'}];[S.rmtree(x,1)for x in(d/'plugins').iterdir()if x.name not in'platforms styles imageformats iconengines'.split()]"
"%PY%" -c "import app.asr as a,app.vad as v,app.local_llm as l;a.ensure_sensevoice_model();v.AdaptiveVADSegmenter();l.ensure_llama_server()" || goto E
if not exist glossary\vtuber_glossary.xlsx "%PY%" scripts\build_glossary.py
set "C=C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if exist "%C%" (
  if not exist bin mkdir bin
  if not exist bin\chrome_audio.exe "%C%" /nologo /t:exe /out:bin\chrome_audio.exe scripts\chrome_audio.cs
  if not exist Stream_Caption.exe "%C%" /nologo /t:winexe /r:System.Windows.Forms.dll /win32icon:scripts\app_icon.ico /out:Stream_Caption.exe scripts\launcher.cs
)
echo Setup Complete! Run Stream_Caption.exe
pause & exit /b 0
:E
echo [ERR] Setup failed. & pause & exit /b 1
