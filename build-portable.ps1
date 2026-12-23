#requires -Version 5.1
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $python = Join-Path $PSScriptRoot 'build\portable-env\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        & py.exe -3.12 -I -m venv build\portable-env
        if ($LASTEXITCODE) { throw 'Python 3.12 x64 with Tk is required' }
    }
    & $python -I -B -m pip install --disable-pip-version-check -r requirements-portable.txt -r requirements.txt
    if ($LASTEXITCODE) { throw 'Dependency installation failed' }
    & $python -I -B -m pip check
    if ($LASTEXITCODE) { throw 'Dependency validation failed' }
    & $python -I -B build_portable.py
    if ($LASTEXITCODE) { throw 'Portable build failed' }
} finally {
    Pop-Location
}
