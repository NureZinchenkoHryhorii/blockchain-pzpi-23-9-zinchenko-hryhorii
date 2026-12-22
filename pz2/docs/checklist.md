# Підсумковий аудит ПЗ № 2

CrowdFund, сценарій A «Краудфандинг із поверненням коштів». Зінченко Григорій Євгенович, ПЗПІ-23-9. Аудит проведено 22 грудня 2026 року за розділами «Хід роботи», «Що обов'язково має бути зроблено», «Додаткові завдання» та «Вимоги до звіту» методички «ПЗ 2 - Смарт-контракти та dApp.docx». SHA-256 документа `fd5411f4d6dc659384f4fdf64039d37ec3848d4943da41734a4b812db909e0d3`.

**PASS** — доказ достатній. **PARTIAL** — потрібна частина доказів або оформлення. **FAIL** — обов’язковий результат відсутній. Шляхи `src/`, `test/`, `web/`, `script/` і `scripts/` відповідають каталогу `pz2/`. Шляхи `logs/`, `diagrams/` і `screenshots/` відповідають архіву матеріалів. Номери PNG відповідають архіву скриншотів.

## Проєктування та контракти

| № | Вимога методички | Статус | Доказ |
| --- | --- | --- | --- |
| 1 | Обраний сценарій і вимоги до системи | PASS | Сценарій A погоджено за інформацією студента. `docs/design.md`, розділ «Вимоги» |
| 2 | Щонайменше три ролі та 6–10 користувацьких сценаріїв | PASS | Три ролі та дев’ять сценаріїв у `docs/design.md`. `testConfigurationAndRoles`, `testNonAdminCannotRegisterCreator` |
| 3 | Діаграма станів головного контракту | PASS | `diagrams/states.mmd`, `diagrams/states.png`, `testDeadlineBoundaryAndEarlyFinalize` |
| 4 | Три контракти, виклики через інтерфейси й стандарт ERC-20 або ERC-721 | PASS | `src/Crowdfunding.sol`, `src/CreatorRegistry.sol`, `src/RewardToken.sol`, `src/interfaces/`. `diagrams/architecture.mmd`. Події `RewardClaimed` і ERC-20 `Transfer` у блоці 12392355 |
| 5 | OpenZeppelin для токена, ролей і паузи | PASS | Імпорти ERC20, AccessControl і Pausable у `src/`. OpenZeppelin 5.4.0 у `package-lock.json` |
| 6 | Структуровані дані `struct` і `mapping` | PASS | `Campaign`, `Contribution`, `campaigns`, `contributions` у `src/Crowdfunding.sol`. `testCreateStoresFieldsAndEmits`, `testContributeAggregatesPerAccountAndEmits` |
| 7 | Читання записів порціями | PASS | `getCampaignPage`, `MAX_PAGE`, `testPagesRespectLimitOffsetAndEmptyTail` |
| 8 | Приймання коштів і індивідуальні виплати за запитом | PASS | `contribute`, `withdraw`, `refund`. Виплата і повернення у блоках 12392349 та 12392353, PNG 13–14 |
| 9 | Без необмежених циклів у функціях зміни стану | PASS | `src/Crowdfunding.sol`. Цикл читання в `getCampaignPage` обмежено `MAX_PAGE`, виплати виконуються окремими викликами |
| 10 | Дедлайн та поріг суми | PASS | `finalize`, `testDeadlineBoundaryAndEarlyFinalize`, `testPermissionlessFinalizeAfterDeadlineEmits`. Кампанії №1 і №2 завершено в Sepolia |
| 11 | Події змін стану, custom errors і NatSpec | PASS | `src/`, таблиця `docs/contracts.md`, `testRoleChangesEmitAndApply`, `testWithdrawPaysCreatorOnceAndEmits`, `logs/sepolia/sepolia-metamask-receipts.json` |
| 12 | Аварійна пауза критичних функцій | PASS | `pause`, `unpause`, `PAUSER_ROLE`. `testPauseBlocksCriticalOperationsAndFinalizationContinues`, `testUnauthorizedCannotPauseOrResume` |
| 13 | Впорядкування перевірок, змін стану та зовнішніх викликів, ізоляція коштів | PASS | `withdraw`, `refund`, `claimReward`, `_sendEth`. `testIsolationSurvivesRevocationOfCreator`, `testRefundFailureRollsBackAndDoesNotBlockAnotherContributor`, `Accounting.invariant.t.sol` |

