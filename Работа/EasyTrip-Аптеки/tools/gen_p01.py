"""Генератор P01-Platon-API-аптеки.sql (база platon): два открытых GET-эндпоинта раздела «Аптеки».

  python -I tools/gen_p01.py P01-Platon-API-аптеки.sql

Подстановки платформы (#поле) внутри JSON стадий пишутся JSON-escape-ом, чтобы DataGrip не принял их
за свои параметры, — как в бонусных картах и переводчике. Считает всё SQL-функция из 01-DDL.sql,
стадия _body только разбирает её jsonb.
"""
import json
import re
import sys

BS = chr(92)
OUT = sys.argv[1]
GROUP = 'Pharmacy (Mutalib)'


def esc(s):
    """JSON-строка; символы подстановок — escape-ом."""
    j = json.dumps(s, ensure_ascii=False)
    j = re.sub(r'(?<!:):(?=[A-Za-z_])', lambda m: BS + 'u003a', j)
    j = re.sub(r'#(?=[A-Za-z_])', lambda m: BS + 'u0023', j)
    return re.sub(r'\$(?=[A-Za-z_])', lambda m: BS + 'u0024', j)


def sql_stage(sql):
    return '{"datasource": "project", "sql_result_type": "object", "sql": %s}' % esc(sql)


def js_parse(alias):
    js = {'code': 'return JSON.parse(variables.%s.value)' % alias,
          'es5': 'return (function(){return JSON.parse(variables.%s.value)})();' % alias}
    return '{"js_eval": %s}' % esc(json.dumps(js, ensure_ascii=False, separators=(',', ':')))


# (путь, заметка, SQL). Открытые, без кэша: ответ зависит от места и времени
ENDPOINTS = [
    ('v1/ti/pharmacy/nearest',
     'Аптеки рядом (lat, lng) или по запросу (q: название, улица, город). filters через запятую: open, all_day, delivery, near; '
     'limit до 100; locale',
     'select project.ti_pharmacy_nearest(#lat::text, #lng::text, #q::text, #filters::text, #limit::text, #locale::text)'),
    ('v1/ti/pharmacy/medicines',
     'Поиск лекарства (q: название, вещество, зарубежная марка): нужен ли рецепт, формы, цены. filters: otc; limit до 50; locale',
     'select project.ti_pharmacy_medicines(#q::text, #filters::text, #limit::text, #locale::text)'),
]


def q(s):
    return "'" + s.replace("'", "''") + "'"


paths = ', '.join(q(e[0]) for e in ENDPOINTS)
end_rows = ["(%d, %s, %s)" % (i, q(p), q(note)) for i, (p, note, _) in enumerate(ENDPOINTS, 1)]
stage_rows = []
for p, _, sql in ENDPOINTS:
    for sort, alias, handler, attrs in ((10, 'r', 'sql_select', sql_stage(sql)), (20, '_body', 'js_eval_handler', js_parse('r'))):
        json.loads(attrs)                                             # JSON валиден
        stage_rows.append('(%d, %s, %d, %s, %s,\n                       %s)' % (len(stage_rows) + 1, q(p), sort, q(alias), q(handler), q(attrs)))

SQL = f"""-- =====================================================================================
-- Platon, 25.12.2026 (P01): аптеки easy-trip — 2 эндпоинта, 4 стадии, группа «{GROUP}».
--
-- База — platon, не microservice. Сначала в microservice — 01-DDL.sql, 02-Аптеки.sql и
-- 03-Лекарства.sql: стадии вызывают их функции.
--
--   GET v1/ti/pharmacy/nearest     открыт
--   GET v1/ti/pharmacy/medicines   открыт
--
-- Ответы:
--   nearest    {{located, total, unknown_hours, has_delivery, items: [{{id, name, rating, address, area, lat, lng,
--               distance, phone, delivery, status, all_day, hours, opens, opens_in}}]}};
--              located = false — места посетителя нет, считали от центра Ташкента, distance пустой;
--              unknown_hours — сколько рядом аптек без часов: фильтр open их не показывает;
--              has_delivery — есть ли вообще аптеки с доставкой (кнопка на странице);
--              status: open, closed, unknown; opens и opens_in — когда откроется и через сколько дней
--   medicines  {{total, similar, items: [{{id, name, dispensing, substance, forms, shop, limit}}]}};
--              similar = true — точного нет, предложено похожее; dispensing: otc, rx, both;
--              shop и limit — цены сети и предельные: {{from, to, count, date, chain, packs: [{{pack, country, price}}]}}
--
-- Запуск: DataGrip, консоль на базе platon → весь файл (Ctrl+A, Ctrl+Enter). Повторный запуск ничего
-- не задвоит. Генератор — tools/gen_p01.py, проверка — tools/emu_ph.py.
-- =====================================================================================

begin;

-- 1. Эндпоинты: id — отрицательные, ниже текущего минимума
insert into api_endpoints (id, state, version, created_at, attributes, method, path, auth_handler,
                           has_transaction, group_by, result_cached_seconds, note)
select (select least(min(id), 0) from api_endpoints) - row_number() over (order by v.ord),
       1, 1, now(), '{{}}', 'GET', v.path, null, false, {q(GROUP)}, 0, v.note
from (values {(',' + chr(10) + '             ').join(end_rows)})
         as v(ord, path, note)
where not exists (select 1 from api_endpoints e where e.method = 'GET' and e.path = v.path);

-- 2. Стадии
insert into api_stages (id, endpoint_id, sort_order, alias, handler, serialize_result, state, version, created_at,
                        attributes)
select (select least(min(id), 0) from api_stages) - row_number() over (order by s.ord),
       e.id, s.sort_order, s.alias, s.handler, true, 1, 1, now(), s.attributes::json
from api_endpoints e
         join (values {(',' + chr(10) + '                      ').join(stage_rows)})
    as s(ord, path, sort_order, alias, handler, attributes) on e.method = 'GET' and s.path = e.path
where not exists (select 1 from api_stages x where x.endpoint_id = e.id);

commit;

-- Проверка: 4 строки, у nearest и medicines по две стадии, решётки в SQL на месте
select e.id, e.path, e.auth_handler, s.sort_order, s.alias, s.handler,
       coalesce(s.attributes ->> 'sql', s.attributes ->> 'js_eval') as body
from api_endpoints e
         join api_stages s on s.endpoint_id = e.id
where e.path in ({paths})
order by e.path, s.sort_order;
"""

with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
    f.write(SQL)
print('written', OUT)
