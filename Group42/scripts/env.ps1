# Dot-source from the project root:  . .\scripts\env.ps1
# Creates the virtual environment on first use and exposes $Py for the other scripts.
$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root ".venv"
if (-not (Test-Path (Join-Path $Venv "Scripts\python.exe"))) {
    Write-Host "Creating virtual environment in $Venv"
    python -m venv $Venv
    & (Join-Path $Venv "Scripts\python.exe") -m pip install -r (Join-Path $Root "requirements.txt")
}
$global:Py = Join-Path $Venv "Scripts\python.exe"
$env:PYTHONPATH = Join-Path $Root "src"
Write-Host "Python: $global:Py"
