@echo off
setlocal
cd /d "%~dp0"
if defined PYTHON_EXE (
    set "APRPY=%PYTHON_EXE%"
    goto verify
)
set "APRPY=%~dp0.venv\Scripts\python.exe"
if not exist "%APRPY%" (
    py -3 -m venv .venv
    if errorlevel 1 exit /b 1
)
"%APRPY%" -m pip install -r requirements.txt pytest pyinstaller
if errorlevel 1 exit /b 1
:verify
set "QT_QPA_PLATFORM=offscreen"
"%APRPY%" -X utf8 -m pytest -q
if errorlevel 1 exit /b 1
"%APRPY%" -m PyInstaller --noconfirm --distpath release AprXPS.spec
if errorlevel 1 exit /b 1
for %%F in (README.md LICENSE THIRD_PARTY_NOTICE.md) do (
    copy /Y "%%F" "release\AprXPS\%%F" >nul
    if errorlevel 1 exit /b 1
)
echo Portable folder ready: release\AprXPS
