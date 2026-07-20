@echo off
setlocal
powershell -ExecutionPolicy Bypass -NoProfile -File "%~dp0desktop-preflight.ps1" %*
