@echo off
setlocal
powershell -ExecutionPolicy Bypass -NoProfile -File "%~dp0package-desktop.ps1" %*
