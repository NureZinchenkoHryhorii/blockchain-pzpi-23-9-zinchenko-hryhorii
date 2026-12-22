# Розгортання і ручна перевірка CrowdFund у Sepolia

Усі транзакції цього сценарію виконуються в Sepolia (chain ID `11155111`). Після кожного етапу зупиніться для підтвердження. Для перевірки достатньо публічних адрес, хешів транзакцій і статусів на екрані.

## 1. Вибрати мережу та тестові рахунки

В офіційному розширенні MetaMask відкрийте список мереж і ввімкніть **Show test networks**, якщо Sepolia прихована. Виберіть **Sepolia** і два окремі тестові рахунки. Один буде автором, інший — вкладником. Обидва потребують Sepolia ETH для gas, а вкладник — також суми внесків. Вибір мережі та рахунків не надсилає транзакцій. Підтвердьте готовність і запишіть дві публічні адреси. [Довідка MetaMask](https://support.metamask.com/configure/networks/how-to-view-testnets-in-metamask/)

## 2. Перевірити RPC, Etherscan і Foundry keystore

Відкрийте PowerShell 7 у `pz2/`. Для повторного використання налаштувань лабораторної ChainCompress LR2 працюйте в сеансі, де є `CHAINCOMPRESS_SEPOLIA_RPC_URL` та `ETHERSCAN_API_KEY`. Якщо змінних немає, заповніть їх у локальному запиті з маскуванням. Значення залишатимуться в поточному сеансі.

Якщо RPC із LR2 більше недоступний, можна задати публічний Sepolia RPC перед виконанням наступного блоку. Ключ Etherscan налаштовується окремо. [Sepolia RPC від PublicNode](https://ethereum.publicnode.com/?sepolia=)

```powershell
$env:SEPOLIA_RPC_URL = 'https://ethereum-sepolia-rpc.publicnode.com'
```

```powershell
Set-Location 'D:\Blockchain_pz\blockchain-pzpi-23-9-zinchenko-hryhorii\pz2'

if (-not $env:SEPOLIA_RPC_URL) {
    $env:SEPOLIA_RPC_URL = $env:CHAINCOMPRESS_SEPOLIA_RPC_URL
}
if (-not $env:SEPOLIA_RPC_URL) {
    $env:SEPOLIA_RPC_URL = Read-Host 'HTTPS RPC Sepolia' -MaskInput
}
if (-not $env:ETHERSCAN_API_KEY) {
    $env:ETHERSCAN_API_KEY = Read-Host 'API-ключ Etherscan' -MaskInput
}
.\scripts\Sepolia.ps1 -Action Preflight
cast wallet list
```

Оберіть наявний alias тестового Foundry keystore. Якщо для підписання потрібен пароль, Foundry запитає його локально. Отримайте тільки відкриту адресу.

```powershell
$account = Read-Host 'Назва тестового Foundry keystore'
cast wallet address --account $account
$env:CROWDFUND_ADMIN = Read-Host 'Публічна адреса підписувача з keystore'
$env:CROWDFUND_INITIAL_CREATOR = Read-Host 'Публічна адреса автора в MetaMask'
$backer = Read-Host 'Публічна адреса вкладника в MetaMask'
.\scripts\Sepolia.ps1 -Action Preflight -Accounts @(
    $env:CROWDFUND_ADMIN, $env:CROWDFUND_INITIAL_CREATOR, $backer
)
```

Адреса автора може відрізнятися від адреси підписувача Foundry. Скрипт під час розгортання зареєструє автора за `CROWDFUND_INITIAL_CREATOR`. Підтвердьте успішний preflight; можна поділитися рядком PASS і публічними адресами.

## 3. Оцінити вартість та розгорнути

Спочатку виконайте симуляцію. Вона не транслює транзакцій.

```powershell
$env:FOUNDRY_SOLC = (Resolve-Path .tools/solc.exe).Path
$env:CROWDFUND_CHAIN_ID = '11155111'
$env:CROWDFUND_RPC_URL = $env:SEPOLIA_RPC_URL
forge script script/Deploy.s.sol:Deploy --rpc-url crowdfund --sender $env:CROWDFUND_ADMIN
```

Зіставте оцінку gas з балансом підписувача. Підтвердьте результат симуляції перед трансляцією. Якщо для цього сценарію вже існують квитанції, спочатку перевірте їх, щоб не створити ще одне розгортання.

```powershell
.\scripts\Deploy.ps1 -Network Sepolia -Account $account
```

Це має створити три контракти, надати роль мінтера й зареєструвати автора. Скрипт експортує 5 успішних квитанцій у `deployments/11155111.json`. У разі часткового успіху збережіть публічні хеші та зупиніться для діагностики. Не запускайте нове розгортання, щоб виправити лише перевірку вихідного коду.

## 4. Верифікувати всі три адреси

Команда читає вже збережені квитанції, кодує фактичні аргументи конструкторів і перевіряє наявність байткоду в Sepolia. Для розгортання CrowdFund підготовлено файли `runtime/sepolia-source/{CreatorRegistry,RewardToken,Crowdfunding}.json`. Вони відтворюють точний байткод створення, включно з метаданими компілятора. Перед подачею скрипт перевіряє наявність опублікованого коду у Etherscan. Підписання або надсилання транзакцій не потрібне.

```powershell
.\scripts\Sepolia.ps1 -Action Verify -Output '../../CrowdFund_PZ2_Report_Materials/logs/sepolia/sepolia-verification.json'
.\scripts\Sepolia.ps1 -Action Check -Output '../../CrowdFund_PZ2_Report_Materials/logs/sepolia/sepolia-verification.json'
```

Успіх означає наявність `SourceCode` для всіх трьох очікуваних імен контрактів у відповіді Etherscan. Результати незалежної перевірки Sourcify збережено окремо в `logs/sepolia/sourcify-verification.json` у матеріалах звіту. [Верифікація Etherscan API V2](https://docs.etherscan.io/contract-verification/verify-with-api)

## 5. Запустити dApp і під’єднати MetaMask

Запустіть індексатор у тому самому PowerShell, у якому налаштовано RPC. Запустіть Vite в другому PowerShell з каталогу `pz2/`.

```powershell
$env:CROWDFUND_CHAIN_ID = '11155111'
$env:CROWDFUND_RPC_URL = $env:SEPOLIA_RPC_URL
npm.cmd run indexer
```

```powershell
npm.cmd run dev
```

Відкрийте [CrowdFund локально](http://127.0.0.1:5173), натисніть «Підключити MetaMask» і дозвольте підключення лише обраного тестового автора. В інтерфейсі мають з’явитися мережа Sepolia, адреса та роль «Автор» або «Адмін і автор». Підтвердьте етап. Підключення рахунку не витрачає ETH.

## 6. Створити кампанії від автора

Задайте дедлайн з резервом часу на дві транзакції внесків і підтвердження етапів. Приклади параметрів, якщо баланси достатні:

| Кампанія | Ціль | Запланований внесок вкладника |
| --- | ---: | ---: |
| Майстерня спільноти | 0,0001 ETH | 0,0002 ETH |
| Збір на навчальні набори | 0,0003 ETH | 0,00005 ETH |

Перед підписом кожної транзакції перевірте Sepolia, адресу `Crowdfunding` і суму. Після створення обох кампаній зафіксуйте їхні номери та два хеші Etherscan. Підтвердьте етап.

## 7. Внести кошти від вкладника

Перемкніть обраний рахунок у MetaMask на вкладника й перевірте адресу у CrowdFund. Внесіть узгоджені суми до дедлайну. Перевірте, що один збір перевищив ціль, а другий залишився нижче неї. Підтвердьте етап після двох квитанцій.

## 8. Завершити обидві кампанії після дедлайну

Коли інтерфейс покаже «До завершення», виконайте «Завершити кампанію» для обох кампаній із будь-якого з двох підключених рахунків. Інтерфейс має показати «Успішна» та «Неуспішна». Підтвердьте етап і збережіть два хеші.

## 9. Забрати виплату та нагороду

На акаунті автора відкрийте успішну кампанію й натисніть «Забрати кошти». Після підтвердження її стан зміниться на «Виплачено». Підтвердьте цю транзакцію для звіту. Після перевірки перемкніться на вкладника й натисніть «Отримати CFW» у тій самій кампанії. Підтвердьте появу ненульового балансу CFW та зафіксуйте другий хеш.

## 10. Повернути внесок невдалої кампанії

На акаунті вкладника у невдалій кампанії натисніть «Повернути внесок» і підтвердьте транзакцію. Перевірте нуль у полі «Ваш внесок» та запис про повернення. Переконайтеся, що кнопки повторного отримання винагороди й повернення недоступні після успішних квитанцій. Підтвердьте етап і збережіть хеш повернення.

## 11. Додати фактичні докази

Потрібні `deployments/11155111.json`, `runtime/sepolia-verification.json` і публічні хеші транзакцій двох кампаній. Записуйте номер блока, статус і gasUsed за фактичними квитанціями Sepolia. Для знімків використовуйте вкладку **Contract → Code** на трьох підтверджених адресах, стани обох кампаній, вкладку історії, і за потреби діалог MetaMask без секретів. У звіті вкажіть дату перевірки та які кадри отримано через офіційне розширення.
