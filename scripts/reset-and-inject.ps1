param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("app-release-regression", "rds-slow-query")]
    [string]$Scenario,
    [string]$InjectionId
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$arguments = @(
    (Join-Path $PSScriptRoot "simulate_fault.py"),
    "reset-and-inject",
    "--scenario",
    $Scenario
)
if ($InjectionId) {
    $arguments += @("--injection-id", $InjectionId)
}

& python @arguments
if ($LASTEXITCODE -ne 0) {
    throw "Simulation injection failed with exit code $LASTEXITCODE"
}
