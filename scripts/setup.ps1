param(
    [string]$PythonExe,
    [string]$Venv = ".venv"
)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$venvPython = Join-Path $Venv "Scripts/python.exe"

if (-not $PythonExe -and (Test-Path -LiteralPath $venvPython)) {
    $PythonExe = (Resolve-Path -LiteralPath $venvPython).Path
}

if (-not $PythonExe) {
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($launcher) {
        $candidate = & $launcher.Source -3.12 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0) { $PythonExe = $candidate }
    }
    if (-not $PythonExe) { $PythonExe = "python" }
}

$runtime = & $PythonExe -c "import sys,sysconfig; print('.'.join(map(str,sys.version_info[:2]))+' '+sysconfig.get_platform())"
if ($LASTEXITCODE -ne 0 -or $runtime -ne "3.12 win-amd64") {
    throw "Windows x64 CPython 3.12 is required. Pass its python.exe using -PythonExe."
}
if (-not (Test-Path -LiteralPath $venvPython)) {
    & $PythonExe -m venv $Venv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
$local = (Resolve-Path -LiteralPath $venvPython).Path
& $local -m pip install --disable-pip-version-check -r requirements.txt
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $local -m pip install --disable-pip-version-check --no-deps --no-build-isolation -e .
exit $LASTEXITCODE
