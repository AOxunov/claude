-- =====================================================================================
-- Platon, 30.11.2026 (P03): бонусные карты — API приложения.
--
-- База — platon, не microservice. Сначала в microservice должна быть миграция
-- 08-Тийины-и-API-приложения.sql: стадии вызывают её функции.
--
-- Эндпоинты (6, стадий 9), все — bearer, пользователь из токена:
--   GET   v1/ti/bonus/card-types
--   GET   v1/ti/bonus/my-cards           транзакция
--   GET   v1/ti/bonus/card-history
--   GET   v1/ti/bonus/draws
--   GET   v1/ti/bonus/discount
--   POST  v1/ti/bonus/discount/apply     транзакция
--
-- Оплата со скидкой, порядок вызовов в приложении:
--   1. GET  v1/ti/bonus/discount (place_id, amount) — показать скидку до оплаты; можно пропустить.
--   2. POST v1/real-pay/payment/create — как сейчас, на полную сумму.
--   3. POST v1/ti/bonus/discount/apply (payment_id) — только если турист платит со скидкой.
--      В ответе amount — сколько платить: ровно эту сумму передать в RealPay вместе с payment_id.
--   4. RealPay, callback-и — без изменений.
-- Суммы amount, full_amount, discount_amount — в тийинах, как в payment/create. Скидки нет —
-- discount_amount = 0, amount = full_amount, в reason причина: оплата идёт на полную сумму.
--
-- payment/create и callback-и не меняются. Версия приложения, которая про скидки не знает, шаг 3 не
-- вызывает и платит как раньше.
--
-- Запуск: DataGrip, консоль на базе platon → весь файл (Ctrl+A, Ctrl+Enter). Повторный запуск
-- ничего не задвоит: эндпоинт с тем же методом и путём пропускается.
--
-- Как устроено:
--   * id — отрицательные, ниже текущего минимума, как в P01 и P02;
--   * подстановки платформы (решётка, доллар перед именем) в JSON записаны escape-ами \u0023, \u0024,
--     чтобы DataGrip не принял их за свои параметры. В базе это обычные символы — их покажет
--     проверка в конце файла;
--   * ответ со вложенными данными — как у v1/hotels: SQL-стадия отдаёт jsonb, JS-стадия _body делает
--     JSON.parse(variables.cards.value);
--   * has_transaction = true у тех, кто пишет: discount/apply и my-cards (догоняет начисления и
--     сгорания, если они уже подошли).
-- =====================================================================================

begin;

-- 1. Эндпоинты
insert into api_endpoints (id, state, version, created_at, attributes, method, path, auth_handler,
                           has_transaction, group_by, result_cached_seconds, note)
select (select least(min(id), 0) from api_endpoints) - row_number() over (order by v.ord),
       1, 1, now(), '{}', v.method, v.path, 'bearer', v.tx, 'Bonus cards app (Mutalib)', 0, v.note
from (values (1, 'GET', 'v1/ti/bonus/card-types', false, 'Бонусные карты, приложение: типы карт и цена в сумах (locale)'),
             (2, 'GET', 'v1/ti/bonus/my-cards', true, 'Бонусные карты, приложение: мои карты и остатки (locale)'),
             (3, 'GET', 'v1/ti/bonus/card-history', false, 'Бонусные карты, приложение: движения по моим картам (card_id, page, size, locale)'),
             (4, 'GET', 'v1/ti/bonus/draws', false, 'Бонусные карты, приложение: проведённые розыгрыши (id, audience, kind, winners, page, size, locale)'),
             (5, 'GET', 'v1/ti/bonus/discount', false, 'Бонусные карты, приложение: какая будет скидка в этом объекте, ничего не резервирует (place_id, amount — тийины)'),
             (6, 'POST', 'v1/ti/bonus/discount/apply', true, 'Бонусные карты, приложение: применить скидку к своему новому платежу — после payment/create, до RealPay (payment_id)'))
         as v(ord, method, path, tx, note)
where not exists (select 1 from api_endpoints e where e.method = v.method and e.path = v.path);

-- 2. Стадии
insert into api_stages (id, endpoint_id, sort_order, alias, handler, serialize_result, state, version, created_at,
                        attributes)
