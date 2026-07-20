param(
    [string]$Version = "22.13.1",
    [string]$SourceZip = "",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$toolsDir = Join-Path $root "tools"
$nodeDir = Join-Path $toolsDir "node"
$downloadDir = Join-Path $toolsDir "downloads"
$zipPath = if ($SourceZip) { $SourceZip } else { Join-Path $downloadDir "node-v$Version-win-x64.zip" }

if ((Test-Path (Join-Path $nodeDir "npm.cmd")) -and -not $Force) {
    [ordered]@{
        status = "already_ready"
        node = (Join-Path $nodeDir "node.exe")
        npm = (Join-Path $nodeDir "npm.cmd")
    } | ConvertTo-Json
    exit 0
}

if (Test-Path $nodeDir) {
    Remove-Item -LiteralPath $nodeDir -Recurse -Force
}

New-Item -ItemType Directory -Force -Path $downloadDir | Out-Null

if (-not $SourceZip) {
    $url = "https://nodejs.org/dist/v$Version/node-v$Version-win-x64.zip"
    Write-Host "Downloading $url"
    Invoke-WebRequest -Uri $url -OutFile $zipPath
}

$extractRoot = Join-Path $downloadDir "node-extract"
if (Test-Path $extractRoot) {
    Remove-Item -LiteralPath $extractRoot -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $extractRoot | Out-Null
Expand-Archive -LiteralPath $zipPath -DestinationPath $extractRoot -Force

$expanded = Get-ChildItem -LiteralPath $extractRoot -Directory | Select-Object -First 1
if (-not $expanded -or -not (Test-Path (Join-Path $expanded.FullName "npm.cmd"))) {
    throw "Downloaded Node.js archive did not contain npm.cmd."
}

Move-Item -LiteralPath $expanded.FullName -Destination $nodeDir
Remove-Item -LiteralPath $extractRoot -Recurse -Force

[ordered]@{
    status = "ready"
    version = $Version
    node = (Join-Path $nodeDir "node.exe")
    npm = (Join-Path $nodeDir "npm.cmd")
} | ConvertTo-Json
