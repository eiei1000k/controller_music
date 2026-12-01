@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Install-HidApi.ps1" %*
set "setup_exit=%errorlevel%"
pause
exit /b %setup_exit%
