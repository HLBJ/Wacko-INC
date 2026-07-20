param(
    [string]$PythonPath = "",
    [string]$OllamaExe = "",
    [string]$OllamaModels = "",
    [switch]$RequireBundledRuntime,
    [switch]$RequireBundledModels,
    [switch]$AllowMissingModels
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Resolve-ExistingPath {
    param([string[]]$Candidates)
    foreach ($candidate in $Candidates) {
        if ($candidate -and (Test-Path $candidate)) {
            return (Resolve-Path $candidate).Path
        }
    }
    return ""
}

function Get-DirectorySize {
    param([string]$Path)
    if (-not (Test-Path $Path)) {
        return 0
    }
    return (Get-ChildItem -LiteralPath $Path -Recurse -File -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum
}

$bundledPython = Join-Path $root "runtime\python\python.exe"
$codexPython = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
$resolvedPython = Resolve-ExistingPath @($PythonPath, $bundledPython, $codexPython, ($pythonCommand.Source))
$localNpm = Join-Path $root "tools\node\npm.cmd"
$npmCommand = if (Test-Path $localNpm) { [pscustomobject]@{ Source = $localNpm } } else { Get-Command npm -ErrorAction SilentlyContinue }

$bundledOllama = Join-Path $root "vendor\ollama\ollama.exe"
$ollamaCommand = Get-Command ollama -ErrorAction SilentlyContinue
$resolvedOllama = Resolve-ExistingPath @($OllamaExe, $bundledOllama, ($ollamaCommand.Source))

$defaultModels = Join-Path $env:USERPROFILE ".ollama\models"
$bundledModels = Join-Path $root "vendor\ollama-models"
$resolvedModels = Resolve-ExistingPath @($OllamaModels, $bundledModels, $env:OLLAMA_MODELS, $defaultModels)
$electronBuilderInstalled = Test-Path (Join-Path $root "node_modules\electron-builder")

$errors = @()
$warnings = @()

if (-not $resolvedPython) {
    $errors += "Python runtime not found. Use scripts\prepare-desktop-runtime.ps1 or pass -PythonPath."
}
if ($RequireBundledRuntime -and -not (Test-Path $bundledPython)) {
    $errors += "Bundled Python missing at runtime\python\python.exe."
}
if (-not $resolvedOllama) {
    $errors += "Ollama executable not found. Install Ollama or copy ollama.exe to vendor\ollama\ollama.exe."
}
if ($RequireBundledRuntime -and -not (Test-Path $bundledOllama)) {
    $errors += "Bundled Ollama missing at vendor\ollama\ollama.exe."
}
if (-not $resolvedModels -and -not $AllowMissingModels) {
    $errors += "Ollama model store not found. Run scripts\import-ollama-models.ps1 after pulling models."
} elseif (-not $resolvedModels -and $AllowMissingModels) {
    $warnings += "Ollama model store was not found. This is allowed for thin installers; models must be pulled during setup or first run."
}
if ($RequireBundledModels -and -not (Test-Path (Join-Path $bundledModels "manifests"))) {
    $errors += "Bundled Ollama models missing at vendor\ollama-models\manifests."
}
if (-not $npmCommand) {
    $warnings += "npm was not found. Install Node.js before running scripts\package-desktop.ps1."
} elseif (-not $electronBuilderInstalled) {
    $warnings += "electron-builder is not installed. Run npm install before packaging."
}

if ($resolvedModels) {
    $sizeBytes = Get-DirectorySize $resolvedModels
    if ($sizeBytes -lt 100MB) {
        $warnings += "Model store appears small. Make sure required models are actually pulled."
    }
}

$result = [ordered]@{
    ok = ($errors.Count -eq 0)
    python = $resolvedPython
    ollama = $resolvedOllama
    ollama_models = $resolvedModels
    bundled_python = (Test-Path $bundledPython)
    bundled_ollama = (Test-Path $bundledOllama)
    bundled_models = (Test-Path (Join-Path $bundledModels "manifests"))
    npm = if ($npmCommand) { $npmCommand.Source } else { "" }
    electron_builder_installed = $electronBuilderInstalled
    errors = $errors
    warnings = $warnings
}

$result | ConvertTo-Json -Depth 4

if ($errors.Count -gt 0) {
    throw "Desktop preflight failed."
}
