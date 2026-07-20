@echo off
setlocal
powershell -ExecutionPolicy Bypass -NoProfile -File "%~dp0import-ollama-models.ps1" %*
