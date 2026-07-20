@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-ollama-models.ps1" %*
exit /b %ERRORLEVEL%
