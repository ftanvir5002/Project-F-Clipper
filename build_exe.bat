@echo off
setlocal EnableExtensions EnableDelayedExpansion
title Build F-Clipper
cd /d "%~dp0"

echo ==================================================
echo   F-Clipper - building the program (.exe)
echo ==================================================
echo.

if not exist "video_editor.py" (
    echo video_editor.py was not found next to this file.
    echo Put build_exe.bat and video_editor.py in the same folder and try again.
    goto fail_quiet
)
if not exist "assets\f_clipper_logo.png" (
    echo The F-Clipper logo was not found in the assets folder.
    echo Keep the assets folder next to build_exe.bat and try again.
    goto fail_quiet
)

rem ---- 1. find Python: the "py" launcher first, then "python"
set "PY="
py -3 --version >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
    python --version >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY goto no_python

%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 goto old_python

echo Using Python:
%PY% --version
echo.

rem ---- 2. install the build tools
echo Installing build tools (the first time takes a few minutes)...
%PY% -m pip install --upgrade pip
%PY% -m pip install PySide6 "pyinstaller>=6.9" imageio-ffmpeg numpy
if errorlevel 1 goto fail

rem ---- 3. build the exe straight into this folder (temporary files go to the Windows temp folder)
echo.
echo Building the exe (this also takes a few minutes)...
set "WORK=%TEMP%\fclipper_build"
set "NATIVE_ARGS="
where cargo >nul 2>nul
if errorlevel 1 goto python_only_build

echo Rust was found. Building the optional Rust extension...
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
set "VSROOT="
if exist "%VSWHERE%" for /f "usebackq tokens=*" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%i"
if defined VSROOT if exist "%VSROOT%\Common7\Tools\VsDevCmd.bat" call "%VSROOT%\Common7\Tools\VsDevCmd.bat" -arch=amd64 -host_arch=amd64
call :configure_windows_sdk
%PY% -m pip install "maturin>=1.9.4,<2.0"
if errorlevel 1 goto rust_optional_failed
if not exist "%WORK%\wheels" mkdir "%WORK%\wheels"
%PY% -m maturin build --release --manifest-path "%~dp0rust\Cargo.toml" --out "%WORK%\wheels"
if errorlevel 1 goto rust_optional_failed
if not exist "%WORK%\native_site" mkdir "%WORK%\native_site"
%PY% -m pip install --target "%WORK%\native_site" --upgrade --no-index --find-links "%WORK%\wheels" fclipper-engine
if errorlevel 1 goto rust_optional_failed
if not exist "%WORK%\native_site\fclipper_engine\_native.pyd" goto rust_optional_failed
set "PYTHONPATH=%WORK%\native_site;%PYTHONPATH%"
set NATIVE_ARGS=--hidden-import fclipper_engine._native --add-binary "%WORK%\native_site\fclipper_engine\_native.pyd;fclipper_engine"
goto run_pyinstaller

:rust_optional_failed
echo The optional Rust extension could not be built. Continuing with Python fallback.
set "NATIVE_ARGS="
goto run_pyinstaller

:python_only_build
echo Rust was not found. Building with the Python fallback.

:run_pyinstaller
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name F-Clipper --icon "%~dp0assets\f_clipper.ico" --add-data "%~dp0assets;assets" --distpath "%~dp0." --workpath "%WORK%" --specpath "%WORK%" --collect-all imageio_ffmpeg %NATIVE_ARGS% "%~dp0video_editor.py"
if errorlevel 1 goto fail

rem ---- 4. tidy up: temporary files and the old dist / build folders of earlier versions
rmdir /s /q "%WORK%" >nul 2>nul
if exist "%~dp0dist" rmdir /s /q "%~dp0dist" >nul 2>nul
if exist "%~dp0build" rmdir /s /q "%~dp0build" >nul 2>nul
if exist "%~dp0F-Clipper.spec" del /q "%~dp0F-Clipper.spec" >nul 2>nul

if not exist "%~dp0F-Clipper.exe" goto fail

echo.
echo ==================================================
echo   DONE!  Your program is right here, in this folder:
echo      F-Clipper.exe
echo   Your projects are saved in the "Saved Projects"
echo   folder next to it.
echo ==================================================
pause
exit /b 0

:no_python
echo Python is not installed on this computer.
echo (Windows only has its Microsoft Store shortcut for "python", which does not work.)
echo.
where winget >nul 2>nul
if errorlevel 1 goto manual_python
echo I can install Python 3.12 for you now. It is free and from the official source.
choice /c YN /m "Install Python now"
if errorlevel 2 goto manual_python
winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
if errorlevel 1 goto manual_python
echo.
echo Python was installed.
echo Please CLOSE this window and double-click build_exe.bat again.
pause
exit /b 0

:old_python
echo Your Python is older than 3.10, which F-Clipper needs.
echo.
goto manual_python

:manual_python
echo Please install Python by hand:
echo   1. A web page will open. Download "Python 3.12" (Windows installer, 64-bit).
echo   2. Run it and TICK the box "Add python.exe to PATH" on the first screen.
echo   3. Close this window and double-click build_exe.bat again.
start "" https://www.python.org/downloads/windows/
pause
exit /b 1

:fail
echo.
echo Build failed - read the messages above.
echo   - If F-Clipper is open, close it and try again (Windows cannot replace a running program).
echo   - "No matching distribution found for PySide6": your Python version is too new or too old.
echo     Install Python 3.12 and run this file again.
echo   - "Access is denied" or a file in use: close other programs, pause your antivirus, try again.
:fail_quiet
pause
exit /b 1

:configure_windows_sdk
if defined WindowsSDKVersion if exist "%ProgramFiles(x86)%\Windows Kits\10\Lib\%WindowsSDKVersion%um\x64\kernel32.lib" exit /b 0
set "SDKVER="
for /f "delims=" %%V in ('dir /b /ad "%ProgramFiles(x86)%\Windows Kits\10\Lib\10.*" 2^>nul ^| sort') do set "SDKVER=%%V"
if not defined SDKVER exit /b 0
set "SDKROOT=%ProgramFiles(x86)%\Windows Kits\10"
set "WindowsSDKDir=!SDKROOT!\"
set "WindowsSDKVersion=!SDKVER!\"
set "WindowsSDKLibVersion=!SDKVER!\"
set "LIB=!LIB!;!SDKROOT!\Lib\!SDKVER!\um\x64;!SDKROOT!\Lib\!SDKVER!\ucrt\x64"
set "INCLUDE=!INCLUDE!;!SDKROOT!\Include\!SDKVER!\um;!SDKROOT!\Include\!SDKVER!\shared;!SDKROOT!\Include\!SDKVER!\ucrt;!SDKROOT!\Include\!SDKVER!\winrt;!SDKROOT!\Include\!SDKVER!\cppwinrt"
exit /b 0
