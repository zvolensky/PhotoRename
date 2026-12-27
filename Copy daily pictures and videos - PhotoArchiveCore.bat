@echo off
setlocal
REM PhotoArchiveCore replacement launcher. The original batch is never modified.
set "PHOTOARCHIVE_PYTHON=C:\Python314\python.exe"
set "PHOTOARCHIVE_APP_ROOT=C:\Users\Thomas Zvolensky\Documents\Python Scripts\PhotoRename"
if not exist "%PHOTOARCHIVE_PYTHON%" goto :missing_python
if not exist "%PHOTOARCHIVE_APP_ROOT%\PhotoRename.py" goto :missing_app
REM /pilot runs only a marked disposable configuration. /production is fail-closed.
if /i "%~1"=="/production" goto :production
if /i "%~1"=="/unattended" goto :unattended
if /i not "%~1"=="/pilot" goto :usage
if "%~2"=="" goto :usage
"%PHOTOARCHIVE_PYTHON%" "%PHOTOARCHIVE_APP_ROOT%\PhotoRename.py" --run-daily-transfer-config "%~2"
exit /b %ERRORLEVEL%
:production
if "%~2"=="" goto :usage
"%PHOTOARCHIVE_PYTHON%" "%PHOTOARCHIVE_APP_ROOT%\PhotoRename.py" --run-daily-transfer-config "%~2"
exit /b %ERRORLEVEL%
:unattended
if "%~2"=="" goto :usage
"%PHOTOARCHIVE_PYTHON%" "%PHOTOARCHIVE_APP_ROOT%\PhotoRename.py" --run-daily-transfer-config "%~2"
exit /b %ERRORLEVEL%
:usage
echo Usage: "%~nx0" /pilot "C:\path\to\pilot-config.json"
echo Pilot configuration may simulate verified deletion only inside a marked disposable root.
echo Unattended mode requires an explicit unattended_production configuration.
exit /b 2
:missing_python
echo Required PhotoArchiveCore Python interpreter was not found.
exit /b 3
:missing_app
echo Required PhotoRename application file was not found.
exit /b 3
