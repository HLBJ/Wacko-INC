#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
powershell.exe -ExecutionPolicy Bypass -NoProfile -File "${SCRIPT_DIR}/prepare-desktop-runtime.ps1" "$@"
