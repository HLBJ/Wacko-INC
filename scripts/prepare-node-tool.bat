@echo off
setlocal
powershell -ExecutionPolicy Bypass -NoProfile -File "%~dp0prepare-node-tool.ps1" %*
