param(
    [ValidateSet('Preflight', 'Verify', 'Check')][string]$Action = 'Preflight',
    [string]$Deployment = 'deployments/11155111.json',
    [string]$Output = 'runtime/sepolia-verification.json',
    [string]$StandardJsonDirectory = 'runtime/sepolia-source',
    [string[]]$Accounts = @()
)
$ErrorActionPreference = 'Stop'
$chain = 11155111
$rpc = $env:SEPOLIA_RPC_URL
$key = $env:ETHERSCAN_API_KEY
$api = 'https://api.etherscan.io/v2/api'
$explorer = 'https://sepolia.etherscan.io'
$compiler = 'v0.8.28+commit.7893614a'

function Invoke-SepoliaRpc([string]$Method, [object[]]$Parameters = @()) {
    $request = @{ jsonrpc = '2.0'; id = 1; method = $Method; params = $Parameters } | ConvertTo-Json -Compress
    try {
        $response = Invoke-RestMethod -Uri $rpc -Method Post -ContentType 'application/json' -Body $request -TimeoutSec 20
    } catch { throw "RPC недоступний для $Method. Перевірте налаштування у своєму сеансі." }
    if ($response.error -or $null -eq $response.result) { throw "RPC не повернув результат для $Method." }
    return $response.result
}

function Invoke-SepoliaExplorer([string]$Query) {
    $encoded = [uri]::EscapeDataString($key)
    try { return Invoke-RestMethod -Uri "$api`?chainid=$chain&$Query&apikey=$encoded" -TimeoutSec 20 }
    catch { throw 'Etherscan API недоступний. Перевірте мережу та доступність API.' }
}

function Assert-Address([string]$Address, [string]$Label) {
    if ($Address -notmatch '^0x[0-9a-f]{40}$' -or $Address -eq '0x0000000000000000000000000000000000000000') {
        throw "$Label має бути ненульовою публічною адресою Ethereum."
    }
}

function Get-VerifiedSource([string]$Address, [string]$Name) {
    $reply = Invoke-SepoliaExplorer "module=contract&action=getsourcecode&address=$Address"
    if ($reply.status -ne '1') { throw 'Etherscan не повернув дані про контракт. Перевірте стан API.' }
    $entry = @($reply.result)[0]
    if ($entry.SourceCode -and $entry.ContractName -eq $Name -and $entry.CompilerVersion -eq $compiler) {
        return $entry
    }
}

