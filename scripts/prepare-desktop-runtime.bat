@echo off
setlocal
powershell -ExecutionPolicy Bypass -NoProfile -File "%~dp0prepare-desktop-runtime.ps1" %*
