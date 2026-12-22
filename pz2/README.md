# CrowdFund

Практична робота № 2 з дисципліни «Технологія блокчейн та машинне навчання». Сценарій A «Краудфандинг із поверненням коштів».

**Зінченко Григорій Євгенович · ПЗПІ-23-9 · індивідуальна робота**
Викладач — Терещенко Г. Ю.

CrowdFund збирає ETH на кампанії, дозволяє авторам забирати кошти після успішного збору, а вкладникам — отримувати CFW або повертати ETH. React-інтерфейс підключає MetaMask. Індексатор зберігає історію подій і повторно завантажує відкинуту ділянку після реорганізації.

## Встановлення

Команди наведено для Windows PowerShell із каталогу `pz2/`. Потрібні Node.js, npm, Foundry та Python для Slither. Перевірено з Node.js 24.16.0, Foundry 1.3.1 і Solidity 0.8.28. Скрипт встановлює зафіксовані версії Solidity, forge-std та npm-пакетів.

```powershell
.\scripts\Install-Tools.ps1
$env:FOUNDRY_SOLC = (Resolve-Path .tools/solc.exe).Path
forge test --offline --list
npm.cmd run abi
```

`forge test --list` компілює артефакти, потрібні експортеру ABI. У Windows-пісочниці цей виклик працює також тоді, коли `forge build` не може записати глобальний кеш сигнатур. ABI для трьох контрактів також включено до Git.

## Локальне розгортання

1. У першому PowerShell запустіть `anvil --host 127.0.0.1 --chain-id 31337 --silent`.
2. У другому виконайте команди з `pz2/`. Скрипт використовує відкритий акаунт Anvil, призначає його першим автором і зберігає квитанції.

```powershell
.\scripts\Deploy.ps1 -Network Anvil
npm.cmd run indexer
```

3. У третьому виконайте `npm.cmd run dev` і відкрийте [локальний інтерфейс](http://127.0.0.1:5173).
4. Під’єднайте в MetaMask тестову мережу `Anvil`, RPC `http://127.0.0.1:8545`, ID `31337`, символ `ETH`. Для ручної демонстрації використовуйте тільки імпортовані тестові акаунти поточного Anvil. Скрипт використовує першу адресу як адміністратора. Через «Реєстр авторів» можна надати роль іншій тестовій адресі.
5. Створіть два збори з цілями, наприклад, 0,5 та 1 ETH. З другого акаунта внесіть 0,8 та 0,1 ETH відповідно. Після дедлайну завершіть обидва збори. Успішна кампанія дає автору 0,8 ETH, а вкладнику 0,8 CFW. У невдалій вкладник повертає 0,1 ETH.

Для відтворюваного наскрізного сценарію звільніть порти 8545, 5173 та 8787. Наведена команда стартує й завершує власні процеси. Вона керує Chromium, проводить справжні транзакції з двох відкритих акаунтів Anvil через тестовий інтерфейс EIP-1193 і перевіряє API історії після реорганізації та перезапуску. `CHROME_PATH` за потреби вказує шлях до Chromium.

```powershell
node scripts/integration.mjs runtime/integration-evidence
```

Автоматизований прогін на Anvil перевіряє повідомлення dApp для `ZeroContribution`. Під час оцінки газу контракт відхиляє внесок 0 ETH. Браузер показує «Введіть суму внеску більше нуля.». Транзакція з нульовим внеском не транслюється. Скрипт зберігає `anvil-dapp-error.json` та `screenshots/22_anvil_dapp_readable_error.png`.

## Перевірки

```powershell
$env:FOUNDRY_SOLC = (Resolve-Path .tools/solc.exe).Path
New-Item -ItemType Directory -Force runtime | Out-Null
forge test --offline -vv
forge coverage --offline --report summary --report lcov --report-file runtime/coverage.lcov
forge test --offline --match-test testGuardedRefundRejectsNestedEntryWithoutChangingBalances -vv
.\scripts\Measure-Gas.ps1
npm.cmd run test:indexer
npm.cmd run build
node scripts/render-diagrams.mjs
```

Захисний тест перевіряє відмову за вже зайнятого `ReentrancyGuard`, незмінність балансу після цієї відмови та правильну окрему виплату. Інструкція запуску Slither та розбір результатів є в [результатах](docs/verification.md).

## Sepolia

Для роботи з підтвердженим розгортанням використайте публічну конфігурацію з трьома адресами та квитанціями.

```powershell
$env:CROWDFUND_CHAIN_ID = '11155111'
$env:CROWDFUND_RPC_URL = 'https://ethereum-sepolia-rpc.publicnode.com'
$env:CROWDFUND_DEPLOYMENT = 'deployments/sepolia-public.json'
npm.cmd run indexer
```

В іншому PowerShell з каталогу `pz2/` запустіть `npm.cmd run dev`. [Публічні адреси й квитанції](deployments/sepolia-public.json)

### Нове тестове розгортання

Потрібні RPC Sepolia, окремий тестовий акаунт з **Sepolia ETH** та за потреби API-ключ Etherscan. Створіть захищений локальний keystore через `cast wallet import crowdfund-sepolia --interactive` і завантажте налаштування у поточний сеанс PowerShell через змінні з [прикладу](.env.example). `CROWDFUND_ADMIN` має бути адресою підписувача з keystore. `CROWDFUND_INITIAL_CREATOR` необов’язкова.

```powershell
.\scripts\Sepolia.ps1 -Action Preflight
.\scripts\Deploy.ps1 -Network Sepolia -Account crowdfund-sepolia
.\scripts\Sepolia.ps1 -Action Verify
Remove-Item Env:CROWDFUND_DEPLOYMENT -ErrorAction SilentlyContinue
$env:CROWDFUND_CHAIN_ID = '11155111'
$env:CROWDFUND_RPC_URL = $env:SEPOLIA_RPC_URL
npm.cmd run indexer
```

Скрипт перевіряє chain ID, а Solidity-скрипт приймає тільки Anvil або Sepolia. RPC з обліковими даними належить бекенду індексатора. Публічний API повертає лише chain ID, перший блок і адреси. Якщо розгортання Sepolia вже підтверджено квитанціями, запускайте тільки `Sepolia.ps1 -Action Verify`. Для цього потрібні Standard JSON-файли відповідного розгортання.

[Покроковий сценарій Sepolia й офіційного MetaMask](docs/sepolia-runbook.md) описує повторне використання налаштувань LR2, оцінку gas, окрему верифікацію та ручну перевірку обох кампаній.

Фактичний ручний прогін двох акаунтів в офіційному MetaMask завершено. У Sepolia підтверджено 11 транзакцій та 12 подій проєкту. Кампанія №1 повернула вкладнику 0,00005 Sepolia ETH. Кампанія №2 виплатила автору 0,00005 Sepolia ETH і нарахувала вкладнику 0,00005 CFW. Кампанія №0 залишалась активною до свого дедлайну. Квитанції й кадри збережено в архівах матеріалів ПЗ № 2. [Підсумковий аудит методички](docs/checklist.md)

## Документи

- [Вимоги, 3 ролі та 9 сценаріїв](docs/design.md)
- [Діаграма станів](docs/states.mmd) і [схема взаємодії](docs/architecture.mmd)
- [Контракти, функції та події](docs/contracts.md)
- [Тести, покриття, Slither, газ і розгортання](docs/verification.md)
- [Таблиця відповідності](docs/checklist.md)

Під час розробки застосовано OpenAI Codex. Проєкт призначено для навчальних тестових мереж.
