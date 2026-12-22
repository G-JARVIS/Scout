#Requires -Version 5.1
<#
.SYNOPSIS
    Install every dependency Scout needs for development.

.DESCRIPTION
    Installs the Python core environment with uv and the desktop shell
    dependencies with pnpm, both from their committed lock files, then reports
    anything still missing. Safe to run repeatedly.

.PARAMETER SkipCore
    Leave the Python core environment alone.

.PARAMETER SkipDesktop
    Leave the desktop shell dependencies alone.

.EXAMPLE
    .\scripts\dev-setup.ps1
#>
[CmdletBinding()]
param(
    [switch]$SkipCore,
    [switch]$SkipDesktop
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $PSScriptRoot
$missing = [System.Collections.Generic.List[string]]::new()

function Write-Step { param([string]$Text) Write-Host "==> $Text" -ForegroundColor Cyan }
function Write-Ok { param([string]$Text) Write-Host "    $Text" -ForegroundColor Green }
function Write-Warn { param([string]$Text) Write-Host "    $Text" -ForegroundColor Yellow }

function Test-Tool {
    param([string]$Name)
    $null -ne (Get-Command $Name -ErrorAction SilentlyContinue)
}

Write-Step "Scout development setup"
Write-Host "    repository: $repo"

# --- Python core ------------------------------------------------------------
if (-not $SkipCore) {
    Write-Step "Core (Python 3.12, uv)"
    if (Test-Tool 'uv') {
        Push-Location $repo
        try {
            # uv fetches CPython 3.12 itself if the machine does not have it.
            uv sync --project core --frozen
            if ($LASTEXITCODE -ne 0) { throw "uv sync failed with exit code $LASTEXITCODE" }
            Write-Ok "core dependencies installed from core/uv.lock"

            # Installs all three stages: pre-commit, commit-msg and pre-push.
            uv run --project core pre-commit install
            if ($LASTEXITCODE -ne 0) { throw "pre-commit install failed with exit code $LASTEXITCODE" }
            Write-Ok "git hooks installed"

            # The blocked-word list is never committed. The repository variable
            # is the single source of truth; this writes the local copy from it.
            # Without the GitHub CLI the checks warn and skip, rather than
            # blocking a developer who cannot reach the variable.
            $wordList = Join-Path $repo '.git-blocked-words'
            if (Get-Command gh -ErrorAction SilentlyContinue) {
                $words = & gh variable get BLOCKED_WORDS --repo G-JARVIS/Scout 2>$null
                if ($LASTEXITCODE -eq 0 -and $words) {
                    Set-Content -Path $wordList -Value $words -Encoding utf8
                    Write-Ok "blocked-word list written to .git-blocked-words"
                } else {
                    Write-Warn "could not read the BLOCKED_WORDS variable; the name and message checks will skip"
                }
            } else {
                Write-Warn "GitHub CLI not found; .git-blocked-words not written, so the name and message checks will skip"
            }
        }
        finally {
            Pop-Location
        }
    }
    else {
        Write-Warn "uv not found. Install it: winget install --id=astral-sh.uv"
        $missing.Add('uv')
    }
}

# --- Desktop shell ----------------------------------------------------------
if (-not $SkipDesktop) {
    Write-Step "Desktop (Node 22.12+, pnpm)"
    if (-not (Test-Tool 'node')) {
        Write-Warn "Node.js not found. Install it: winget install --id=OpenJS.NodeJS.LTS"
        $missing.Add('node')
    }

    if (Test-Tool 'pnpm') {
        Push-Location (Join-Path $repo 'desktop')
        try {
            pnpm install --frozen-lockfile
            if ($LASTEXITCODE -ne 0) { throw "pnpm install failed with exit code $LASTEXITCODE" }
            Write-Ok "desktop dependencies installed from desktop/pnpm-lock.yaml"
        }
        finally {
            Pop-Location
        }
    }
    else {
        Write-Warn "pnpm not found. Enable it: corepack enable pnpm"
        $missing.Add('pnpm')
    }
}

# --- Rust, needed only to build the shell itself ------------------------------
Write-Step "Rust toolchain (only needed for 'pnpm tauri dev' and installers)"
if (Test-Tool 'cargo') {
    Write-Ok "cargo found"
}
else {
    Write-Warn "cargo not found. Install from https://rustup.rs, plus the"
    Write-Warn "Microsoft C++ Build Tools. Lint, typecheck and tests work without it."
}

# --- Result -------------------------------------------------------------------
Write-Step "Done"
if ($missing.Count -gt 0) {
    Write-Warn ("Still missing: " + ($missing -join ', '))
    Write-Host ""
    Write-Host "    Install the tools above, then run this script again." -ForegroundColor Yellow
    exit 1
}

Write-Host ""
Write-Host "    Next:" -ForegroundColor Green
Write-Host "      uv run --project core ruff check .      # lint"
Write-Host "      uv run --project core mypy              # typecheck"
Write-Host "      uv run --project core pytest            # test"
Write-Host "      uv run --project core python -m scout   # run the core"
Write-Host ""
exit 0