## Безпека, тести, газ і розгортання

| № | Вимога методички | Статус | Доказ |
| --- | --- | --- | --- |
| 14 | Навмисно вразлива функція, контракт-атакувальник і успішна демонстрація | FAIL | Відкладено за прямою вказівкою студента. Результату успішної демонстрації немає |
| 15 | Відбита атака у правильній версії та контроль балансу | PARTIAL | Захисний `testGuardedRefundRejectsNestedEntryWithoutChangingBalances`, `logs/refund-guard.log`. Перевірено відмову вкладеного виклику і незмінність коштів. Порівняльний прогін двох версій відсутній |
| 16 | Щонайменше 25 автоматичних тестів | PASS | `logs/final-forge-tests.log`: 44 успішні, 0 невдалих, 0 пропущених. Окремо 3 тести індексатора |
| 17 | Покриття рядків та гілок ≥90% | PASS | `logs/final-coverage.log`, `logs/coverage.lcov`: 107/107 рядків, 28/28 гілок виробничих контрактів |
| 18 | Керування часом, граничні значення, випадки відмови та події | PASS | `test/Crowdfunding.t.sol`: `vm.warp` до дедлайну, в момент і після нього, `expectRevert` для нульових сум, меж, доступу, паузи, статусів, невдалої та повторної виплати. `expectEmit` для власних подій, паузи й ролей |
| 19 | Slither з розбором кожного зауваження | PASS | `logs/final-slither/`: 5 зауважень для Crowdfunding, 0 для CreatorRegistry та RewardToken. П’ять пояснень у `docs/verification.md`, розділ «Slither» |
| 20 | Газовий звіт по функціях | PASS | `logs/gas-report.log`, `docs/gas-functions.md`. Газ Sepolia зафіксовано окремо в `logs/sepolia/sepolia-metamask-transactions.csv` |
| 21 | Дві виміряні оптимізації з таблицею «до і після» | PASS | `logs/gas-before.log`, `logs/gas-after.log`, `gas-comparison.csv`. Створення кампанії −43 950 gas (23,83%), перша видача CFW −19 139 gas (17,54%) |
| 22 | Параметризований скрипт без ключа в коді | PASS | `script/Deploy.s.sol`, `scripts/Deploy.ps1`, `.env.example`, `docs/sepolia-runbook.md`. Тестове підписання виконано локально через keystore |
| 23 | Локальне розгортання та сценарій | PASS | `logs/anvil-deployment.json`, `logs/anvil-campaign-receipts.json`, `logs/anvil-integration.log`. П’ять квитанцій розгортання й дев’ять операцій інтерфейсу |
| 24 | Розгортання в Sepolia та верифікація вихідного коду | PASS | `logs/sepolia/sepolia-stage3-receipts.md`, `sepolia-verification.json` і `sourcify-verification.json` у тому самому каталозі. Три адреси з посиланнями на Code Etherscan, сім квитанцій розгортання та налаштування |

## Вебзастосунок і додаткові завдання

| № | Вимога методички | Статус | Доказ |
| --- | --- | --- | --- |
| 25 | Підключення MetaMask і перевірка мережі | PASS | `web/src/main.tsx`, `web/src/chain.ts`. PNG 12 і 15 з двома адресами та офіційним розширенням у Sepolia |
| 26 | Читання стану, транзакції, статуси та оновлення за подіями | PASS | `web/src/main.tsx`, `logs/final-frontend-build.log`. PNG 11–18 і `logs/sepolia/sepolia-metamask-indexer.json` відображають підтвердження, зміни стану, баланс CFW та оновлену історію |
| 27 | Зрозумілі повідомлення про відмову | PASS | Браузерний тест на Anvil отримав від контракту `ZeroContribution` і показав «Введіть суму внеску більше нуля.». PNG 22, `logs/anvil-dapp-error.json`, `logs/anvil-dapp-error-run.log`. Відхилена операція не змінила блок, nonce або внесок |
| 28 | Повний сценарій від двох різних акаунтів | PASS | `logs/sepolia/sepolia-metamask-receipts.md`, PNG 11–18. №1 не досягла цілі й повернула вкладнику 0,00005 ETH. №2 досягла цілі, виплатила автору 0,00005 ETH і нарахувала вкладнику 0,00005 CFW |
| 29 | README, `.env.example` та відсутність секретів у Git | PASS | `project-README.md`, `.env.example`, `pz2/.gitignore`, `logs/final-security-audit.log`. Ключ застосовували лише в сеансі PowerShell |
| 30 | Додаткове завдання 1: Foundry-фазинг і інваріанти | PASS | `testFuzzTwoCampaignsConserveIndependentEscrow`, три інваріанти `test/Accounting.invariant.t.sol`. 512 fuzz-наборів, по 128 послідовностей глибиною 48 на інваріант. `vm.deal` моделює примусове надходження ETH |
| 31 | Додаткове завдання 2: RPC-індексатор і історія в dApp | PASS | `indexer/`, `logs/final-indexer-tests.log`, `logs/indexer-reorg.json`, `logs/sepolia/sepolia-metamask-indexer.json`. Дедуплікація, відновлення позиції після перезапуску й обробка реорганізації. Пагіновану історію Sepolia показано на PNG 16–18 |

