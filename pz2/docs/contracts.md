# Контракти, стани та API

## Взаємодія

Три виробничі контракти — `CreatorRegistry`, `Crowdfunding`, `RewardToken`. Створення кампанії викликає `ICreatorRegistry.isCreator`. Функція видачі винагороди після запису локального прапорця викликає `IRewardToken.mint`. Контракти ролей і паузи та реалізацію ERC-20 надає OpenZeppelin. [OpenZeppelin AccessControl](https://docs.openzeppelin.com/contracts/5.x/access-control), [OpenZeppelin Utils](https://docs.openzeppelin.com/contracts/5.x/api/utils)

## Стани

| Стан | Як виникає | Допустимі зміни |
| --- | --- | --- |
| Активна | Успішний виклик `createCampaign` | Внески за `timestamp < deadline`, завершення за `timestamp >= deadline` |
| Успішна | При завершенні `raised >= goal` | Автор забирає ETH, вкладники забирають CFW |
| Неуспішна | При завершенні `raised < goal` | Вкладники забирають власні ETH |
| Виплачено | Успішна одноразова виплата автору | Вкладники можуть отримувати ще не видані CFW |

Зібране `raised` відображає історичну суму. Окремі вкладені `mapping` зберігають внесок і прапорець винагороди кожної адреси в межах кампанії. Повернення зануляє внесок. `totalEscrow` відображає суму неоплачених зобов’язань. ETH, який потрапив до контракту поза функцією внеску, не збільшує зобов’язань і не може бути забраний через функції кампанії.

## Функції та права

| Контракт і функція | Виконавець | Зміна і подія | Типові помилки |
| --- | --- | --- | --- |
| `CreatorRegistry.setCreator(account, enabled)` | Адміністратор | Надає або відкликає роль автора. `RoleGranted` або `RoleRevoked` при зміні | `ZeroAccount`, `AccessControlUnauthorizedAccount` |
| `CreatorRegistry.isCreator(account)` | Усі | Читання ролі | — |
| `RewardToken.mint(recipient, amount)` | `MINTER_ROLE`, який скрипт призначає `Crowdfunding` | Збільшує випуск і баланс, `Transfer` від нульової адреси | `ZeroReward`, `AccessControlUnauthorizedAccount`, `ERC20InvalidReceiver` |
| `Crowdfunding.createCampaign(title, description, goal, deadline)` | Зареєстрований автор | Створює активний запис. `CampaignCreated` | `NotCreator`, `InvalidText`, `InvalidGoal`, `InvalidDeadline`, `EnforcedPause` |
| `contribute(id)` | Усі до дедлайну | Додає ETH до внеску, `raised` і `totalEscrow`. `Contributed` | `UnknownCampaign`, `WrongStatus`, `DeadlineReached`, `ZeroContribution`, `ContributionTooLarge`, `EnforcedPause` |
| `finalize(id)` | Усі від дедлайну | Фіксує успіх або невдачу. `CampaignFinalized` | `UnknownCampaign`, `WrongStatus`, `DeadlinePending` |
| `withdraw(id)` | Автор успішної кампанії | Ставить `Paid`, зменшує зобов’язання, виплачує ETH. `FundsWithdrawn` | `UnknownCampaign`, `NotCampaignOwner`, `WrongStatus`, `TransferFailed`, `EnforcedPause`, `ReentrancyGuardReentrantCall` |
| `refund(id)` | Вкладник невдалої кампанії | Зануляє внесок, зменшує зобов’язання, повертає ETH. `RefundClaimed` | `UnknownCampaign`, `WrongStatus`, `NothingToClaim`, `TransferFailed`, `EnforcedPause`, `ReentrancyGuardReentrantCall` |
| `claimReward(id)` | Вкладник успішної або виплаченої кампанії | Позначає одноразову видачу CFW. `RewardClaimed` і ERC-20 `Transfer` | `UnknownCampaign`, `WrongStatus`, `NothingToClaim`, `RewardAlreadyClaimed`, `EnforcedPause`, `ReentrancyGuardReentrantCall` |
| `pause()`, `unpause()` | `PAUSER_ROLE` | Керує паузою. `Paused`, `Unpaused` | `AccessControlUnauthorizedAccount`, `EnforcedPause`, `ExpectedPause` |
| `getCampaign(id)`, `contributionOf(id, account)` | Усі | Читання кампанії або внеску | `UnknownCampaign` |
| `getCampaignPage(offset, limit)` | Усі | Читання до 50 послідовних записів та загальної кількості | `InvalidPage` |
| `campaignCount`, `totalEscrow`, `registry`, `rewardToken`, `paused`, константи ролей | Усі | Читання | — |
| Успадковані `grantRole`, `revokeRole`, `renounceRole` | Адміністратор ролі або сам її носій для відмови | `RoleGranted`, `RoleRevoked` | Помилки доступу AccessControl |
| Успадковані `hasRole`, `getRoleAdmin`, `supportsInterface` | Усі | Читання | — |
| ERC-20 `transfer`, `approve`, `transferFrom` | Власник токенів або уповноважена адреса | ERC-20 `Transfer` або `Approval` | Стандартні помилки ERC-20 |
| ERC-20 `balanceOf`, `allowance`, `totalSupply`, `name`, `symbol`, `decimals` | Усі | Читання | — |

Пауза застосовується до входів, що переміщують ETH, створюють кампанії або видають нагороду. Виклики стану і завершення працюють паралельно з паузою. Перед вихідним переказом `withdraw` і `refund` фіксують зміну стану. Якщо одержувач відхилив ETH, уся транзакція відкочується. Видача CFW чинна за будь-якого порядку отримання успішної ETH-виплати та винагороди.

## Індексатор

`GET /api/config` віддає публічні адреси, `GET /api/status` — стан індексації. `GET /api/history?limit=8&offset=0` повертає події від нових до старих. Опційні параметри `campaign` і `account` фільтрують відповіді.

Сервіс обробляє відрізки блоків. Ідентифікатор події складається з chain ID, хешу блока, tx hash та log index. Сервіс звіряє хеш останнього блока кожного відрізка. При розбіжності рухається назад до спільного checkpoint, вилучає некоректні події й читає RPC повторно. Стан записується через тимчасовий файл із атомарною заміною. При перезапуску з файла відновлюються події та позиція. Для Sepolia за замовчуванням підтвердження становить 6 блоків, для Anvil — 0. Цей малий сервіс розраховано на один процес зі спільним файлом стану й на навчальні обсяги історії.
