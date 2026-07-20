param(
    [string]$PythonRoot = "",
    [string]$OllamaExe = "",
    [switch]$IncludeModels,
    [string]$OllamaModels = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not $PythonRoot) {
    $codexPython = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python"
    if (Test-Path (Join-Path $codexPython "python.exe")) {
        $PythonRoot = $codexPython
    }
}

if (-not $PythonRoot -or -not (Test-Path (Join-Path $PythonRoot "python.exe"))) {
    throw "Python root not found. Pass -PythonRoot pointing to a folder that contains python.exe."
}

$runtimePython = Join-Path $root "runtime\python"
if (Test-Path $runtimePython) {
    Remove-Item -LiteralPath $runtimePython -Recurse -Force
}
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $runtimePython) | Out-Null
Copy-Item -LiteralPath $PythonRoot -Destination $runtimePython -Recurse -Force

if (-not $OllamaExe) {
    $ollamaCommand = Get-Command ollama -ErrorAction SilentlyContinue
    if ($ollamaCommand) {
        $OllamaExe = $ollamaCommand.Source
    }
}

if ($OllamaExe) {
    $ollamaDir = Join-Path $root "vendor\ollama"
    New-Item -ItemType Directory -Force -Path $ollamaDir | Out-Null
    $destinationOllama = Join-Path $ollamaDir "ollama.exe"
    $sourceOllama = (Resolve-Path $OllamaExe).Path
    $resolvedDestination = if (Test-Path $destinationOllama) { (Resolve-Path $destinationOllama).Path } else { $destinationOllama }
    if ($sourceOllama -ne $resolvedDestination) {
        Copy-Item -LiteralPath $sourceOllama -Destination $destinationOllama -Force
    }
}

if ($IncludeModels) {
    & (Join-Path $PSScriptRoot "import-ollama-models.ps1") -Source $OllamaModels -Force
}

& (Join-Path $PSScriptRoot "desktop-preflight.ps1") -RequireBundledRuntime
