param(
    [int]$Port = 8199,
    [string]$HostName = "127.0.0.1",
    [switch]$NoOllama,
    [switch]$KeepServicesRunning,
    [string]$PythonPath = "",
    [string]$OllamaExe = "",
    [string]$DataDir = "",
    [string]$OllamaModels = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$localNpm = Join-Path $root "tools\node\npm.cmd"
$npm = if (Test-Path $localNpm) { [pscustomobject]@{ Source = $localNpm } } else { Get-Command npm -ErrorAction SilentlyContinue }
if (-not $npm) {
    throw "npm was not found. Install Node.js or run scripts\prepare-node-tool.ps1."
}
if (Test-Path $localNpm) {
    $env:PATH = "$(Split-Path -Parent $localNpm);$env:PATH"
}

if (-not (Test-Path "node_modules\electron")) {
    throw "Electron is not installed. Run npm install once, then start the desktop app again."
}

$env:WACKO_PORT = "$Port"
$env:WACKO_HOST = $HostName
if ($NoOllama) {
    $env:WACKO_START_OLLAMA = "false"
} else {
    $env:WACKO_START_OLLAMA = "true"
}
if ($KeepServicesRunning) {
    $env:WACKO_KEEP_SERVICES_RUNNING = "true"
} else {
    $env:WACKO_KEEP_SERVICES_RUNNING = "false"
}
if ($PythonPath) {
    $env:WACKO_PYTHON_PATH = $PythonPath
}
if ($OllamaExe) {
    $env:OLLAMA_EXE = $OllamaExe
}
if ($DataDir) {
    $env:WACKO_DATA_DIR = $DataDir
}
if ($OllamaModels) {
    $env:OLLAMA_MODELS = $OllamaModels
}
& $npm.Source run desktop
