param(
    [string]$PythonExe = "./.venv/Scripts/python.exe",
    [ValidateSet("auto", "cuda", "cpu")][string]$Device = "cuda"
)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
git --version
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$gpu = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($gpu) {
    & $gpu.Source --query-gpu=name,driver_version,memory.total,memory.free,compute_cap --format=csv
} else {
    Write-Output "nvidia-smi unavailable"
}
& $PythonExe scripts/check_environment.py --device $Device
exit $LASTEXITCODE
