---
tags: [работа, easy-trip, platon, конструктор, api]
date: 2026-11-05
---

# Platon: как устроены api_endpoints и api_stages

Разбор по дампу `platon` от 02.11.2026: 119 эндпоинтов, 287 стадий, 1 задача cron.
Нужен, чтобы вставлять эндпоинты SQL-ом. Связано: [[EasyTrip-БД/00-Обзор|разбор прод-БД]],
[[EasyTrip-RealPay/Эндпоинты-easy-trip|эндпоинты RealPay]],
[[EasyTrip-Бонусные-карты/00-Обзор|бонусные карты]].

## Главное для инсертов

- **id.** Колонка без default. Платформа берёт id из `seq_api_endpoint` / `seq_api_stage`, но
  этих последовательностей нет в дампе (нет прав). Строки, вставленные вручную (перенос
  RealPay из edu), имеют **отрицательные id**: эндпоинты −1…−15, стадии до −105. Новые ручные
  id брать ниже текущего минимума.
- **Служебные колонки.** У ручных строк заполнены только `state = 1` и `version = 1`, а
  `created_at`, `update_id` и `created_by` — `NULL`. На проде такие эндпоинты работают
  (callback-и RealPay).
- **Внешних ключей нет.** Ни `api_stages.endpoint_id`, ни уникальности `method + path`.
  Дубликат пути никто не остановит. На проде так и вышло: у пяти `v1/real-pay/callback/*` по два
  активных эндпоинта (30.11.2026); старые выключены 02.12.2026. Найти дубли:
  `select method, path, count(*) from api_endpoints where state = 1 group by 1, 2 having count(*) > 1;`
- **Порядок.** Стадии выполняются по `sort_order`. Стадия с alias `_body` формирует ответ.
- **Адрес.** Снаружи — `https://easy-trip.com/endpoint/api/<path>`; cron вызывает
  `http://gateway/endpoint/api/<path>`. В `path` нет ведущего `/`.
- **Ответ.** Обёртка `{error, message, timestamp, code, path, data, response, status, statusText}`,
  результат `_body` — в `data`; boolean из SQL приходит как `true` / `false`, `timestamp` — в UTC. Без токена у `bearer` — HTTP 401 (`code = app.error.token.auth.credentials.not.found`),
  нет адреса или метода — 404. Так снаружи видно, вставлен ли GET-эндпоинт: 401 — есть, 404 —
  нет (GET на POST-адрес — тоже 404). Эндпоинты, вставленные SQL-ом (`P02` бонусных карт),
  30.11.2026 на сервере отвечали; перезапускали ли платформу, не знаю.
- **Токен пользователя** сайт хранит в `localStorage.auth_token`, без слова `Bearer` (JS сайта,
  30.11.2026). Для Postman: F12 → Application → Local storage → `https://easy-trip.com`.
- **Ролей нет.** `bearer` пускает любого пользователя с токеном. `PUT v1/moderation/place`
  ничего не проверяет. Права проверяют в самом SQL (бонусная админка — таблица
  `ti_bonus_admins`, см. `07-Розыгрыши-cron-и-админка.sql`).

## api_endpoints

| Колонка | Значения в дампе |
|---|---|
| `method` | GET 68, POST 38, PUT 12, DELETE 1 |
| `path` | `v1/...`; для теста RealPay — `v1/stage/...` |
| `auth_handler` | `bearer` 78 — токен пользователя; `basic` 11 — callback-и RealPay; `NULL` 30 — без авторизации |
| `has_transaction` | `true` 49 — все стадии в одной транзакции; `false` 70 |
| `group_by` | папка в интерфейсе: `Ungrouped`, `RealPay (Mutalib)`, `hotels`, ... |
| `result_cached_seconds` | обычно 0; у 6 GET-запросов 60 или 300 |
| `attributes` | всегда `{}` |
| `access_condition`, `note`, `sort_order` | почти всегда пусто |

**Basic.** Логинов и паролей нет ни в эндпоинтах, ни в `platon.auth_users` (таблица пустая).
Basic проверяет платформа по своим пользователям, их заводят в платформе, не инсертом.

## api_stages

