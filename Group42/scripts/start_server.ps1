# Starts the PolliCheck API and web chat on http://127.0.0.1:<Port> (Ctrl+C to stop).
# Example:  .\scripts\start_server.ps1 -Port 8042 -DemoDate 2026-12-10
param([int]$Port = 8042, [string]$DemoDate = "")
. (Join-Path $PSScriptRoot "env.ps1")
Set-Location (Split-Path -Parent $PSScriptRoot)
if ($DemoDate) { $env:PHV_TODAY = $DemoDate }
& $global:Py -m uvicorn pollinator_assistant.server:app --host 127.0.0.1 --port $Port
