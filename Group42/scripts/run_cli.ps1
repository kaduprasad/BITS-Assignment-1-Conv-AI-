# Interactive command-line chat. Extra arguments are passed through, for example:
#   .\scripts\run_cli.ps1 --session my-session --transcript my_chat.md
. (Join-Path $PSScriptRoot "env.ps1")
Set-Location (Split-Path -Parent $PSScriptRoot)
& $global:Py -m pollinator_assistant @args