| Колонка | Смысл |
|---|---|
| `endpoint_id` | эндпоинт |
| `sort_order` | порядок выполнения |
| `alias` | имя результата для следующих стадий; `_body` — ответ |
| `handler` | тип стадии, ниже |
| `attributes` | настройки стадии (JSON), набор ключей зависит от handler |
| `serialize_result` | у всех `_body` — `true`; у стадий, чей результат подставляется в SQL как текст (`:alias`), тоже `true`. Точный смысл не описан |
| `access_condition` | условие запуска стадии (ложно — стадия пропускается): `#slug == 'restaurants'`, `:place_type == "STORE"`, `:request.code === 0`. Работают в `v1/places` и `v1/total-places`; в `P02` — `:prep.need_random` |
| `parent_id` | всегда пусто (`NULL`) |
| `state` | 1 — работает, 0 — стадия выключена (у `v1/stage/real-pay/token` так выключены прод-стадии) |

| handler | Сколько | Ключи `attributes` |
|---|---|---|
| `sql_select` | 97 | `datasource` (`project`), `sql`, `sql_result_type`: `list` / `map` / `object` |
| `js_eval_handler` | 48 | `js_eval` — строка JSON `{"code": исходник, "es5": собранный код}` |
| `sql_insert` | 47 | `datasource`, `sql`, `returning_fields` (платформа сама добавляет `RETURNING`) |
| `sql_bulk_insert` | 37 | `datasource`, `sql`, `batch_data_source` |
| `http_request_handler` | 24 | `http_method`, `resource_url`, `content_type`, `http_headers`, `request_body`, `http_request_response` (строка `"false"`), `request_form_data` |
| `sql_update` | 17 | `datasource`, `sql`, `returning_fields` |
| `static_json` | 14 | `static_json` |
| `validation_handler` | 2 | `condition`, `error_message1..4`: при истинном условии — ошибка с этим текстом. В `v1/user/verification`: `"condition": "!:sms_info.is_matched"`, `"error_message1": "CODE_NOT_EQUAL"` — boolean из SQL-стадии берётся как есть |
| `sql_batch_update` | 1 | `datasource`, `sql`, `batch_data_source` |

**Подстановки.**
- `#field` — поле запроса (у GET — параметр строки), `#body.x` — вложенное.
- `:alias` / `:alias.field` — результат прошлой стадии.
- `$user.id` — текущий пользователь (bearer).
- `@field` — элемент массива в bulk.
- В SQL подстановка идёт параметром (`#amount::numeric`, `:merchant_creator::jsonb`), в URL и
  теле HTTP — текстом, поэтому строки берут в кавычки: `":student.client_id"`, а числа — без
  кавычек: `"amount": :student.amount` (`v1/stage/real-pay/create/iframe-token`).
- **Тело HTTP целиком из прошлой стадии:** `request_body` = `:body` или `:data`, где `body` —
  стадия `static_json` (JSON-шаблон, подстановки внутри тоже работают).
- **`$user`** — поля `id`, `username`, `extraData` (в SQL встречаются только они).
- **Массив из тела запроса** приходит JSON-текстом: `#cuisine_types::jsonb` (`v1/places`);
  подтверждено на проде 30.11.2026 (`draw/create`, `prizes: [2, 1]`).
- **Нет параметра — `null`:** `coalesce(#limit::int, 20)`, `#country_id is null`,
  `nullif(#place_type::text, '')`.

**Тип результата `sql_select`** (`sql_result_type`):
- `object` — одно значение, первая колонка первой строки: `select gen_random_uuid()`;
- `map` — одна строка объектом: `select * from merchant where id = …`;
- `list` — все строки.

**json/jsonb из SQL — не вложенный JSON.** Значение приходит объектом с текстом в `.value`.
Поэтому ответ со вложенными данными собирают так (`GET v1/hotels`, `v1/place/detail`):
- SQL-стадия `object` отдаёт `jsonb_build_object(...)`;
- JS-стадия `_body` делает `return JSON.parse(variables.hotel.value)`.

Колонки-числа, строки и boolean в `map` и `list` приходят как есть.

**Ответ HTTP-стадии в SQL.** При `serialize_result = true` ответ целиком подставляется как
`:alias` — текстом JSON: `long02 = :template_creator` в `v1/stage/real-pay/create/template`.
Поле ответа — `:alias.поле`: `:stage_agent_token.data.access_token::varchar`. Так сделан
`v1/ti/currency/load` (бонусные карты, `P01`): `ti_currency_rates_load_cbu(:cbu::jsonb)`.

