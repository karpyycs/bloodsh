@echo off
rem Double-click to add bloodsh to Antigravity.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -App antigravity %*
pause
