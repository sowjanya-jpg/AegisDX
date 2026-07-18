# AegisDX Execution Helper Script
# Usage: .\run_aegisdx.ps1 [tests | demo | dashboard]

param (
    [string]$Action = "menu"
)

# Active virtual environment check
$venv_path = Join-Path $PSScriptRoot "venv"
if (Test-Path $venv_path) {
    Write-Host "[AegisDX] Activating virtual environment..." -ForegroundColor Cyan
    . (Join-Path $venv_path "Scripts\Activate.ps1")
} else {
    Write-Host "[AegisDX] Warning: No virtual environment folder found. Running against global python." -ForegroundColor Yellow
}

function Show-Menu {
    Clear-Host
    Write-Host "=================================================================" -ForegroundColor Cyan
    Write-Host "                AEGISDX DIGITAL TWIN COMMAND SHELL              " -ForegroundColor Cyan
    Write-Host "=================================================================" -ForegroundColor Cyan
    Write-Host "1. Run Complete Regression Test Suite (79 Tests)"
    Write-Host "2. Run E2E CIO Procurement & Sustainability Demo Scenario"
    Write-Host "3. Start Glassmorphic Twin Interactive Dashboard (FastAPI)"
    Write-Host "4. Exit"
    Write-Host "-----------------------------------------------------------------"
    $choice = Read-Host "Select an option [1-4]"
    
    switch ($choice) {
        "1" { Run-Tests }
        "2" { Run-Demo }
        "3" { Run-Dashboard }
        "4" { exit }
        default { Show-Menu }
    }
}

function Run-Tests {
    Write-Host "`n[AegisDX] Running pytest test suite..." -ForegroundColor Green
    pytest tests/ -v
    Write-Host "`nPress any key to return..."
    $null = [Console]::ReadKey($true)
    Show-Menu
}

function Run-Demo {
    Write-Host "`n[AegisDX] Launching CIO demo runner..." -ForegroundColor Green
    python demo_scenario.py
    Write-Host "`nPress any key to return..."
    $null = [Console]::ReadKey($true)
    Show-Menu
}

function Run-Dashboard {
    Write-Host "`n[AegisDX] Launching Digital Twin Dashboard API server..." -ForegroundColor Green
    Write-Host "[AegisDX] Server starting on http://127.0.0.1:8000" -ForegroundColor Cyan
    Write-Host "Press Ctrl+C to terminate server."
    python dashboard_server.py
}

if ($Action -eq "tests") {
    Run-Tests
} elseif ($Action -eq "demo") {
    Run-Demo
} elseif ($Action -eq "dashboard") {
    Run-Dashboard
} else {
    Show-Menu
}