Методичка вимагає будь-які два додаткові завдання. Обрано пункти 30 і 31.

## Матеріали для українськомовного звіту

| № | Вимога методички | Статус | Доказ |
| --- | --- | --- | --- |
| 32 | Титульний аркуш і мета роботи | PARTIAL | `report-notes.md` містить реквізити й мету. Титульний аркуш належить оформити у фінальному звіті |
| 33 | Сценарій, ролі та користувацькі сценарії | PASS | `docs/design.md`, `report-notes.md` |
| 34 | Схема контрактів і діаграма станів | PASS | `diagrams/architecture.mmd`, `diagrams/architecture.png`, `diagrams/states.mmd`, `diagrams/states.png` |
| 35 | Таблиця функцій з правами, змінами, подіями й помилками | PASS | `docs/contracts.md` |
| 36 | Фрагменти ключового коду з поясненнями | PASS | `code-excerpts.md` з іменами, Git-шляхами та номерами рядків |
| 37 | Опис вразливої версії, перебіг атаки та виправлення | PARTIAL | `docs/verification.md` описує виправлення й підтвердження захисту production-коду. Вразлива версія та перебіг успішної атаки відсутні |
| 38 | Таблиці газу по функціях та оптимізацій | PASS | `docs/gas-functions.md`, `docs/verification.md`, `gas-comparison.csv` і `diagrams/gas-comparison.png` |
| 39 | Кадри Foundry, покриття і Slither | PASS | PNG 06–08 та відповідні повні журнали |
| 40 | Кадри контрактів в оглядачі блоків | PASS | Кадри 19–21 показують вкладки Code з «Source Code Verified» і «Exact Match» для CreatorRegistry, RewardToken та Crowdfunding. PNG 10 і `logs/sepolia/sepolia-verification.json` підтверджують той самий результат |
| 41 | Кадри всіх кроків сценарію в інтерфейсі | PARTIAL | PNG 11–18 підтверджують завершення, виплату, повернення, CFW і історію створення та внесків. Окремих кадрів форми створення і підтвердження внеску в MetaMask немає |
| 42 | Заповнена таблиця самоперевірки | PASS | Цей документ |
| 43 | Висновки з конкретними числами | PASS | `report-notes.md` та `logs/sepolia/sepolia-metamask-receipts.md` |
| 44 | Відкрите посилання на GitHub або Google Диск | FAIL | Локальний коміт `38a4764` і локальні ZIP існують. Публікація очікує дозволу студента |
| 45 | Зазначено сторонній код та використання ШІ | PASS | `project-README.md`, `report-notes.md`, `logs/tool-versions.log`: OpenZeppelin, інші залежності та OpenAI Codex |
| 46 | Нумерація рисунків і таблиць та згадки в тексті | PARTIAL | `screenshots.md`, README архіву скриншотів і `report-notes.md` містять підписи, номери кадрів та запропоновані посилання. Наскрізну нумерацію слід застосувати під час верстки DOCX |

Відео тривалістю 5–10 хвилин потрібне за умови, що студент не може взяти участь в онлайн-захисті. Формат захисту ще не підтверджено.

Кампанія №0 залишалась активною у блоці 12392428 та тримала 0,0001 Sepolia ETH до дедлайну 23 грудня 2026 року о 21:28 UTC. Дві обов’язкові гілки продемонстровано на кампаніях №1 і №2. Для цього аудиту збирання доказів у Sepolia виконано на читання.
