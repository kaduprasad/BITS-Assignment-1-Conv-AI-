# Runs the test suite, then regenerates transcripts and metrics into evidence\.
. (Join-Path $PSScriptRoot "env.ps1")
Set-Location (Split-Path -Parent $PSScriptRoot)
& $global:Py -m pytest -v --junitxml=evidence\pytest_junit.xml 2>&1 | Tee-Object -FilePath evidence\pytest_log.txt
if ($LASTEXITCODE -ne 0) { Write-Error "Tests failed"; exit 1 }
& $global:Py scripts\generate_evidence.py
& $global:Py scripts\evaluate.py
