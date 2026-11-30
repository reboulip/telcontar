# Gate G0, POC-1: run from the unzipped kit folder on a clean Windows PC. Needs uv and network.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw 'uv is not installed (see the install step of the test book).'
}
# A Python managed by uv: nothing from an existing installation helps the engine to load.
uv venv --python 3.12 --python-preference only-managed .venv
if ($LASTEXITCODE -ne 0) { throw 'uv venv failed' }
uv pip install --python .venv\Scripts\python.exe ladybug==0.23.0
if ($LASTEXITCODE -ne 0) { throw 'ladybug install failed' }
& .venv\Scripts\python.exe clean_check.py
exit $LASTEXITCODE
