# Таблиця відповідності методичці

| Вимога | Доказ | Стан |
| --- | --- | --- |
| Ролі, 6–10 сценаріїв, діаграма станів | `design.md`, `states.mmd`: 3 ролі, 9 сценаріїв | Виконано |
| Три контракти та взаємодія через інтерфейси, ERC-20 | `src/`, `architecture.mmd`, 5 квитанцій Anvil | Виконано |
| struct, mapping, пагінація | `Crowdfunding.sol`, `testPagesRespectLimitOffsetAndEmptyTail` | Виконано |
| Умови за дедлайном та ціллю, pull payments, ізоляція | `contracts.md`, `testDeadlineBoundaryAndEarlyFinalize`, `testIsolationSurvivesRevocationOfCreator`, інваріанти | Виконано |
| Події, custom errors, NatSpec, пауза | `src/`, `testPauseBlocksCriticalOperationsAndFinalizationContinues`, `testRoleChangesEmitAndApply` | Виконано |
| Вразлива версія, контракт-атакувальник і порівняльна атака | Відкладено за прямою вказівкою. Захисний тест `testGuardedRefundRejectsNestedEntryWithoutChangingBalances` виконано | Відкладено |
| 25+ тестів, час, помилки, повторні виплати і повернення | 44 Foundry, `forge-tests.log` | Виконано |
| ≥90% рядків і гілок | 107/107 рядків, 28/28 гілок production. `coverage.log`, `coverage.lcov` | Виконано |
| Slither з трактуванням кожного зауваження | 5 у головному контракті, 0 у двох інших. `verification.md` і звіти Slither | Виконано |
| Газовий звіт і дві оптимізації до/після | `gas-report.log`, `gas-before.log`, `gas-after.log`, `verification.md` | Виконано |
| Локальний скрипт, розгортання, адреси та квитанції | `scripts/Deploy.ps1`, `script/Deploy.s.sol`, `anvil-deployment.json`, `anvil-campaign-receipts.json` | Виконано |
| Sepolia, адреси та Etherscan verification | Скрипт підготовлено. Потрібні RPC, профінансований тестовий підписувач і ключ Etherscan | Очікує даних |
| MetaMask, перевірка мережі, транзакції, помилки, оновлення за подіями | `web/src/`, зібрано Vite. Наскрізний прогін з EIP-1193 і реальним Anvil | Реалізовано й перевірено через тестовий адаптер |
| Повна демонстрація від імені двох акаунтів | Два акаунти Anvil у браузері, успіх та невдача. Ручна перевірка з офіційним розширенням MetaMask ще можлива | Локально підтверджено |
| README, .env.example, ключі поза Git | `README.md`, `.env.example`, `.gitignore` | Виконано |
| Додаткове: фазинг та інваріанти | 512 fuzz-запусків, 3 інваріанти по 128 × 48 викликів, змодельований примусовий ETH | Виконано |
| Додаткове: власний індексатор та історія | `indexer/`, 3 тести, жива реорганізація, знімки історії | Виконано |
| Рисунки, журнали, фрагменти з номерами рядків, алгоритм відтворення | Архів матеріалів і окремий ZIP скриншотів | Виконано |
| Публічне посилання на проєкт | Локальний Git-коміт, зовнішня публікація за підтвердженням | Очікує підтвердження |