function Send-VerifiedSource([string]$Address, [string]$Name, [string]$ConstructorArguments) {
    $inputFile = Join-Path $StandardJsonDirectory "$Name.json"
    if (-not (Test-Path -LiteralPath $inputFile -PathType Leaf)) {
        throw "Підготуйте Standard JSON для $Name у $StandardJsonDirectory."
    }
    $body = [ordered]@{
        apikey = $key
        contractaddress = $Address
        sourceCode = Get-Content -LiteralPath $inputFile -Raw
        contractname = "src/$Name.sol:${Name}"
        compilerversion = $compiler
        codeformat = 'solidity-standard-json-input'
        constructorArguments = $ConstructorArguments.Substring(2)
        licenseType = '3'
    }
    try {
        $reply = Invoke-RestMethod -Uri "$api`?chainid=$chain&module=contract&action=verifysourcecode" `
            -Method Post -ContentType 'application/x-www-form-urlencoded' -Body $body -TimeoutSec 30
    } catch { throw "Не вдалося надіслати Standard JSON для $Name в Etherscan." }
    $result = [string]$reply.result
    if ($reply.status -ne '1' -or $result -notmatch '^[A-Za-z0-9-]{10,100}$') {
        if ($result -match 'already verified') { return }
        $detail = ($result.Replace($key, '[приховано]') -replace '[\r\n]+', ' ')
        if ($detail.Length -gt 300) { $detail = $detail.Substring(0, 300) }
        throw "Etherscan не прийняв Standard JSON для ${Name}. $detail"
    }
    for ($attempt = 0; $attempt -lt 24; $attempt++) {
        Start-Sleep -Seconds 4
        $status = Invoke-SepoliaExplorer "module=contract&action=checkverifystatus&guid=$result"
        if ($status.status -eq '1' -or $status.result -match 'already verified') { return }
        if ($status.result -notmatch 'pending|queue|rate limit') {
            $detail = ([string]$status.result).Replace($key, '[приховано]') -replace '[\r\n]+', ' '
            if ($detail.Length -gt 300) { $detail = $detail.Substring(0, 300) }
            throw "Etherscan відхилив верифікацію ${Name}. $detail"
        }
    }
    throw "Запит для $Name ще в черзі Etherscan. Повторіть перевірку пізніше."
}

Push-Location (Join-Path $PSScriptRoot '..')
try {
    if (-not $rpc -or -not $key) { throw 'Задайте SEPOLIA_RPC_URL і ETHERSCAN_API_KEY у поточному PowerShell.' }
    $endpoint = $null
    if (-not [uri]::TryCreate($rpc, [UriKind]::Absolute, [ref]$endpoint) -or $endpoint.Scheme -ne 'https') {
        throw 'Для Sepolia потрібна абсолютна HTTPS-адреса RPC.'
    }
    $network = Invoke-SepoliaRpc 'eth_chainId'
    if ($network -ne '0xaa36a7') { throw 'RPC не відповідає Sepolia (11155111).' }
    $apiProbe = Invoke-SepoliaExplorer 'module=proxy&action=eth_blockNumber'
    if ($apiProbe.result -notmatch '^0x[0-9a-f]+$') {
        throw 'Ключ Etherscan не пройшов перевірку на Sepolia. Перевірте ключ, тариф або ліміти.'
    }

    if ($Action -eq 'Preflight') {
        Write-Output 'PASS: RPC Sepolia (11155111) та Etherscan API V2 відповідають.'
        foreach ($address in $Accounts) {
            Assert-Address $address 'Рахунок'
            $balanceHex = Invoke-SepoliaRpc 'eth_getBalance' @($address, 'latest')
            if ($balanceHex -notmatch '^0x[0-9a-f]+$') { throw 'RPC повернув некоректний баланс.' }
            $balanceWei = [System.Numerics.BigInteger]::Parse('0' + $balanceHex.Substring(2), [Globalization.NumberStyles]::AllowHexSpecifier)
            [pscustomobject]@{ Address = $address; BalanceWei = $balanceWei.ToString() }
        }
        return
    }

    $record = Get-Content -LiteralPath $Deployment -Raw | ConvertFrom-Json
    if ($record.chainId -ne $chain -or @($record.receipts).Count -lt 5 -or
        @($record.receipts | Where-Object status -ne 1).Count) { throw 'Потрібні успішні квитанції розгортання Sepolia.' }
    $registry = $record.addresses.registry
    $token = $record.addresses.token
    $fund = $record.addresses.crowdfunding
    $creation = @($record.receipts | Where-Object action -EQ 'Crowdfunding')
    if ($creation.Count -ne 1 -or $creation[0].contractAddress -ne $fund) { throw 'Некоректна квитанція Crowdfunding.' }
    $admin = $creation[0].from
    foreach ($address in $registry, $token, $fund, $admin) { Assert-Address $address 'Адреса розгортання' }

    $targets = @(
        @{ Name = 'CreatorRegistry'; Address = $registry; Signature = 'constructor(address)'; Values = @($admin) }
        @{ Name = 'RewardToken'; Address = $token; Signature = 'constructor(address)'; Values = @($admin) }
        @{ Name = 'Crowdfunding'; Address = $fund; Signature = 'constructor(address,address,address)'; Values = @($admin, $registry, $token) }
    )

    $verified = foreach ($target in $targets) {
        $name = $target.Name
        $address = $target.Address
        $bytecode = Invoke-SepoliaRpc 'eth_getCode' @($address, 'latest')
        if ($bytecode -notmatch '^0x[0-9a-f]{2,}$') { throw "У Sepolia відсутній код $name." }
        $entry = Get-VerifiedSource $address $name
        if (-not $entry -and $Action -eq 'Verify') {
            $values = $target.Values
            $encoded = cast abi-encode $target.Signature @values
            if ($LASTEXITCODE -ne 0 -or $encoded -notmatch '^0x[0-9a-f]+$') { throw "Не вдалося кодувати конструктор $name." }
            Write-Host "Верифікація $name у Sepolia…"
            Send-VerifiedSource $address $name $encoded
            for ($attempt = 0; $attempt -lt 5 -and -not $entry; $attempt++) {
                Start-Sleep -Seconds 2
                $entry = Get-VerifiedSource $address $name
            }
            if (-not $entry) {
                throw "Etherscan ще не повернув підтверджені вихідні файли $name через API. Повторіть перевірку пізніше."
            }
        }
        if (-not $entry) { throw "Джерельний код $name ще не підтверджено у Sepolia." }
        [pscustomobject]@{
            Name = $name; Address = $address; Confirmed = $true
            CompilerVersion = $entry.CompilerVersion; VerificationUrl = "$explorer/address/$address#code"
        }
    }
    $evidencePath = [IO.Path]::GetFullPath($Output, (Get-Location).Path)
    New-Item -ItemType Directory -Force (Split-Path -Parent $evidencePath) | Out-Null
    @{ chainId = $chain; checkedUtc = [DateTimeOffset]::UtcNow.ToString('o'); contracts = @($verified) } |
        ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $evidencePath -Encoding utf8NoBOM
    $verified | Format-Table Name,Address,Confirmed -AutoSize
    Write-Output "Збережено підтвердження Etherscan: $evidencePath"
}
finally { Pop-Location }
