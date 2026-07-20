param(
    [string]$Source = "",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$destination = Join-Path $root "vendor\ollama-models"

if (-not $Source) {
    if ($env:OLLAMA_MODELS) {
        $Source = $env:OLLAMA_MODELS
    } else {
        $Source = Join-Path $env:USERPROFILE ".ollama\models"
    }
}

if (-not (Test-Path $Source)) {
    throw "Ollama model store was not found at $Source. Pull models first, then rerun this script."
}

if ((Test-Path $destination) -and -not $Force) {
    throw "vendor\ollama-models already exists. Use -Force to replace/update it."
}

if ((Test-Path $destination) -and $Force) {
    Remove-Item -LiteralPath $destination -Recurse -Force
}

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $destination) | Out-Null
Copy-Item -LiteralPath $Source -Destination $destination -Recurse -Force

$size = (Get-ChildItem -LiteralPath $destination -Recurse -File -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum
[ordered]@{
    source = (Resolve-Path $Source).Path
    destination = (Resolve-Path $destination).Path
    size_gb = [math]::Round(($size / 1GB), 2)
} | ConvertTo-Json
