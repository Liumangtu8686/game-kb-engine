@echo off
chcp 65001 >nul
setlocal
powershell -NoProfile -File "%~dp0start_all.ps1"
exit /b %ERRORLEVEL%
