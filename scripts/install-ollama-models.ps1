param(
    [string[]]$Models = @(),
    [string]$OllamaExe = "",
    [string]$OllamaModels = "",
    [switch]$Fast
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$resourceRoot = Split-Path -Parent $root

function Resolve-ExistingPath {
    param([string[]]$Candidates)
    foreach ($candidate in $Candidates) {
        if ($candidate -and (Test-Path $candidate)) {
            return (Resolve-Path $candidate).Path
        }
    }
    return ""
}

function Read-EnvFile {
    $envPath = Join-Path $root ".env"
    $values = @{}
    if (-not (Test-Path $envPath)) {
        return $values
    }
    foreach ($line in Get-Content -LiteralPath $envPath) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#") -or -not $trimmed.Contains("=")) {
            continue
        }
        $index = $trimmed.IndexOf("=")
        $key = $trimmed.Substring(0, $index).Trim()
        $value = $trimmed.Substring($index + 1).Trim().Trim('"').Trim("'")
        if ($key) {
            $values[$key] = $value
        }
    }
    return $values
}

$envFile = Read-EnvFile
$bundledOllama = Join-Path $root "vendor\ollama\ollama.exe"
$packagedOllama = Join-Path $resourceRoot "vendor\ollama\ollama.exe"
$ollamaCommand = Get-Command ollama -ErrorAction SilentlyContinue
$resolvedOllama = Resolve-ExistingPath @($OllamaExe, $bundledOllama, $packagedOllama, ($ollamaCommand.Source))
if (-not $resolvedOllama) {
    throw "Ollama executable was not found. Install Ollama or copy ollama.exe to vendor\ollama\ollama.exe."
}

if ($OllamaModels) {
    $env:OLLAMA_MODELS = $OllamaModels
} elseif ($env:OLLAMA_MODELS) {
    $env:OLLAMA_MODELS = $env:OLLAMA_MODELS
} else {
    $appData = if ($env:APPDATA) { $env:APPDATA } else { Join-Path $env:USERPROFILE "AppData\Roaming" }
    $userModelDir = Join-Path $appData "wacko-inc-os\ollama-models"
    New-Item -ItemType Directory -Force -Path $userModelDir | Out-Null
    $env:OLLAMA_MODELS = $userModelDir
}

if (-not $Models -or $Models.Count -eq 0) {
    if ($Fast) {
        $Models = @("qwen2.5:3b", "qwen2.5-coder:3b")
    } else {
        function ModelValue {
            param([string]$Name, [string]$Default)
            if ($envFile.ContainsKey($Name) -and $envFile[$Name]) {
                return $envFile[$Name]
            }
            $envValue = [Environment]::GetEnvironmentVariable($Name)
            if ($envValue) {
                return $envValue
            }
            return $Default
        }
        $Models = @(
            (ModelValue "OLLAMA_MANAGER_MODEL" "qwen2.5:3b"),
            (ModelValue "OLLAMA_REVIEWER_MODEL" "qwen2.5:3b"),
            (ModelValue "OLLAMA_DEVELOPER_MODEL" "qwen2.5-coder:3b"),
            (ModelValue "OLLAMA_SECURITY_MODEL" "qwen2.5-coder:3b"),
            (ModelValue "OLLAMA_TESTING_MODEL" "qwen2.5-coder:3b")
        ) | Where-Object { $_ } | Select-Object -Unique
    }
}

Write-Host "Using Ollama: $resolvedOllama"
Write-Host "Using model store: $env:OLLAMA_MODELS"
foreach ($model in $Models) {
    Write-Host "Pulling model: $model"
    & $resolvedOllama pull $model
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to pull model: $model"
    }
}

[ordered]@{
    ok = $true
    ollama = $resolvedOllama
    ollama_models = $env:OLLAMA_MODELS
    models = $Models
} | ConvertTo-Json -Depth 4
