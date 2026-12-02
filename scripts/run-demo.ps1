$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$env:PYTHONPATH = (Join-Path $Root "backend")
python (Join-Path $PSScriptRoot "run_demo.py") --config (Join-Path $Root "config.example.yaml")

