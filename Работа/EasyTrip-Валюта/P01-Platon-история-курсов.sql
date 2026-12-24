-- =====================================================================================
-- Platon, 24.12.2026 (P01): история курсов валют для графика «7 кун».
--
-- Зачем: компонент v1-panel-currency-converter-et (135, «Мини иловалар» → «Валюта конвертори»)
-- зовёт GET v1/currency-service/history?code=USD&days=7, а такого эндпоинта нет. Сервер отвечает
-- 404, столбики графика пустые.
--
-- Что делает: добавляет этот эндпоинт. Открытый, как v1/currency-service. Данные — курсы ЦБ из
-- project.ti_currency_rates (microservice): их каждую ночь загружает cron TiCurrencyLoad из
-- бонусных карт. В microservice ничего менять не нужно.
--
-- Ответ: [{"Date": "18.12.2026", "Rate": 12050.35}, ...] — по дню, от старого к новому, последний
-- день — сегодня (Ташкент). В выходные ЦБ курс не ставит, поэтому берётся последний до этого дня.
-- Rate — за одну единицу валюты. Неизвестная валюта — пустой массив. days — от 1 до 31, иначе 7.
--
-- Запуск: DataGrip, консоль на базе platon → весь файл (Ctrl+A, Ctrl+Enter). Повторный запуск
-- ничего не задвоит.
--
-- Проверка: открыть https://easy-trip.com/endpoint/api/v1/currency-service/history?code=USD&days=7 —
-- ждём 7 дней в data. Затем вкладка «Валюта конвертори»: столбики на месте, 404 в консоли нет.
--
-- Откат:
--   delete from api_stages s using api_endpoints e where s.endpoint_id = e.id and e.path = 'v1/currency-service/history';
--   delete from api_endpoints where path = 'v1/currency-service/history';
-- =====================================================================================

begin;

insert into api_endpoints (id, state, version, created_at, attributes, method, path, auth_handler,
                           has_transaction, group_by, result_cached_seconds, note)
select (select least(min(id), 0) from api_endpoints) - 1,
       1, 1, now(), '{}', 'GET', 'v1/currency-service/history', null, false, 'Currency (Mutalib)', 0,
       'Валюта: курс ЦБ по дням для графика (code, days). Открытый. Данные — project.ti_currency_rates'
where not exists (select 1 from api_endpoints e where e.method = 'GET' and e.path = 'v1/currency-service/history');

insert into api_stages (id, endpoint_id, sort_order, alias, handler, serialize_result, state, version, created_at,
                        attributes)
select (select least(min(id), 0) from api_stages) - row_number() over (order by s.sort_order),
       e.id, s.sort_order, s.alias, s.handler, true, 1, 1, now(), s.attributes::json
from api_endpoints e
         cross join (values (10, 'r', 'sql_select',
                             '{"datasource": "project", "sql_result_type": "object", "sql": "select coalesce(jsonb_agg(jsonb_build_object(''Date'', to_char(d.day, ''DD.MM.YYYY''), ''Rate'', r.rate)\n                          order by d.day), ''[]''::jsonb)\nfrom (select upper(btrim(\u0023code::text)) as code,\n             least(greatest(coalesce(nullif(left(regexp_replace(\u0023days::text, ''[^0-9]'', '''', ''g''), 2), '''')::int, 7), 1), 31) as days,\n             (now() at time zone ''Asia/Tashkent'')::date as today) as p\n         cross join lateral generate_series(p.today - (p.days - 1), p.today, interval ''1 day'') as d(day)\n         cross join lateral (select c.rate\n                             from project.ti_currency_rates c\n                             where c.currency = p.code\n                               and c.rate_date <= d.day::date\n                             order by c.rate_date desc\n                             limit 1) as r"}'),
                            (20, '_body', 'js_eval_handler',
                             '{"js_eval": "{\"code\":\"return JSON.parse(variables.r.value)\",\"es5\":\"return (function(){return JSON.parse(variables.r.value)})();\"}"}'))
    as s(sort_order, alias, handler, attributes)
where e.method = 'GET'
  and e.path = 'v1/currency-service/history'
  and not exists (select 1 from api_stages x where x.endpoint_id = e.id);

commit;

-- Проверка: одна строка, auth_handler пустой, stages = 2
select e.id, e.method, e.path, e.auth_handler, e.state, count(s.id) as stages
from api_endpoints e
         left join api_stages s on s.endpoint_id = e.id
where e.path = 'v1/currency-service/history'
group by e.id, e.method, e.path, e.auth_handler, e.state;
