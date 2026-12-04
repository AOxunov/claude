# Бонусные карты — API в platon и cron

> Сгенерировано `tools/gen_docs.py` из копии сервера (microservice — ms_doc, platon — pl_doc). Руками не править — пересобрать после миграции. Обзор и навигация — [00-Документация](00-Документация.md).

Адрес на сервере — `https://easy-trip.com/endpoint/api/` + путь. Подстановки platon в SQL стадий: `$user.id` — пользователь из токена; `#имя` — параметр запроса (GET — в строке запроса, POST/PUT — в теле JSON; `#body.payment_id` — поле `payment_id` внутри `body`); `:стадия.поле` — результат прошлой стадии. Ответ — стадия `_body`. «Транзакция» — `has_transaction`: все стадии в одной транзакции.

| Метод | Путь | Доступ | Транзакция | Функция | Файл |
|---|---|---|---|---|---|
| GET | `v1/ti/bonus/card-history` | bearer |  | [`ti_bonus_app_card_history`](02-Функции.md#ti_bonus_app_card_history) | P03 |
| GET | `v1/ti/bonus/card-types` | bearer |  | [`ti_bonus_app_card_types`](02-Функции.md#ti_bonus_app_card_types) | P03 |
| POST | `v1/ti/bonus/card/buy` | bearer | да | [`ti_bonus_app_card_buy`](02-Функции.md#ti_bonus_app_card_buy) | P04 |
| GET | `v1/ti/bonus/discount` | bearer |  | [`ti_bonus_app_discount`](02-Функции.md#ti_bonus_app_discount) | P03 |
| POST | `v1/ti/bonus/discount/apply` | bearer | да | [`ti_bonus_app_discount_apply`](02-Функции.md#ti_bonus_app_discount_apply) | P03 |
| GET | `v1/ti/bonus/draws` | bearer |  | [`ti_bonus_app_draws`](02-Функции.md#ti_bonus_app_draws) | P03 |
| GET | `v1/ti/bonus/my-cards` | bearer | да | [`ti_bonus_app_my_cards`](02-Функции.md#ti_bonus_app_my_cards) | P03 |
| POST | `v1/ti/real-pay/auth/sdk` | bearer |  | — | P04 |
| PUT | `v1/ti/real-pay/callback/cancel` | basic | да | [`ti_bonus_rp_cancel`](02-Функции.md#ti_bonus_rp_cancel) | P04 |
| GET | `v1/ti/real-pay/callback/check-status` | basic |  | [`ti_bonus_rp_check_status`](02-Функции.md#ti_bonus_rp_check_status) | P04 |
| POST | `v1/ti/real-pay/callback/info` | basic |  | [`ti_bonus_rp_info`](02-Функции.md#ti_bonus_rp_info) | P04 |
| POST | `v1/ti/real-pay/callback/payment` | basic | да | [`ti_bonus_rp_payment`](02-Функции.md#ti_bonus_rp_payment) | P04 |
| GET | `v1/ti/real-pay/callback/reconciliation` | basic |  | [`ti_bonus_rp_reconciliation`](02-Функции.md#ti_bonus_rp_reconciliation) | P04 |
| POST | `v1/ti/bonus/draws/daily` | basic | да | [`ti_bonus_draw_daily_next`](02-Функции.md#ti_bonus_draw_daily_next), [`ti_bonus_draw_daily_finish`](02-Функции.md#ti_bonus_draw_daily_finish) | P02 |
| POST | `v1/ti/bonus/sync` | basic | да | [`ti_bonus_sync`](02-Функции.md#ti_bonus_sync) | P01 |
| POST | `v1/ti/currency/load` | basic | да | [`ti_currency_rates_load_cbu`](02-Функции.md#ti_currency_rates_load_cbu) | P01 |
| GET | `v1/ti/bonus/admin/draw` | bearer |  | [`ti_bonus_admin_draw`](02-Функции.md#ti_bonus_admin_draw) | P02 |
| POST | `v1/ti/bonus/admin/draw/cancel` | bearer | да | [`ti_bonus_admin_draw_cancel`](02-Функции.md#ti_bonus_admin_draw_cancel) | P02 |
| POST | `v1/ti/bonus/admin/draw/create` | bearer | да | [`ti_bonus_admin_draw_create`](02-Функции.md#ti_bonus_admin_draw_create) | P02 |
| POST | `v1/ti/bonus/admin/draw/prizes` | bearer | да | [`ti_bonus_admin_draw_prizes`](02-Функции.md#ti_bonus_admin_draw_prizes) | P02 |
| POST | `v1/ti/bonus/admin/draw/run` | bearer | да | [`ti_bonus_admin_draw_prepare`](02-Функции.md#ti_bonus_admin_draw_prepare), [`ti_bonus_admin_draw_finish`](02-Функции.md#ti_bonus_admin_draw_finish), [`ti_bonus_admin_draw`](02-Функции.md#ti_bonus_admin_draw) | P02 |
| GET | `v1/ti/bonus/admin/draws` | bearer |  | [`ti_bonus_admin_draws`](02-Функции.md#ti_bonus_admin_draws) | P02 |
| GET | `v1/ti/bonus/admin/errors` | bearer |  | [`ti_bonus_admin_errors`](02-Функции.md#ti_bonus_admin_errors) | P02 |
| GET | `v1/ti/bonus/admin/fund` | bearer |  | [`ti_bonus_admin_fund`](02-Функции.md#ti_bonus_admin_fund) | P02 |
| POST | `v1/ti/bonus/admin/fund/adjust` | bearer | да | [`ti_bonus_admin_fund_adjust`](02-Функции.md#ti_bonus_admin_fund_adjust) | P02 |
| GET | `v1/ti/bonus/admin/fund/ledger` | bearer |  | [`ti_bonus_admin_fund_ledger`](02-Функции.md#ti_bonus_admin_fund_ledger) | P02 |
| GET | `v1/ti/bonus/admin/health` | bearer |  | [`ti_bonus_admin_health`](02-Функции.md#ti_bonus_admin_health) | P02 |
| GET | `v1/ti/bonus/admin/me` | bearer |  | [`ti_bonus_is_admin`](02-Функции.md#ti_bonus_is_admin) | P02 |
| POST | `v1/ti/bonus/admin/winner/paid` | bearer | да | [`ti_bonus_admin_winner_paid`](02-Функции.md#ti_bonus_admin_winner_paid) | P02 |
| GET | `v1/ti/bonus/admin/winners` | bearer |  | [`ti_bonus_admin_winners`](02-Функции.md#ti_bonus_admin_winners) | P02 |

## Приложение

Токен пользователя (`bearer`), `$user.id` — из него.

### GET v1/ti/bonus/card-history

Движения по моим картам.

- **Доступ:** `bearer`. id `-143`, файл `P03`.
- **Параметры:** `card_id` (text) — одна карта, необязательно; `page` (text) — страница, с 1; `size` (text) — размер страницы; `locale` (varchar) — язык ответа: uz, ru, en.
- **Функции:** [`ti_bonus_app_card_history`](02-Функции.md#ti_bonus_app_card_history)
- **Ответ (`data`):** JSON, который вернула функция.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `history` | sql_select |  | `ti_bonus_app_card_history` |
| 20 | `_body` | js_eval_handler |  | разбор JSON прошлой стадии |

### GET v1/ti/bonus/card-types

Типы карт и цена в сумах.

- **Доступ:** `bearer`. id `-141`, файл `P03`.
- **Параметры:** `locale` (varchar) — язык ответа: uz, ru, en.
- **Функции:** [`ti_bonus_app_card_types`](02-Функции.md#ti_bonus_app_card_types)
- **Ответ (`data`):** массив строк.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_app_card_types` |

### POST v1/ti/bonus/card/buy

Заказ карты — платёж на кассу Realsoft в тийинах и карта `PENDING`.

- **Доступ:** `bearer`, в транзакции. id `-147`, файл `P04`.
- **Параметры:** `code` (text) — тип карты: X2, X5, X10; `referrer_id` (text) — кто привёл: id пользователя, необязательно.
- **Функции:** [`ti_bonus_app_card_buy`](02-Функции.md#ti_bonus_app_card_buy)
- **Ответ (`data`):** объект — одна строка.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_app_card_buy` |

### GET v1/ti/bonus/discount

Какая будет скидка в этом объекте, ничего не резервирует (`place_id`, amount — тийины).

- **Доступ:** `bearer`. id `-145`, файл `P03`.
- **Параметры:** `place_id` (text) — объект: `places.id`; `amount` (text) — сумма, тийины.
- **Функции:** [`ti_bonus_app_discount`](02-Функции.md#ti_bonus_app_discount)
- **Ответ (`data`):** объект — одна строка.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_app_discount` |

### POST v1/ti/bonus/discount/apply

Применить скидку к своему новому платежу — после payment/create, до RealPay.

- **Доступ:** `bearer`, в транзакции. id `-146`, файл `P03`.
- **Параметры:** `payment_id` (text) — платёж: `realpay_transaction.id`.
- **Функции:** [`ti_bonus_app_discount_apply`](02-Функции.md#ti_bonus_app_discount_apply)
- **Ответ (`data`):** объект — одна строка.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_app_discount_apply` |

### GET v1/ti/bonus/draws

Проведённые розыгрыши.

- **Доступ:** `bearer`. id `-144`, файл `P03`.
- **Параметры:** `id` (text) — id розыгрыша; `audience` (varchar) — TOURIST или OBJECT; `kind` (varchar) — DAILY или PERIOD; `winners` (text) — `true` — только с победителями; `page` (text) — страница, с 1; `size` (text) — размер страницы; `locale` (varchar) — язык ответа: uz, ru, en.
- **Функции:** [`ti_bonus_app_draws`](02-Функции.md#ti_bonus_app_draws)
- **Ответ (`data`):** JSON, который вернула функция.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `draws` | sql_select |  | `ti_bonus_app_draws` |
| 20 | `_body` | js_eval_handler |  | разбор JSON прошлой стадии |

### GET v1/ti/bonus/my-cards

Мои карты и остатки.

- **Доступ:** `bearer`, в транзакции. id `-142`, файл `P03`.
- **Параметры:** `locale` (varchar) — язык ответа: uz, ru, en.
- **Функции:** [`ti_bonus_app_my_cards`](02-Функции.md#ti_bonus_app_my_cards)
- **Ответ (`data`):** JSON, который вернула функция.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `cards` | sql_select |  | `ti_bonus_app_my_cards` |
| 20 | `_body` | js_eval_handler |  | разбор JSON прошлой стадии |

### POST v1/ti/real-pay/auth/sdk

Токен RealPay SDK для оплаты карты на кассе Realsoft — EasyTrip_admin3 из `v1/real-pay/token` (свой вход Realsoft), ответ как у `v1/real-pay/auth/sdk`.

- **Доступ:** `bearer`. id `-148`, файл `P04`.
- **Ответ (`data`):** результат JS-стадии `_body`.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | js_eval_handler |  | JS (ниже) |

Стадия 10 `_body`:

```js
const userBearer = userActions.loadToken();
const res = http.post('https://easy-trip.com/endpoint/api/v1/real-pay/token', {}, {"Authorization": "Bearer " + userBearer});
let token = null;
if (res && res["data"]) {
    token = res["data"]["EasyTrip_admin3"];
}
if (!token) {
    throws.responseException('BAD_REQUEST', 'Realsoft kassasi uchun RealPay tokeni olinmadi');
}
return token;
```

## Callback-и RealPay кассы Realsoft

Вызывает RealPay (`basic` — пользователь платформы, как у боевых callback-ов).

### PUT v1/ti/real-pay/callback/cancel

Callback RealPay cancel кассы Realsoft — возврат, если средствами карты не пользовались.

- **Доступ:** `basic`, в транзакции. id `-152`, файл `P04`.
- **Параметры:** `transaction_id` (text) — id транзакции RealPay.
- **Функции:** [`ti_bonus_rp_cancel`](02-Функции.md#ti_bonus_rp_cancel)
- **Ответ (`data`):** JSON, который вернула функция.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `res` | sql_select |  | `ti_bonus_rp_cancel` |
| 20 | `_body` | js_eval_handler |  | разбор JSON прошлой стадии |

### GET v1/ti/real-pay/callback/check-status

Callback RealPay check-status кассы Realsoft.

- **Доступ:** `basic`. id `-151`, файл `P04`.
- **Параметры:** `transaction_id` (text) — id транзакции RealPay.
- **Функции:** [`ti_bonus_rp_check_status`](02-Функции.md#ti_bonus_rp_check_status)
- **Ответ (`data`):** JSON, который вернула функция.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `res` | sql_select |  | `ti_bonus_rp_check_status` |
| 20 | `_body` | js_eval_handler |  | разбор JSON прошлой стадии |

### POST v1/ti/real-pay/callback/info

Callback RealPay info кассы Realsoft — можно ли оплатить заказ карты.

- **Доступ:** `basic`. id `-149`, файл `P04`.
- **Параметры:** `body.payment_id` (text) — наш `payment_id` из реквизитов кассы; `kassa_id` (text) — касса RealPay; `amount` (text) — сумма, тийины.
- **Функции:** [`ti_bonus_rp_info`](02-Функции.md#ti_bonus_rp_info)
- **Ответ (`data`):** JSON, который вернула функция.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `res` | sql_select |  | `ti_bonus_rp_info` |
| 20 | `_body` | js_eval_handler |  | разбор JSON прошлой стадии |

### POST v1/ti/real-pay/callback/payment

Callback RealPay payment кассы Realsoft — `IN_PROGRESS`, `SUCCESS` (карта активна), `ERROR`.

- **Доступ:** `basic`, в транзакции. id `-150`, файл `P04`.
- **Параметры:** `transaction_id` (text) — id транзакции RealPay; `time` (text) — время RealPay: 2026-12-02 12:00:00; `kassa_id` (text) — касса RealPay; `amount` (text) — сумма, тийины; `status` (text) — IN_PROGRESS, SUCCESS или ERROR; `description` (text) — текст RealPay; `payment_type` (text) — способ оплаты RealPay; `body.payment_id` (text) — наш `payment_id` из реквизитов кассы.
- **Функции:** [`ti_bonus_rp_payment`](02-Функции.md#ti_bonus_rp_payment)
- **Ответ (`data`):** JSON, который вернула функция.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `res` | sql_select |  | `ti_bonus_rp_payment` |
| 20 | `_body` | js_eval_handler |  | разбор JSON прошлой стадии |

### GET v1/ti/real-pay/callback/reconciliation

Callback RealPay reconciliation кассы Realsoft — платежи за карты за период.

- **Доступ:** `basic`. id `-153`, файл `P04`.
- **Параметры:** `from_date` (text) — начало периода; `to_date` (text) — конец периода.
- **Функции:** [`ti_bonus_rp_reconciliation`](02-Функции.md#ti_bonus_rp_reconciliation)
- **Ответ (`data`):** JSON, который вернула функция.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `res` | sql_select |  | `ti_bonus_rp_reconciliation` |
| 20 | `_body` | js_eval_handler |  | разбор JSON прошлой стадии |

## Cron

Вызывают задачи cron платформы (`basic`).

### POST v1/ti/bonus/draws/daily

Ежедневные розыгрыши — создать сегодняшние, провести закончившийся через random.org. Вызывает cron TiBonusDrawsDaily.

- **Доступ:** `basic`, в транзакции. id `-126`, файл `P02`.
- **Функции:** [`ti_bonus_draw_daily_next`](02-Функции.md#ti_bonus_draw_daily_next), [`ti_bonus_draw_daily_finish`](02-Функции.md#ti_bonus_draw_daily_finish)
- **Cron:** `TiBonusDrawsDaily` (id -4) — каждые 10 минут, выключена
- **Cron:** `TiBonusDrawsDaily` (id 4) — каждые 10 минут, включена
- **Ответ (`data`):** объект — одна строка.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `prep` | sql_select |  | `ti_bonus_draw_daily_next` |
| 20 | `random` | http_request_handler | `:prep.need_random` | POST https://api.random.org/json-rpc/4/invoke |
| 30 | `run` | sql_select | `:prep.need_random` | `ti_bonus_draw_daily_finish` |
| 40 | `run_empty` | sql_select | `:prep.need_empty` | `ti_bonus_draw_daily_finish` |
| 50 | `_body` | sql_select |  | SQL (ниже) |

Стадия 20 `random` — тело запроса (`:prep.*` подставляет platon):

```json
{"jsonrpc": "2.0", "method": "generateSignedDecimalFractions", "params": {"apiKey": ":prep.api_key", "n": :prep.n, "decimalPlaces": 14, "replacement": true, "userData": {"draw_id": ":prep.draw_id", "entries_hash": ":prep.entries_hash"}}, "id": 1}
```

Стадия 50 `_body` (map):

```sql
select :prep.draw_id::uuid as draw_id, :prep.audience::varchar as audience, :prep.created::integer as created,
       :prep.note::text as note, d.status, d.entries_count, d.prizes_count,
       case when d.status in ('DRAFT', 'FROZEN') then d.attributes ->> 'auto_error' end as error
from (select 1) as one
         left join project.ti_bonus_draws d on d.id = :prep.draw_id::uuid
```

### POST v1/ti/bonus/sync

`ti_bonus_sync` — начисления, сгорания, сверка с RealPay. Вызывает cron TiBonusSync.

- **Доступ:** `basic`, в транзакции. id `-111`, файл `P01`.
- **Функции:** [`ti_bonus_sync`](02-Функции.md#ti_bonus_sync)
- **Cron:** `TiBonusSync` (id -2) — каждые 10 минут, включена
- **Ответ (`data`):** объект — одна строка.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_sync` |

Стадия 10 `_body` (map):

```sql
select (s.result ->> 'cards')::integer as cards,
       (s.result ->> 'discounts')::integer as discounts,
       (s.result ->> 'cards_processed')::integer as cards_processed
from (select project.ti_bonus_sync() as result) as s
```

### POST v1/ti/currency/load

Курсы ЦБ с cbu.uz. Вызывает cron TiCurrencyLoad.

- **Доступ:** `basic`, в транзакции. id `-110`, файл `P01`.
- **Функции:** [`ti_currency_rates_load_cbu`](02-Функции.md#ti_currency_rates_load_cbu)
- **Cron:** `TiCurrencyLoad` (id -1) — в 15 минут каждого третьего часа (00:15, 03:15, …), включена
- **Ответ (`data`):** объект — одна строка.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `cbu` | http_request_handler |  | GET https://cbu.uz/uz/arkhiv-kursov-valyut/json/ |
| 20 | `loaded` | sql_select |  | `ti_currency_rates_load_cbu` |
| 30 | `_body` | sql_select |  | SQL (ниже) |

Стадия 30 `_body` (map):

```sql
select :loaded::integer as loaded, r.rate as usd_rate, r.rate_date as usd_date
from (select 1) as one
         left join lateral (select c.rate, c.rate_date
                            from project.ti_currency_rates c
                            where c.currency = 'USD'
                            order by c.rate_date desc
                            limit 1) as r on true
```

## Админка

Токен пользователя (`bearer`); доступ — только пользователям из `ti_bonus_admins`.

### GET v1/ti/bonus/admin/draw

Розыгрыш целиком — призы, победители, ответ random.org.

- **Доступ:** `bearer`. id `-129`, файл `P02`.
- **Параметры:** `id` (uuid) — id розыгрыша.
- **Функции:** [`ti_bonus_admin_draw`](02-Функции.md#ti_bonus_admin_draw)
- **Ответ (`data`):** JSON, который вернула функция.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `draw` | sql_select |  | `ti_bonus_admin_draw` |
| 20 | `_body` | js_eval_handler |  | разбор JSON прошлой стадии |

### POST v1/ti/bonus/admin/draw/cancel

Отменить розыгрыш до проведения.

- **Доступ:** `bearer`, в транзакции. id `-133`, файл `P02`.
- **Параметры:** `id` (uuid) — id розыгрыша; `reason` (varchar) — причина, обязательно.
- **Функции:** [`ti_bonus_admin_draw_cancel`](02-Функции.md#ti_bonus_admin_draw_cancel)
- **Ответ (`data`):** объект — одна строка.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_admin_draw_cancel` |

### POST v1/ti/bonus/admin/draw/create

Новый розыгрыш.

- **Доступ:** `bearer`, в транзакции. id `-130`, файл `P02`.
- **Параметры:** `audience` (varchar) — TOURIST или OBJECT; `date_from` (text) — дата: 2026-11-01 или 01.11.2026; `date_to` (text) — дата, включительно; `prizes` (text) — призы, $: [10, 5, 1] или «10, 5, 1»; `title` (varchar) — название; `kind` (varchar) — DAILY или PERIOD.
- **Функции:** [`ti_bonus_admin_draw_create`](02-Функции.md#ti_bonus_admin_draw_create)
- **Ответ (`data`):** объект — одна строка.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_admin_draw_create` |

### POST v1/ti/bonus/admin/draw/prizes

Новые призы черновика.

- **Доступ:** `bearer`, в транзакции. id `-131`, файл `P02`.
- **Параметры:** `id` (uuid) — id розыгрыша; `prizes` (text) — призы, $: [10, 5, 1] или «10, 5, 1».
- **Функции:** [`ti_bonus_admin_draw_prizes`](02-Функции.md#ti_bonus_admin_draw_prizes)
- **Ответ (`data`):** объект — одна строка.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_admin_draw_prizes` |

### POST v1/ti/bonus/admin/draw/run

Провести розыгрыш — фиксация, random.org, победители.

- **Доступ:** `bearer`, в транзакции. id `-132`, файл `P02`.
- **Параметры:** `id` (uuid) — id розыгрыша.
- **Функции:** [`ti_bonus_admin_draw_prepare`](02-Функции.md#ti_bonus_admin_draw_prepare), [`ti_bonus_admin_draw_finish`](02-Функции.md#ti_bonus_admin_draw_finish), [`ti_bonus_admin_draw`](02-Функции.md#ti_bonus_admin_draw)
- **Ответ (`data`):** JSON, который вернула функция.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `prep` | sql_select |  | `ti_bonus_admin_draw_prepare` |
| 20 | `random` | http_request_handler | `:prep.need_random` | POST https://api.random.org/json-rpc/4/invoke |
| 30 | `run` | sql_select | `:prep.need_random` | `ti_bonus_admin_draw_finish` |
| 40 | `run_empty` | sql_select | `:prep.need_empty` | `ti_bonus_admin_draw_finish` |
| 50 | `draw` | sql_select |  | `ti_bonus_admin_draw` |
| 60 | `_body` | js_eval_handler |  | разбор JSON прошлой стадии |

Стадия 20 `random` — тело запроса (`:prep.*` подставляет platon):

```json
{"jsonrpc": "2.0", "method": "generateSignedDecimalFractions", "params": {"apiKey": ":prep.api_key", "n": :prep.n, "decimalPlaces": 14, "replacement": true, "userData": {"draw_id": ":prep.draw_id", "entries_hash": ":prep.entries_hash"}}, "id": 1}
```

### GET v1/ti/bonus/admin/draws

Список розыгрышей.

- **Доступ:** `bearer`. id `-128`, файл `P02`.
- **Параметры:** `audience` (varchar) — TOURIST или OBJECT; `kind` (varchar) — DAILY или PERIOD; `status` (varchar) — статус розыгрыша: DRAFT, FROZEN, DONE, CANCELLED; `limit` (integer) — сколько строк; `offset` (integer) — сколько пропустить.
- **Функции:** [`ti_bonus_admin_draws`](02-Функции.md#ti_bonus_admin_draws)
- **Ответ (`data`):** массив строк.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_admin_draws` |

### GET v1/ti/bonus/admin/errors

Сбои бонусов и cron розыгрышей.

- **Доступ:** `bearer`. id `-139`, файл `P02`.
- **Параметры:** `limit` (integer) — сколько строк.
- **Функции:** [`ti_bonus_admin_errors`](02-Функции.md#ti_bonus_admin_errors)
- **Ответ (`data`):** массив строк.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_admin_errors` |

### GET v1/ti/bonus/admin/fund

Фонды — остатки и движения за период.

- **Доступ:** `bearer`. id `-134`, файл `P02`.
- **Параметры:** `date_from` (text) — дата: 2026-11-01 или 01.11.2026; `date_to` (text) — дата, включительно.
- **Функции:** [`ti_bonus_admin_fund`](02-Функции.md#ti_bonus_admin_fund)
- **Ответ (`data`):** массив строк.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_admin_fund` |

### POST v1/ti/bonus/admin/fund/adjust

Пополнение или списание фонда `ADJUST`.

- **Доступ:** `bearer`, в транзакции. id `-136`, файл `P02`.
- **Параметры:** `fund` (varchar) — TOURIST или OBJECT; `amount_usd` (numeric) — сумма, $: плюс — пополнение, минус — списание; `comment` (varchar) — пояснение, обязательно.
- **Функции:** [`ti_bonus_admin_fund_adjust`](02-Функции.md#ti_bonus_admin_fund_adjust)
- **Ответ (`data`):** объект — одна строка.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_admin_fund_adjust` |

### GET v1/ti/bonus/admin/fund/ledger

Движения фонда.

- **Доступ:** `bearer`. id `-135`, файл `P02`.
- **Параметры:** `fund` (varchar) — TOURIST или OBJECT; `op_type` (varchar) — тип движения; `limit` (integer) — сколько строк; `offset` (integer) — сколько пропустить.
- **Функции:** [`ti_bonus_admin_fund_ledger`](02-Функции.md#ti_bonus_admin_fund_ledger)
- **Ответ (`data`):** массив строк.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_admin_fund_ledger` |

### GET v1/ti/bonus/admin/health

Состояние модуля — курс, ключ random.org, розыгрыши, цепочка, сверка, фонды.

- **Доступ:** `bearer`. id `-140`, файл `P02`.
- **Функции:** [`ti_bonus_admin_health`](02-Функции.md#ti_bonus_admin_health)
- **Ответ (`data`):** объект — одна строка.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_admin_health` |

### GET v1/ti/bonus/admin/me

Кто я и есть ли доступ (id — для `ti_bonus_admins`).

- **Доступ:** `bearer`. id `-127`, файл `P02`.
- **Функции:** [`ti_bonus_is_admin`](02-Функции.md#ti_bonus_is_admin)
- **Ответ (`data`):** объект — одна строка.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_is_admin` |

### POST v1/ti/bonus/admin/winner/paid

Отметить выплату.

- **Доступ:** `bearer`, в транзакции. id `-138`, файл `P02`.
- **Параметры:** `id` (uuid) — id победителя; `paid_amount` (numeric) — сколько выплачено; `paid_currency` (varchar) — валюта выплаты; `paid_rate` (numeric) — курс, необязательно; `payout_ref` (varchar) — номер платёжки, необязательно.
- **Функции:** [`ti_bonus_admin_winner_paid`](02-Функции.md#ti_bonus_admin_winner_paid)
- **Ответ (`data`):** объект — одна строка.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_admin_winner_paid` |

### GET v1/ti/bonus/admin/winners

Победители и выплаты.

- **Доступ:** `bearer`. id `-137`, файл `P02`.
- **Параметры:** `payout_status` (varchar) — PENDING, PAID или CANCELLED; `audience` (varchar) — TOURIST или OBJECT; `limit` (integer) — сколько строк; `offset` (integer) — сколько пропустить.
- **Функции:** [`ti_bonus_admin_winners`](02-Функции.md#ti_bonus_admin_winners)
- **Ответ (`data`):** массив строк.

| № | Стадия | Обработчик | Условие | Что делает |
|---|---|---|---|---|
| 10 | `_body` | sql_select |  | `ti_bonus_admin_winners` |

## Задачи cron

Расписание — по Ташкенту. Задача шлёт запрос на эндпоинт с `basic` пользователя платформы; заголовки и тело задач здесь не показываются.

| Задача | id | Расписание | Эндпоинт | Состояние |
|---|---|---|---|---|
| `TiBonusDrawsDaily` | -4 | `*/10 * * * *` — каждые 10 минут | `POST v1/ti/bonus/draws/daily` | выключена |
| `TiBonusDrawsDaily` | 4 | `*/10 * * * *` — каждые 10 минут | `POST v1/ti/bonus/draws/daily` | включена |
| `TiBonusSync` | -2 | `*/10 * * * *` — каждые 10 минут | `POST v1/ti/bonus/sync` | включена |
| `TiCurrencyLoad` | -1 | `15 */3 * * *` — в 15 минут каждого третьего часа (00:15, 03:15, …) | `POST v1/ti/currency/load` | включена |
