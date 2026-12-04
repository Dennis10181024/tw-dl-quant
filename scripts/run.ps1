Set-Location (Join-Path $PSScriptRoot "..")
$local = if ($env:TWQUANT_PYTHON) { $env:TWQUANT_PYTHON } else { "./.venv/Scripts/python.exe" }
if (-not (Test-Path -LiteralPath $local)) { throw "Run scripts/setup.ps1 first or set TWQUANT_PYTHON." }
if ($args.Count -gt 0 -and $args[0] -in @("paper-init", "paper-daily")) {
    & $local -X utf8 -m paper_trading.cli @args
    exit $LASTEXITCODE
}
if ($args.Count -gt 0 -and $args[0] -eq "dashboard") {
    $dashboardArgs = @($args | Select-Object -Skip 1)
    & $local -X utf8 -m streamlit run dashboard/app.py --server.address 127.0.0.1 @dashboardArgs
    exit $LASTEXITCODE
}
if ($args.Count -gt 0 -and $args[0] -eq "v3-check") {
    $checkArgs = @($args | Select-Object -Skip 1)
    & $local -X utf8 scripts/v3_daily_checklist.py @checkArgs
    exit $LASTEXITCODE
}
& $local -m twquant.cli @args
exit $LASTEXITCODE
