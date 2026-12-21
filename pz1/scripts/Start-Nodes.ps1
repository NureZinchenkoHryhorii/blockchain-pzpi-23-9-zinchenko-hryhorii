param([string]$Python, [string]$StateDirectory = 'state/cluster')
$ErrorActionPreference = 'Stop'
if (-not $Python) {
    $projectPython = Join-Path $PSScriptRoot '../../.venv/Scripts/python.exe'
    $Python = if (Test-Path -LiteralPath $projectPython) { (Resolve-Path $projectPython).Path } else { 'python' }
}
Push-Location (Join-Path $PSScriptRoot '..')
try {
    & $Python -m ownchain.cluster start --directory $StateDirectory
    if ($LASTEXITCODE -ne 0) { throw "Cluster startup failed (exit code $LASTEXITCODE)." }
}
finally { Pop-Location }
