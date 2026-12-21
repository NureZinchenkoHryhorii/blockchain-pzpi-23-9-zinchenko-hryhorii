$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    New-Item -ItemType Directory -Force .tools | Out-Null
    if (-not (Test-Path .tools/solc.exe)) {
        Invoke-WebRequest 'https://binaries.soliditylang.org/windows-amd64/solc-windows-amd64-v0.8.28+commit.7893614a.exe' -OutFile .tools/solc.exe
    }
    if (-not (Test-Path .tools/forge-std/src/Test.sol)) {
        Invoke-WebRequest 'https://codeload.github.com/foundry-rs/forge-std/tar.gz/refs/tags/v1.9.7' -OutFile .tools/forge-std.tar.gz
        tar.exe -xzf .tools/forge-std.tar.gz -C .tools
        if ($LASTEXITCODE) { throw 'Не вдалося розпакувати forge-std' }
        Move-Item -LiteralPath .tools/forge-std-1.9.7 -Destination .tools/forge-std
    }
    npm.cmd ci --ignore-scripts --no-audit --no-fund --cache .tools/npm-cache
    if ($LASTEXITCODE) { throw 'Не вдалося встановити npm-залежності' }
}
finally { Pop-Location }
