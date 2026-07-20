param(
    [switch]$SkipPytest
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Get-Command python -ErrorAction SilentlyContinue
$node = Get-Command node -ErrorAction SilentlyContinue
$localPython = Join-Path $root "runtime\python\python.exe"
$localNode = Join-Path $root "tools\node\node.exe"
$localNpm = Join-Path $root "tools\node\npm.cmd"

$codexPython = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
$codexNode = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe"

if (-not $python -and (Test-Path $codexPython)) {
    $python = [pscustomobject]@{ Source = $codexPython }
}
if (Test-Path $localPython) {
    $python = [pscustomobject]@{ Source = $localPython }
}
if (-not $node -and (Test-Path $codexNode)) {
    $node = [pscustomobject]@{ Source = $codexNode }
}
if ((Test-Path $localNode) -and (Test-Path $localNpm)) {
    $node = [pscustomobject]@{ Source = $localNode }
    $env:PATH = "$(Split-Path -Parent $localNode);$env:PATH"
}

if (-not $python) {
    throw "Python was not found."
}
if (-not $node) {
    throw "Node.js was not found."
}

function Invoke-Checked {
    param(
        [scriptblock]$Command
    )

    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "Check failed with exit code $LASTEXITCODE."
    }
}

Write-Host "Checking Python syntax..."
Invoke-Checked { & $python.Source -m compileall api services database agents llm.py }

Write-Host "Checking JavaScript syntax..."
if (Test-Path "desktop\electron-main.js") {
    Invoke-Checked { & $node.Source --check desktop\electron-main.js }
}
if (Test-Path "frontend\vite.config.js") {
    if (-not (Test-Path $localNpm) -and -not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw "npm was not found. Run scripts\prepare-node-tool.ps1 before checking the Vue UI."
    }
    $npmSource = if (Test-Path $localNpm) { $localNpm } else { (Get-Command npm).Source }
    Invoke-Checked { & $npmSource run build:ui }
}

Write-Host "Checking FastAPI import..."
Invoke-Checked { & $python.Source -c "from api.main import app; print(app.title)" }

if (-not $SkipPytest -and (Test-Path "tests")) {
    Write-Host "Running unit tests..."
    Invoke-Checked { & $python.Source -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests }
}

Write-Host "All checks passed."
