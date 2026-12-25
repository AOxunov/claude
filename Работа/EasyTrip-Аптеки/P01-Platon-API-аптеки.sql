-- =====================================================================================
-- Platon, 25.12.2026 (P01): аптеки easy-trip — 2 эндпоинта, 4 стадии, группа «Pharmacy (Mutalib)».
--
-- База — platon, не microservice. Сначала в microservice — 01-DDL.sql, 02-Аптеки.sql и
-- 03-Лекарства.sql: стадии вызывают их функции.
--
--   GET v1/ti/pharmacy/nearest     открыт
--   GET v1/ti/pharmacy/medicines   открыт
--
-- Ответы:
--   nearest    {located, total, unknown_hours, has_delivery, items: [{id, name, rating, address, area, lat, lng,
--               distance, phone, delivery, status, all_day, hours, opens, opens_in}]};
--              located = false — места посетителя нет, считали от центра Ташкента, distance пустой;
--              unknown_hours — сколько рядом аптек без часов: фильтр open их не показывает;
--              has_delivery — есть ли вообще аптеки с доставкой (кнопка на странице);
--              status: open, closed, unknown; opens и opens_in — когда откроется и через сколько дней
--   medicines  {total, similar, items: [{id, name, dispensing, substance, forms, shop, limit}]};
--              similar = true — точного нет, предложено похожее; dispensing: otc, rx, both;
--              shop и limit — цены сети и предельные: {from, to, count, date, chain, packs: [{pack, country, price}]}
--
-- Запуск: DataGrip, консоль на базе platon → весь файл (Ctrl+A, Ctrl+Enter). Повторный запуск ничего
-- не задвоит. Генератор — tools/gen_p01.py, проверка — tools/emu_ph.py.
-- =====================================================================================

begin;

-- 1. Эндпоинты: id — отрицательные, ниже текущего минимума
insert into api_endpoints (id, state, version, created_at, attributes, method, path, auth_handler,
                           has_transaction, group_by, result_cached_seconds, note)
select (select least(min(id), 0) from api_endpoints) - row_number() over (order by v.ord),
       1, 1, now(), '{}', 'GET', v.path, null, false, 'Pharmacy (Mutalib)', 0, v.note
from (values (1, 'v1/ti/pharmacy/nearest', 'Аптеки рядом (lat, lng) или по запросу (q: название, улица, город). filters через запятую: open, all_day, delivery, near; limit до 100; locale'),
             (2, 'v1/ti/pharmacy/medicines', 'Поиск лекарства (q: название, вещество, зарубежная марка): нужен ли рецепт, формы, цены. filters: otc; limit до 50; locale'))
         as v(ord, path, note)
where not exists (select 1 from api_endpoints e where e.method = 'GET' and e.path = v.path);

-- 2. Стадии
insert into api_stages (id, endpoint_id, sort_order, alias, handler, serialize_result, state, version, created_at,
                        attributes)
select (select least(min(id), 0) from api_stages) - row_number() over (order by s.ord),
       e.id, s.sort_order, s.alias, s.handler, true, 1, 1, now(), s.attributes::json
from api_endpoints e
         join (values (1, 'v1/ti/pharmacy/nearest', 10, 'r', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "object", "sql": "select project.ti_pharmacy_nearest(\u0023lat::text, \u0023lng::text, \u0023q::text, \u0023filters::text, \u0023limit::text, \u0023locale::text)"}'),
                      (2, 'v1/ti/pharmacy/nearest', 20, '_body', 'js_eval_handler',
                       '{"js_eval": "{\"code\":\"return JSON.parse(variables.r.value)\",\"es5\":\"return (function(){return JSON.parse(variables.r.value)})();\"}"}'),
                      (3, 'v1/ti/pharmacy/medicines', 10, 'r', 'sql_select',
                       '{"datasource": "project", "sql_result_type": "object", "sql": "select project.ti_pharmacy_medicines(\u0023q::text, \u0023filters::text, \u0023limit::text, \u0023locale::text)"}'),
                      (4, 'v1/ti/pharmacy/medicines', 20, '_body', 'js_eval_handler',
                       '{"js_eval": "{\"code\":\"return JSON.parse(variables.r.value)\",\"es5\":\"return (function(){return JSON.parse(variables.r.value)})();\"}"}'))
    as s(ord, path, sort_order, alias, handler, attributes) on e.method = 'GET' and s.path = e.path
where not exists (select 1 from api_stages x where x.endpoint_id = e.id);

commit;

-- Проверка: 4 строки, у nearest и medicines по две стадии, решётки в SQL на месте
select e.id, e.path, e.auth_handler, s.sort_order, s.alias, s.handler,
       coalesce(s.attributes ->> 'sql', s.attributes ->> 'js_eval') as body
from api_endpoints e
         join api_stages s on s.endpoint_id = e.id
where e.path in ('v1/ti/pharmacy/nearest', 'v1/ti/pharmacy/medicines')
order by e.path, s.sort_order;
