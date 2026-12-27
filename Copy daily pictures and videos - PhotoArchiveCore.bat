@echo off
setlocal
REM Complete replacement candidate. Not installed or scheduled.
REM /pilot runs only a marked disposable configuration. /production is fail-closed.
if /i "%~1"=="/production" goto :production
if /i "%~1"=="/unattended" goto :unattended
if /i not "%~1"=="/pilot" goto :usage
if "%~2"=="" goto :usage
py -3 "%~dp0PhotoRename.py" --run-daily-transfer-config "%~2"
exit /b %ERRORLEVEL%
:production
if "%~2"=="" goto :usage
py -3 "%~dp0PhotoRename.py" --run-daily-transfer-config "%~2"
exit /b %ERRORLEVEL%
:unattended
if "%~2"=="" goto :usage
py -3 "%~dp0PhotoRename.py" --run-daily-transfer-config "%~2"
exit /b %ERRORLEVEL%
:usage
echo Usage: "%~nx0" /pilot "C:\path\to\pilot-config.json"
echo Pilot configuration may simulate verified deletion only inside a marked disposable root.
echo Unattended mode requires an explicit unattended_production configuration.
exit /b 2
