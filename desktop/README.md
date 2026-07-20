# Desktop Shell

This folder contains the Electron host for Wacko Inc OS.

The desktop shell supervises the whole local app:

- starts Ollama when it is not already running
- checks whether the configured local models are installed
- starts the FastAPI backend on the selected port
- opens the UI in an Electron window
- stops the services it started when the app closes, unless background mode is enabled

If Python, Ollama, or the API fails, startup stops and an alert shows the failing service and recent logs. If models are missing, the app still opens and agent workflows stay blocked until models are installed.

## First run

```powershell
npm install
.\scripts\start-desktop.ps1 -Port 8199
```

From Git Bash:

```bash
./scripts/start-desktop.sh -Port 8199
```

## Background services

Leave API/Ollama running after the desktop window closes:

```powershell
.\scripts\start-desktop.ps1 -Port 8199 -KeepServicesRunning
```

Skip Ollama startup only for dashboard-only work:

```powershell
.\scripts\start-desktop.ps1 -Port 8199 -NoOllama
```

## Bundled runtime layout

The desktop launcher looks for bundled runtime files here before falling back to installed system commands:

```text
runtime/python/python.exe
vendor/ollama/ollama.exe
```

Models are not bundled in the normal v1 package. The desktop app uses `%APPDATA%\wacko-inc-os\ollama-models` by default.

The SQLite database defaults to the Electron user-data folder so normal installs can write to it. Override with:

```powershell
.\scripts\start-desktop.ps1 -DataDir "C:\Project\WackoData"
```

Use an existing Ollama model store:

```powershell
.\scripts\start-desktop.ps1 -OllamaModels "C:\Users\YOU\.ollama\models"
```

Install the recommended small models into the app model store:

```powershell
.\scripts\install-ollama-models.ps1 -Fast
```

## Packaging flow

Install JavaScript packaging dependencies once:

```powershell
.\scripts\prepare-node-tool.ps1
npm install
```

Prepare a bundled runtime:

```powershell
.\scripts\prepare-desktop-runtime.ps1
```

If Ollama is not on your PATH, pass the executable explicitly:

```powershell
.\scripts\prepare-desktop-runtime.ps1 -OllamaExe "C:\Path\To\ollama.exe"
```

Check packaging readiness:

```powershell
.\scripts\desktop-preflight.ps1 -RequireBundledRuntime -AllowMissingModels
```

Create an unpacked desktop build for testing:

```powershell
.\scripts\package-desktop.ps1 -DirOnly -RequireBundledRuntime -ThinInstaller
```

Create the Windows portable ZIP:

```powershell
.\scripts\package-desktop.ps1 -PortableZip -RequireBundledRuntime -ThinInstaller
```

Create a Windows installer only for small/external-model builds:

```powershell
.\scripts\package-desktop.ps1 -Installer -RequireBundledRuntime
```

From Git Bash, use the matching `.sh` wrappers, for example:

```bash
./scripts/package-desktop.sh -DirOnly -RequireBundledRuntime -ThinInstaller
```