**SQL-стадия, которая пишет.** В дампе нет `sql_select`, вызывающих функции с записью. Для
`select project.ti_…()` ставлю `has_transaction = true`. **Подтверждено на проде:** `P01`
(`v1/ti/currency/load`) так записывает курсы, запись на 28.11.2026 есть в базе.

**Инсерты из DataGrip.** `:alias`, `#field` и `$user` внутри SQL стадий DataGrip может принять
за свои параметры и открыть окно Parameters. В JSON стадии такой символ пишу
escape-последовательностью: двоеточие — \u003a, `#` — \u0023, `$` — \u0024. Платформа
читает JSON и видит обычный символ; кириллица в JS-стадиях RealPay хранится так же (\uXXXX).

- `access_condition` — не JSON, escape там не раскодируется. Двоеточие собираю в инсерте:
  `chr(58) || 'prep.need_random'`.
- Колонка `attributes` типа `json` хранит текст как есть: `attributes::text` покажет escape,
  а `attributes ->> 'sql'` — уже обычный символ. Проверять стадии — через `->>`.
- Escape-ы руками не пишу: их ставит генератор
  [[EasyTrip-Бонусные-карты/tools/gen_p02.py|gen_p02.py]]. Проверяю эмулятором
  `tools/emu.py` на локальных копиях: он читает стадии из platon и выполняет их, как платформа.

**JS-стадия.** Платформа хранит исходник и собранный ES5-вариант с обёрткой
`return (function(){ … })();` — похоже, выполняется он. При вставке SQL-ом нужны оба поля:
писать сразу на ES5 и класть в `es5` с обёрткой.
- **Есть:** `variables.<alias>`, `http.post(url, body, headers)` и `http.get(url)` (возвращают
  разобранный JSON), `userActions.loadToken()`, `redis.publicGet/publicSet`,
  `throws.responseException('BAD_REQUEST', 'текст')` — ответ с ошибкой (15 боевых эндпоинтов, например
  `v1/place/review`); `jdbc.execute(sql)` и `jdbc.queryForMap(sql)` — SQL строкой, без параметров
  (11 эндпоинтов); `jwt.generateToken(…)` и `redis.publicClear(…)` — в `v1/notifications/push/send`.
- **Есть и такое** (`v1/notifications/push/send`, дамп 14.12.2026, пуши по нему уходят):
  - четвёртый аргумент `http.post(url, body, headers, function (ошибка, код) { … })` — так стадия
    узнаёт текст и код отказа; без него 4xx отдаёт просто `null`;
  - `require('jwt')`. Какие ещё модули есть, не проверено.
- **Нет:** `Buffer`, `atob`, `fetch`, `console`.
- **Двоичный ответ** (mp3, картинка) `http.post` целым не отдаёт — проверено 24.12.2026 на озвучке
  rs-voice ([[EasyTrip-Переводчик/00-Обзор|P03]]). Нужен посредник, который отвечает JSON с base64.
- **Панель «Test»** в редакторе JS-стадии выполняет код на сервере, ничего не сохраняя.

**Соглашения новых боевых эндпоинтов** (дамп 30.11.2026):
- списки: параметры `page`, `size`, `locale`, ответ `{total, page, size, items}` (`v1/real-pay/payments`,
  `v1/notifications`);
- параметры разбирают в SQL через `pg_input_is_valid`, чтобы мусор не давал ошибку;
- в SQL стадий не пишут знак вопроса даже в регулярках (`{0,1}` вместо него): похоже, драйвер считает
  его параметром;
- `GET`, который пишет в базу, среди боевых нет. `v1/ti/bonus/my-cards` (`P03`, с 01.12.2026) — первый:
  `GET` с `has_transaction = true` платформа выполняет, сама запись ещё не проверена (карт нет).

## cron_schedules

- В дампе одна задача — `TokenUpdater`, выключена (`state = 0`).
  - `code_type = 'REQUEST'`, `methods = 'POST'`, `url` — путь эндпоинта без адреса.
  - `cron_expression` — 5 полей (`*/30 * * * *`).
  - `datasource = 'project'` (NOT NULL даже для REQUEST), `content_type`.
  - `attributes = {"header": {"Authorization": "Basic …"}, "js_eval": null}`.
