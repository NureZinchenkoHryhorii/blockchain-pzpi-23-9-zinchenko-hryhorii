param([string]$Output = 'runtime/slither')
$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    $project = (Get-Location).Path
    $root = Split-Path (Split-Path $project -Parent) -Parent
    $out = [IO.Path]::GetFullPath($Output, $project)
    $work = Join-Path $root ('CrowdFund_Slither_' + [guid]::NewGuid().ToString('N').Substring(0,8))
    New-Item -ItemType Directory -Force $out,"$work/vendor" | Out-Null
    Copy-Item -LiteralPath 'src' -Destination "$work/src" -Recurse
    Copy-Item -LiteralPath 'node_modules/@openzeppelin/contracts' -Destination "$work/vendor/openzeppelin" -Recurse
    $env:VIRTUAL_ENV = (Resolve-Path .venv).Path
    $solc = (Resolve-Path .tools/solc.exe).Path
    $python = Join-Path $env:VIRTUAL_ENV 'Scripts/python.exe'
    Push-Location $work
    try {
        foreach ($name in 'Crowdfunding','CreatorRegistry','RewardToken') {
            # Fresh outputs prevent Slither from silently keeping an existing JSON report.
            $jsonPath = Join-Path $out "slither-$name.json"
            if (Test-Path -LiteralPath $jsonPath) { Remove-Item -LiteralPath $jsonPath }
            & $python -m slither "src/$name.sol" --compile-force-framework solc --solc $solc `
                --solc-remaps '@openzeppelin/contracts/=vendor/openzeppelin/' `
                '--solc-args=--optimize --optimize-runs 200 --evm-version cancun' `
                --filter-paths 'vendor' --json $jsonPath 2>&1 | Tee-Object "$out/slither-$name.log"
            if (-not (Test-Path -LiteralPath $jsonPath)) { throw "Slither не створив звіт для $name" }
            $result = Get-Content -LiteralPath $jsonPath -Raw | ConvertFrom-Json
            if (-not $result.success) { throw "Помилка аналізу $name" }
            $count = @($result.results.detectors | Where-Object { $null -ne $_ }).Count
            "$name — зауважень: $count, код Slither: $LASTEXITCODE"
        }
    }
    finally { Pop-Location }
}
finally { Pop-Location }
