$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$env:PYTHONPATH = (Join-Path $Root "backend")
python (Join-Path $PSScriptRoot "run_tests.py")

