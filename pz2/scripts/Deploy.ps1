param(
    [ValidateSet('Anvil', 'Sepolia')][string]$Network = 'Anvil',
    [string]$Account,
    [switch]$Verify
)
$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    if (Test-Path -LiteralPath .tools/solc.exe) { $env:FOUNDRY_SOLC = (Resolve-Path .tools/solc.exe).Path }
    if ($Network -eq 'Anvil') {
        $rpc = 'http://127.0.0.1:8545'
        $expected = 31337
        $list = Invoke-RestMethod -Uri $rpc -Method Post -ContentType 'application/json' -Body '{"jsonrpc":"2.0","id":1,"method":"eth_accounts","params":[]}'
        if (-not $list.result.Count) { throw 'Anvil не надав локальних акаунтів' }
        $env:CROWDFUND_ADMIN = $list.result[0]
        if (-not $env:CROWDFUND_INITIAL_CREATOR) { $env:CROWDFUND_INITIAL_CREATOR = $env:CROWDFUND_ADMIN }
        $signerFlags = @('--unlocked', '--offline')
    } else {
        $rpc = $env:SEPOLIA_RPC_URL
        $expected = 11155111
        if (-not $rpc -or -not $Account -or -not $env:CROWDFUND_ADMIN) {
            throw 'Вкажіть SEPOLIA_RPC_URL, адресу CROWDFUND_ADMIN та назву локального keystore через -Account'
        }
        if ($Verify -and -not $env:ETHERSCAN_API_KEY) { throw 'Для -Verify потрібен ETHERSCAN_API_KEY' }
        if (-not $env:CROWDFUND_INITIAL_CREATOR) { $env:CROWDFUND_INITIAL_CREATOR = $env:CROWDFUND_ADMIN }
        $signerFlags = @('--account', $Account)
    }
    $chain = Invoke-RestMethod -Uri $rpc -Method Post -ContentType 'application/json' -Body '{"jsonrpc":"2.0","id":1,"method":"eth_chainId","params":[]}'
    if (-not $chain.result -or [Convert]::ToInt32($chain.result.Substring(2), 16) -ne $expected) {
        throw 'RPC підключено до непідтримуваної мережі'
    }
    $env:CROWDFUND_CHAIN_ID = [string]$expected
    $env:CROWDFUND_RPC_URL = $rpc
    if ($Network -eq 'Sepolia' -and $Verify) { $signerFlags += '--verify' }
    forge script script/Deploy.s.sol:Deploy --rpc-url crowdfund --sender $env:CROWDFUND_ADMIN --broadcast @signerFlags
    if ($LASTEXITCODE) { throw 'Forge script завершився помилкою' }
    node scripts/export-deployment.mjs $expected
    if ($LASTEXITCODE) { throw 'Помилка експорту квитанцій' }
}
finally { Pop-Location }
