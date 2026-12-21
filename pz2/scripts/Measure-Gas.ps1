param([string]$Output = 'runtime/gas')
$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    $project = (Get-Location).Path
    $absoluteOutput = [IO.Path]::GetFullPath($Output, $project)
    New-Item -ItemType Directory -Force $absoluteOutput | Out-Null
    if (Test-Path .tools/solc.exe) { $env:FOUNDRY_SOLC = (Resolve-Path .tools/solc.exe).Path }
    forge test --offline --gas-report | Tee-Object "$absoluteOutput/gas-report.log"
    if ($LASTEXITCODE) { throw 'Помилка повного газового звіту' }
    forge test --offline --match-contract GasMeter --gas-report | Tee-Object "$absoluteOutput/gas-after.log"
    if ($LASTEXITCODE) { throw 'Помилка контрольного виміру' }

    $work = Join-Path $project ('runtime/gas-baseline-' + [guid]::NewGuid().ToString('N').Substring(0,8))
    New-Item -ItemType Directory -Force "$work/test" | Out-Null
    Copy-Item -LiteralPath 'src' -Destination "$work/src" -Recurse
    Copy-Item -LiteralPath 'test/GasMeter.t.sol' -Destination "$work/test/GasMeter.t.sol"
    $locations = $project.Replace('\','/')
    $settings = Get-Content -LiteralPath foundry.toml -Raw
    $settings = $settings -replace '(?m)^libs = .*', "libs = [`"$locations/.tools`", `"$locations/node_modules`"]"
    $settings = $settings.Replace('=node_modules/', "=$locations/node_modules/").Replace('=.tools/', "=$locations/.tools/")
    Set-Content -LiteralPath "$work/foundry.toml" -Value $settings -Encoding utf8NoBOM
    $source = Get-Content -LiteralPath "$work/src/Crowdfunding.sol" -Raw
    if (-not $source.Contains('        uint64 deadline;') -or -not $source.Contains('        uint248 amount;')) {
        throw 'Не знайдено полів для контрольного макета сховища'
    }
    $source = $source.Replace('        uint64 deadline;', '        uint256 deadline;').Replace('        uint248 amount;', '        uint256 amount;')
    Set-Content -LiteralPath "$work/src/Crowdfunding.sol" -Value $source -NoNewline -Encoding utf8NoBOM
    Push-Location $work
    try {
        forge test --offline --match-contract GasMeter --gas-report | Tee-Object "$absoluteOutput/gas-before.log"
        if ($LASTEXITCODE) { throw 'Помилка виміру базового макета' }
    }
    finally { Pop-Location }
}
finally { Pop-Location }
