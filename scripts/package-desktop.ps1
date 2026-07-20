param(
    [switch]$DirOnly,
    [switch]$Zip,
    [switch]$PortableZip,
    [switch]$Installer,
    [switch]$RequireBundledRuntime,
    [switch]$RequireBundledModels,
    [switch]$ThinInstaller
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if ($ThinInstaller) {
    if (-not $DirOnly -and -not $Zip -and -not $PortableZip -and -not $Installer) {
        $Installer = $true
    }
    $RequireBundledModels = $false
}

& (Join-Path $PSScriptRoot "desktop-preflight.ps1") `
    -RequireBundledRuntime:$RequireBundledRuntime `
    -RequireBundledModels:$RequireBundledModels `
    -AllowMissingModels:$ThinInstaller

$localNpm = Join-Path $root "tools\node\npm.cmd"
$npm = if (Test-Path $localNpm) { [pscustomobject]@{ Source = $localNpm } } else { Get-Command npm -ErrorAction SilentlyContinue }
if (-not $npm) {
    throw "npm was not found. Install Node.js or run scripts\prepare-node-tool.ps1 first."
}
if (Test-Path $localNpm) {
    $env:PATH = "$(Split-Path -Parent $localNpm);$env:PATH"
}

if (-not (Test-Path "node_modules\electron-builder")) {
    throw "electron-builder is not installed. Run npm install once before packaging."
}

function Invoke-Checked {
    param(
        [scriptblock]$Command,
        [string]$Message
    )

    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "$Message failed with exit code $LASTEXITCODE."
    }
}

Invoke-Checked { & $npm.Source run build:ui } "UI build"

function New-PortableZip {
    $sourceDir = Join-Path $root "dist-desktop\win-unpacked"
    if (-not (Test-Path $sourceDir)) {
        throw "Portable ZIP source was not found: $sourceDir"
    }

    $archive = Join-Path $root "dist-desktop\Wacko Inc OS-0.1.0-portable-windows.zip"
    if (Test-Path $archive) {
        Remove-Item -LiteralPath $archive -Force
    }

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $sourceDir,
        $archive,
        [System.IO.Compression.CompressionLevel]::Optimal,
        $false
    )

    try {
        $zip = [System.IO.Compression.ZipFile]::OpenRead($archive)
        $entryNames = $zip.Entries | ForEach-Object { $_.FullName.Replace([char]92, [char]47) }
        $requiredEntries = @(
            "Wacko Inc OS.exe",
            "resources/vendor/ollama/ollama.exe",
            "resources/app/scripts/install-ollama-models.ps1",
            "resources/app/scripts/install-ollama-models.bat"
        )
        foreach ($entry in $requiredEntries) {
            if ($entryNames -notcontains $entry) {
                throw "Portable ZIP is missing required entry: $entry"
            }
        }
        if ($entryNames | Where-Object { $_ -like "resources/vendor/ollama-models/*" }) {
            throw "Portable ZIP unexpectedly contains bundled Ollama models."
        }
    } catch {
        if (Test-Path $archive) {
            Remove-Item -LiteralPath $archive -Force
        }
        throw "Portable ZIP verification failed: $_"
    } finally {
        if ($zip) {
            $zip.Dispose()
        }
    }

    Get-Item $archive | Select-Object FullName, Length, LastWriteTime
}

function Invoke-Packaging {
    if ($DirOnly) {
        Invoke-Checked { & $npm.Source run package:dir } "Directory package"
    } elseif ($Installer) {
        Invoke-Checked { & $npm.Source run package:win } "Installer package"
    } elseif ($PortableZip) {
        Invoke-Checked { & $npm.Source run package:dir } "Directory package"
        New-PortableZip
    } elseif ($Zip) {
        Invoke-Checked { & $npm.Source run package:dir } "Directory package"
        New-PortableZip
    } else {
        Invoke-Checked { & $npm.Source run package:dir } "Directory package"
    }
}

if ($ThinInstaller) {
    Write-Host "Thin installer: vendor\ollama-models is excluded by package.json. Models are installed during setup or first run."
}

Invoke-Packaging
