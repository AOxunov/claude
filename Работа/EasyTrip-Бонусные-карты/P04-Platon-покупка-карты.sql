-- =====================================================================================
-- Platon, 03.12.2026 (P04): бонусные карты — покупка карты, вход SDK и callback-и кассы Realsoft.
--
-- База — platon, не microservice. Сначала в microservice должна быть миграция
-- 09-Покупка-карты-и-касса-Realsoft.sql: стадии вызывают её функции.
--
-- Эндпоинты (7, стадий 12):
--   POST  v1/ti/bonus/card/buy                   bearer транзакция
--   POST  v1/ti/real-pay/auth/sdk                bearer
--   POST  v1/ti/real-pay/callback/info           basic
--   POST  v1/ti/real-pay/callback/payment        basic  транзакция
--   GET   v1/ti/real-pay/callback/check-status   basic
--   PUT   v1/ti/real-pay/callback/cancel         basic  транзакция
--   GET   v1/ti/real-pay/callback/reconciliation basic
--
-- Покупка в приложении:
--   1. GET  v1/ti/bonus/card-types — цена (P03).
--   2. POST v1/ti/bonus/card/buy (code: X2 / X5 / X10, referrer_id — кто привёл, необязательно):
--      payment_id, kassa_id и amount (тийины). reason не пустой — заказа нет: NO_KASSA (касса карт не
--      вписана или у неё нет строки в merchant с объектом), NO_OWNER (у объекта кассы нет владельца),
--      NO_RATE, BAD_TYPE, NO_USER.
--   3. POST v1/ti/real-pay/auth/sdk — токен RealPay SDK для кассы Realsoft: EasyTrip_admin3 из
--      v1/real-pay/token (свой вход Realsoft). Общий v1/real-pay/auth/sdk для карты не годится: он отдаёт
--      EasyTrip_admin2 — вход для касс объектов. Токена нет — ошибка BAD_REQUEST.
--   4. RealPay SDK с этим токеном: kassa_id, payment_id и ровно amount.
--   5. RealPay вызывает v1/ti/real-pay/callback/* (адрес кассы Realsoft): SUCCESS активирует карту.
--   6. GET  v1/ti/bonus/my-cards — карта с номером (P03).
--
-- Вход SDK кассы Realsoft. Стадию EasyTrip_admin3 со своим логином Realsoft Муталиб добавил 03.12.2026 в
-- v1/real-pay/token, рядом с EasyTrip_admin1 и EasyTrip_admin2; этот файл стадии не трогает (логинов в нём
-- нет). v1/real-pay/token вызывает и обычная оплата объектов (v1/real-pay/auth/sdk берёт EasyTrip_admin2),
-- поэтому вход в каждой из трёх стадий — в try/catch: сбой одного входа даёт null у его стадии, а не ошибку
-- всего эндпоинта. Есть ли try/catch — проверка 3.
--
-- Callback-и отвечают как боевые v1/real-pay/callback/* (те же поля и коды), но видят только платежи
-- за карты. Basic — пользователь платформы: логин и пароль кассы Realsoft должны быть те же, что у
-- боевого шаблона, иначе ответ будет 401. В info — позиция чека: ИКПУ, код упаковки и ставка НДС берутся
-- из строки кассы в merchant (spic, package_code, vat_percent).
--
-- Запуск: DataGrip, консоль на базе platon → весь файл (Ctrl+A, Ctrl+Enter). Повторный запуск
-- ничего не задвоит: эндпоинт с тем же методом и путём пропускается.
--
-- Как устроено: id — отрицательные, ниже текущего минимума; подстановки платформы (решётка, доллар
-- перед именем) в JSON записаны escape-ами \u0023, \u0024, в базе это обычные символы. Ответ собирает
-- SQL-функция (jsonb), JS-стадия _body делает JSON.parse, как в P02 и P03.
-- =====================================================================================

begin;

-- 1. Эндпоинты
insert into api_endpoints (id, state, version, created_at, attributes, method, path, auth_handler,
                           has_transaction, group_by, result_cached_seconds, note)
select (select least(min(id), 0) from api_endpoints) - row_number() over (order by v.ord),
       1, 1, now(), '{}', v.method, v.path, v.auth, v.tx, v.grp, 0, v.note
from (values (1, 'POST', 'v1/ti/bonus/card/buy', 'bearer', true, 'Bonus cards app (Mutalib)', 'Бонусные карты, приложение: заказ карты — платёж на кассу Realsoft в тийинах и карта PENDING (code, referrer_id)'),
             (2, 'POST', 'v1/ti/real-pay/auth/sdk', 'bearer', false, 'Bonus cards app (Mutalib)', 'Бонусные карты, приложение: токен RealPay SDK для оплаты карты на кассе Realsoft — EasyTrip_admin3 из v1/real-pay/token (свой вход Realsoft), ответ как у v1/real-pay/auth/sdk'),
             (3, 'POST', 'v1/ti/real-pay/callback/info', 'basic', false, 'Bonus cards RealPay (Mutalib)', 'Бонусные карты: callback RealPay info кассы Realsoft — можно ли оплатить заказ карты'),
             (4, 'POST', 'v1/ti/real-pay/callback/payment', 'basic', true, 'Bonus cards RealPay (Mutalib)', 'Бонусные карты: callback RealPay payment кассы Realsoft — IN_PROGRESS, SUCCESS (карта активна), ERROR'),
             (5, 'GET', 'v1/ti/real-pay/callback/check-status', 'basic', false, 'Bonus cards RealPay (Mutalib)', 'Бонусные карты: callback RealPay check-status кассы Realsoft'),
             (6, 'PUT', 'v1/ti/real-pay/callback/cancel', 'basic', true, 'Bonus cards RealPay (Mutalib)', 'Бонусные карты: callback RealPay cancel кассы Realsoft — возврат, если средствами карты не пользовались'),
             (7, 'GET', 'v1/ti/real-pay/callback/reconciliation', 'basic', false, 'Bonus cards RealPay (Mutalib)', 'Бонусные карты: callback RealPay reconciliation кассы Realsoft — платежи за карты за период'))
         as v(ord, method, path, auth, tx, grp, note)
where not exists (select 1 from api_endpoints e where e.method = v.method and e.path = v.path);

-- 2. Стадии
insert into api_stages (id, endpoint_id, sort_order, alias, handler, serialize_result, state, version, created_at,
                        attributes)
select (select least(min(id), 0) from api_stages) - row_number() over (order by s.ord),
       e.id, s.sort_order, s.alias, s.handler, true, 1, 1, now(), s.attributes::json
from api_endpoints e
         join (values (1, 'POST', 'v1/ti/bonus/card/buy', 10, '_body', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "map", "sql": "select * from project.ti_bonus_app_card_buy(\u0024user.id::uuid, \u0023code::text, \u0023referrer_id::text)"}'),
                      (2, 'POST', 'v1/ti/real-pay/auth/sdk', 10, '_body', 'js_eval_handler',
                       '{"js_eval": "{\"code\":\"const userBearer = userActions.loadToken();\\nconst res = http.post(''https://easy-trip.com/endpoint/api/v1/real-pay/token'', {}, {\\\"Authorization\\\": \\\"Bearer \\\" + userBearer});\\nlet token = null;\\nif (res && res[\\\"data\\\"]) {\\n    token = res[\\\"data\\\"][\\\"EasyTrip_admin3\\\"];\\n}\\nif (!token) {\\n    throws.responseException(''BAD_REQUEST'', ''Realsoft kassasi uchun RealPay tokeni olinmadi'');\\n}\\nreturn token;\",\"es5\":\"return (function(){var a=userActions.loadToken(),b=http.post(\\\"https://easy-trip.com/endpoint/api/v1/real-pay/token\\\",{},{Authorization:\\\"Bearer \\\"+a}),c=null;if(b&&b.data){c=b.data.EasyTrip_admin3}if(!c){throws.responseException(\\\"BAD_REQUEST\\\",\\\"Realsoft kassasi uchun RealPay tokeni olinmadi\\\")}return c})();\"}"}'),
                      (3, 'POST', 'v1/ti/real-pay/callback/info', 10, 'res', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "object", "sql": "select project.ti_bonus_rp_info(\u0023body.payment_id::text, \u0023kassa_id::text, \u0023amount::text)"}'),
                      (4, 'POST', 'v1/ti/real-pay/callback/info', 20, '_body', 'js_eval_handler',
                       '{"js_eval": "{\"code\":\"return JSON.parse(variables.res.value)\",\"es5\":\"return (function(){return JSON.parse(variables.res.value)})();\"}"}'),
                      (5, 'POST', 'v1/ti/real-pay/callback/payment', 10, 'res', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "object", "sql": "select project.ti_bonus_rp_payment(\u0023transaction_id::text, \u0023time::text, \u0023kassa_id::text, \u0023amount::text,\n                                   \u0023status::text, \u0023description::text, \u0023payment_type::text,\n                                   \u0023body.payment_id::text)"}'),
                      (6, 'POST', 'v1/ti/real-pay/callback/payment', 20, '_body', 'js_eval_handler',
                       '{"js_eval": "{\"code\":\"return JSON.parse(variables.res.value)\",\"es5\":\"return (function(){return JSON.parse(variables.res.value)})();\"}"}'),
                      (7, 'GET', 'v1/ti/real-pay/callback/check-status', 10, 'res', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "object", "sql": "select project.ti_bonus_rp_check_status(\u0023transaction_id::text)"}'),
                      (8, 'GET', 'v1/ti/real-pay/callback/check-status', 20, '_body', 'js_eval_handler',
                       '{"js_eval": "{\"code\":\"return JSON.parse(variables.res.value)\",\"es5\":\"return (function(){return JSON.parse(variables.res.value)})();\"}"}'),
                      (9, 'PUT', 'v1/ti/real-pay/callback/cancel', 10, 'res', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "object", "sql": "select project.ti_bonus_rp_cancel(\u0023transaction_id::text)"}'),
                      (10, 'PUT', 'v1/ti/real-pay/callback/cancel', 20, '_body', 'js_eval_handler',
                       '{"js_eval": "{\"code\":\"return JSON.parse(variables.res.value)\",\"es5\":\"return (function(){return JSON.parse(variables.res.value)})();\"}"}'),
                      (11, 'GET', 'v1/ti/real-pay/callback/reconciliation', 10, 'res', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "object", "sql": "select project.ti_bonus_rp_reconciliation(\u0023from_date::text, \u0023to_date::text)"}'),
                      (12, 'GET', 'v1/ti/real-pay/callback/reconciliation', 20, '_body', 'js_eval_handler',
                       '{"js_eval": "{\"code\":\"return JSON.parse(variables.res.value)\",\"es5\":\"return (function(){return JSON.parse(variables.res.value)})();\"}"}'))
    as s(ord, method, path, sort_order, alias, handler, attributes) on s.method = e.method and s.path = e.path
where not exists (select 1 from api_stages x where x.endpoint_id = e.id);

commit;

-- Проверка 1: 7 эндпоинтов, всего 12 стадий; callback-и — basic, покупка и вход SDK — bearer
select e.id, e.method, e.path, e.auth_handler, e.has_transaction, count(s.id) as stages
from api_endpoints e
         left join api_stages s on s.endpoint_id = e.id
where e.path in ('v1/ti/bonus/card/buy', 'v1/ti/real-pay/auth/sdk', 'v1/ti/real-pay/callback/info', 'v1/ti/real-pay/callback/payment', 'v1/ti/real-pay/callback/check-status', 'v1/ti/real-pay/callback/cancel', 'v1/ti/real-pay/callback/reconciliation')
group by e.id, e.method, e.path, e.auth_handler, e.has_transaction
order by e.path, e.method;

-- Проверка 2: стадии как их прочтёт платформа — решётки и доллары на месте
select e.path, s.sort_order, s.alias, s.handler, coalesce(s.attributes ->> 'sql', s.attributes ->> 'js_eval') as body
from api_endpoints e
         join api_stages s on s.endpoint_id = e.id
where e.path in ('v1/ti/bonus/card/buy', 'v1/ti/real-pay/auth/sdk', 'v1/ti/real-pay/callback/info', 'v1/ti/real-pay/callback/payment', 'v1/ti/real-pay/callback/check-status', 'v1/ti/real-pay/callback/cancel', 'v1/ti/real-pay/callback/reconciliation')
order by e.path, e.method, s.sort_order;

-- Проверка 3: v1/real-pay/token, откуда v1/ti/real-pay/auth/sdk берёт EasyTrip_admin3. Ждём стадии EasyTrip_admin1, 2 и 3,
-- state = 1, у каждой свой redis_key, catch_code и catch_es5 = true: без try/catch сбой одного входа роняет
-- весь эндпоинт, а с ним оплату всех объектов. Логин и пароль запрос не показывает.
select s.sort_order,
       s.alias,
       s.state,
       case when pg_input_is_valid(s.attributes ->> 'js_eval', 'json')
                then (regexp_match((s.attributes ->> 'js_eval')::json ->> 'code',
                                   'myRedisKey[[:space:]]*=[[:space:]]*''([^'']+)'''))[1] end as redis_key,
       case when pg_input_is_valid(s.attributes ->> 'js_eval', 'json')
                then position('catch' in (s.attributes ->> 'js_eval')::json ->> 'code') > 0 end as catch_code,
       case when pg_input_is_valid(s.attributes ->> 'js_eval', 'json')
                then position('catch' in (s.attributes ->> 'js_eval')::json ->> 'es5') > 0 end  as catch_es5
from api_stages s
         join api_endpoints e on e.id = s.endpoint_id
where e.method = 'POST'
  and e.path = 'v1/real-pay/token'
order by s.sort_order;
