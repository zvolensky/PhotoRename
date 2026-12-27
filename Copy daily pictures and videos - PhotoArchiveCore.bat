@echo off
setlocal
REM Proposed replacement. Not installed or scheduled by Phase 4.4D.
REM Requires an explicitly supplied pilot-only JSON config and retains all sources.
if /i not "%~1"=="/pilot" goto :usage
if "%~2"=="" goto :usage
py -3 "%~dp0PhotoRename.py" --run-transfer-config "%~2"
exit /b %ERRORLEVEL%
:usage
echo Usage: "%~nx0" /pilot "C:\path\to\pilot-config.json"
echo This command is pilot-only and retains source files.
exit /b 2
