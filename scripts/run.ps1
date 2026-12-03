Set-Location (Join-Path $PSScriptRoot "..")
$local = if ($env:TWQUANT_PYTHON) { $env:TWQUANT_PYTHON } else { "./.venv/Scripts/python.exe" }
if (-not (Test-Path -LiteralPath $local)) { throw "Run scripts/setup.ps1 first or set TWQUANT_PYTHON." }
& $local -m twquant.cli @args
exit $LASTEXITCODE
