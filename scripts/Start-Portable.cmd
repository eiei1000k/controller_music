@echo off
setlocal
pushd "%~dp0"
if errorlevel 1 exit /b 1
"%~dp0controller-music.exe" studio --open %*
set "studio_exit=%errorlevel%"
popd
if not "%studio_exit%"=="0" pause
exit /b %studio_exit%
