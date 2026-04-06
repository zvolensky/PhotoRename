@echo off
REM --------------------------------------------------------------------------
REM run_photorename.bat
REM
REM Description:
REM   Small helper batch file to run the PhotoRename.py script in this folder.
REM   It prefers a local virtual environment (".venv") if one exists in the
REM   repository, and falls back to the system Python launcher or a global
REM   interpreter if necessary.
REM
REM Behavior:
REM   - Looks for a Python executable in the following order:
REM       1) %SCRIPT_DIR%\.venv\Scripts\python.exe (local venv)
REM       2) py -3 (Python launcher, if installed)
REM       3) python (first python on PATH)
REM       4) C:\Python313\python.exe (hard-coded fallback)
REM
REM   - Any command-line arguments provided to this .bat are forwarded to the
REM     Python script. If no argument is given, the GUI folder picker in
REM     PhotoRename.py will be used (interactive mode).
REM
REM   - When run from the GUI by double-clicking (i.e., no args), the .bat will
REM     pause at the end of execution so the console does not close immediately
REM     and you can review output or error messages.
REM
REM Usage examples:
REM   - Double-click the .bat to run interactively (pick a folder via dialog)
REM   - run_photorename.bat "C:\Path\To\Folder"   (non-interactive; passes folder)
REM   - run_photorename.bat "C:\Path\To\Folder" --dry-run  (if the Python script supports it)
REM
REM Notes:
REM   - If you schedule this .bat in Task Scheduler, pass the folder argument
REM     and it will not pause (the pause happens only when no args are supplied).
REM   - You can inspect the echoed 'Using Python' line to confirm which
REM     interpreter will run the script.
REM --------------------------------------------------------------------------
REM run_photorename.bat - Run PhotoRename.py with optional folder argument
setlocal
set "SCRIPT_DIR=%~dp0"
set "SCRIPT_PATH=%SCRIPT_DIR%PhotoRename.py"

REM Prefer local virtualenv Python if available (.venv\Scripts\python.exe), otherwise py, otherwise python, otherwise the fallback path.
if exist "%SCRIPT_DIR%\.venv\Scripts\python.exe" (
    set "PY=%SCRIPT_DIR%\.venv\Scripts\python.exe"
) else (
    where py.exe >nul 2>&1
    if %ERRORLEVEL%==0 (
        set "PY=py -3"
    ) else (
        where python.exe >nul 2>&1
        if %ERRORLEVEL%==0 (
            set "PY=python"
        ) else (
            set "PY=C:\Python313\python.exe"
        )
    )
)

REM Pass any args provided to the script (folder path/flags). If no args were provided, keep the folder prompt behavior.
set "ARGS=%*"

echo Using Python: %PY%
echo Launching: "%PY%" "%SCRIPT_PATH%" %ARGS%

REM When no args are provided (likely launched via double-click), add the --console flag
REM so the Python module will wait for a keypress before it exits and the window remains visible.
if "%ARGS%"=="" (
    set "ARGS=--console"
)

"%PY%" "%SCRIPT_PATH%" %ARGS%

endlocal
exit /b %ERRORLEVEL%