- **Результат запуска** платформа пишет в `details` (`attempt_count`, `cron_message_error`) и
  `last_run_time`.
- **Почему TokenUpdater падал с 401:** эндпоинт `v1/stage/real-pay/token` — `bearer`, а cron
  шлёт Basic. Эндпоинты для cron должны быть `basic` (или без авторизации).
- **Колонка `sql`** (до 4000 символов) есть, но задач с `code_type` кроме REQUEST в дампе нет.
- **Новые задачи** вставляю с отрицательными id: последовательности для cron в дампе нет.
  Остальное — как у TokenUpdater: `log_level = 'ERROR'`, `attempt_count = 1`, заголовок
  `Authorization` копируется из него запросом, значение в файл не попадает. Скопированный
  заголовок `basic`-эндпоинты принимают (подтверждено на проде записью курсов).
- **Расписание — по Ташкенту.** `15 */3 * * *` сработал 27.11.2026 в 22:15:00 UTC, то есть в 03:15
  28.11 по Ташкенту. `last_run_time` — тоже по Ташкенту.
- **Новая задача из SQL сама не стартует** (дамп 30.11.2026): запускаются только задачи, которые
  сохраняли в конструкторе (`updated_at` и `updated_by` заполнены). `UzumSync` за 4 дня и
  `TiBonusDrawsDaily` — ни одного запуска, у обеих `updated_at` пусто. Эндпоинты из SQL, наоборот,
  работают сразу. Но и сохранение помогает не всегда: `NotificationPushSend` сохранён 26.11 в 18:02, а
  последний запуск — 26.11 09:14. После удачного запуска `details` =
  `{"cron_message_successfully_done": null}`.
- **С 26.11.2026 не запускается ни одна новая или пересохранённая задача** (02.12.2026): `NotificationPushSend`
  встал 26.11 в 09:14, не ожили после сохранения ни он, ни `TiBonusDrawsDaily` (`-4`), ни созданная в
  конструкторе `4`. Идут только сохранённые 06.11 (`TiCurrencyLoad`, `TiBonusSync`). Похоже на планировщик
  платформы; проверка — `EasyTrip-Бонусные-карты/00-Обзор.md`, «Если задача cron не запускается».
  Дамп 14.12.2026 — то же: `UzumSync` ни одного запуска, `NotificationPushSend` последний 26.11 09:14,
  а `TiCurrencyLoad` идёт (14.12 в 09:15).
- **Конструктор** (скриншоты 01.12.2026): `Cron (Schedule) ни бошқариш` — список с «Сўнги ишлаган вақти /
  Тафсилотлар» и `Modified by` (пусто — задачу не сохраняли), кнопки «Синхронизациялаш» (похоже,
  перечитывает задачи из базы) и `Refresh`. Форма — «Сақлаш», «Чиқиш», красная «Ўчириш» (удалить);
  переключателя состояния нет, заголовок `Authorization` виден открытым текстом.
- **Время:** `created_at` у вставленных из DataGrip — UTC (сессия DataGrip в UTC), `updated_at` и
  `last_run_time` пишет платформа — Ташкент.
- **Задачи бонусных карт:** `TiCurrencyLoad` (`15 */3 * * *`) и `TiBonusSync` (`*/10 * * * *`)
  — `P01`; `TiBonusDrawsDaily` (`5,15,25,35,45,55 * * * *`) — `P02`. Минуты сдвинуты, чтобы
  розыгрыши не совпадали с `TiBonusSync`.

**Последовательности** в дампе видны: `seq_api_endpoint` (139), `seq_api_stage` (401),
`seq_update_id`. Строки, созданные платформой, получают `created_at`, `update_id` и
`created_by`; у ручных — только `state` и `version`, и на проде они работают.

## env_group / env_item

Таблицы «ключ — значение» есть, но пустые. Как стадии на них ссылаются — неизвестно.

## Известные проблемы

Секреты лежат прямо в настройках стадий: пароли в HTTP-телах, ключи в URL, Basic в
заголовках. Список мест — в [[EasyTrip-БД/00-Обзор|разборе прод-БД]]. Значения в заметки и
git не писать.