select (select least(min(id), 0) from api_stages) - row_number() over (order by s.ord),
       e.id, s.sort_order, s.alias, s.handler, true, 1, 1, now(), s.attributes::json
from api_endpoints e
         join (values (1, 'GET', 'v1/ti/bonus/card-types', 10, '_body', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "list", "sql": "select * from project.ti_bonus_app_card_types(\u0023locale::varchar)"}'),
                      (2, 'GET', 'v1/ti/bonus/my-cards', 10, 'cards', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "object", "sql": "select project.ti_bonus_app_my_cards(\u0024user.id::uuid, \u0023locale::varchar)"}'),
                      (3, 'GET', 'v1/ti/bonus/my-cards', 20, '_body', 'js_eval_handler',
                       '{"js_eval": "{\"code\":\"return JSON.parse(variables.cards.value)\",\"es5\":\"return (function(){return JSON.parse(variables.cards.value)})();\"}"}'),
                      (4, 'GET', 'v1/ti/bonus/card-history', 10, 'history', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "object", "sql": "select project.ti_bonus_app_card_history(\u0024user.id::uuid, \u0023card_id::text, \u0023page::text, \u0023size::text, \u0023locale::varchar)"}'),
                      (5, 'GET', 'v1/ti/bonus/card-history', 20, '_body', 'js_eval_handler',
                       '{"js_eval": "{\"code\":\"return JSON.parse(variables.history.value)\",\"es5\":\"return (function(){return JSON.parse(variables.history.value)})();\"}"}'),
                      (6, 'GET', 'v1/ti/bonus/draws', 10, 'draws', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "object", "sql": "select project.ti_bonus_app_draws(\u0024user.id::uuid, \u0023id::text, \u0023audience::varchar, \u0023kind::varchar, \u0023winners::text,\n                                  \u0023page::text, \u0023size::text, \u0023locale::varchar)"}'),
                      (7, 'GET', 'v1/ti/bonus/draws', 20, '_body', 'js_eval_handler',
                       '{"js_eval": "{\"code\":\"return JSON.parse(variables.draws.value)\",\"es5\":\"return (function(){return JSON.parse(variables.draws.value)})();\"}"}'),
                      (8, 'GET', 'v1/ti/bonus/discount', 10, '_body', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "map", "sql": "select * from project.ti_bonus_app_discount(\u0024user.id::uuid, \u0023place_id::text, \u0023amount::text)"}'),
                      (9, 'POST', 'v1/ti/bonus/discount/apply', 10, '_body', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "map", "sql": "select * from project.ti_bonus_app_discount_apply(\u0024user.id::uuid, \u0023payment_id::text)"}'))
    as s(ord, method, path, sort_order, alias, handler, attributes) on s.method = e.method and s.path = e.path
where not exists (select 1 from api_stages x where x.endpoint_id = e.id);

commit;

-- Проверка 1: 6 эндпоинтов, всего 9 стадий
select e.id, e.method, e.path, e.auth_handler, e.has_transaction, count(s.id) as stages
from api_endpoints e
         left join api_stages s on s.endpoint_id = e.id
where e.path in ('v1/ti/bonus/card-types', 'v1/ti/bonus/my-cards', 'v1/ti/bonus/card-history', 'v1/ti/bonus/draws', 'v1/ti/bonus/discount', 'v1/ti/bonus/discount/apply')
group by e.id, e.method, e.path, e.auth_handler, e.has_transaction
order by e.path, e.method;

-- Проверка 2: стадии как их прочтёт платформа — решётки и доллары на месте
select e.path, s.sort_order, s.alias, s.handler, coalesce(s.attributes ->> 'sql', s.attributes ->> 'js_eval') as body
from api_endpoints e
         join api_stages s on s.endpoint_id = e.id
where e.path in ('v1/ti/bonus/card-types', 'v1/ti/bonus/my-cards', 'v1/ti/bonus/card-history', 'v1/ti/bonus/draws', 'v1/ti/bonus/discount', 'v1/ti/bonus/discount/apply')
order by e.path, e.method, s.sort_order;
