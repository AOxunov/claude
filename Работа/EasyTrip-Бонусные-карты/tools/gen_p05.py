"""Генератор P05-Platon-покупка-нескольких-карт.sql (база platon).

  python -I tools/gen_p05.py P05-Platon-покупка-нескольких-карт.sql

Подстановки платформы (#field, $user) внутри JSON стадий пишутся JSON-escape-ом, чтобы DataGrip не
принял их за свои параметры. Как в gen_p02.py – gen_p04.py.
"""
import json
import re
import sys

BS = chr(92)
OUT = sys.argv[1]
GROUP_APP = 'Bonus cards app (Mutalib)'


def esc(s):
    """JSON-строка; символы подстановок — escape-ом."""
    j = json.dumps(s, ensure_ascii=False)
    j = re.sub(r'(?<!:):(?=[A-Za-z_])', lambda m: BS + 'u003a', j)
    j = re.sub(r'#(?=[A-Za-z_])', lambda m: BS + 'u0023', j)
    j = re.sub(r'\$(?=[A-Za-z_])', lambda m: BS + 'u0024', j)
    return j


def sql_stage(sql, rtype):
    return '{"datasource": "project", "sql_result_type": %s, "sql": %s}' % (json.dumps(rtype), esc(sql))


def js_parse(alias):
    code = 'return JSON.parse(variables.%s.value)' % alias
    es5 = 'return (function(){return JSON.parse(variables.%s.value)})();' % alias
    return '{"js_eval": %s}' % esc(json.dumps({'code': code, 'es5': es5}, ensure_ascii=False, separators=(',', ':')))


# (method, path, auth, has_transaction, group, note, [(sort, alias, handler, attributes)])
ENDPOINTS = [
    ('POST', 'v1/ti/bonus/cards/buy', 'bearer', True, GROUP_APP,
     'Бонусные карты, приложение: заказ нескольких карт одним платежом — платёж на кассу Realsoft в тийинах и '
     'по карте PENDING на каждую (items: [{code, quantity}], или code и quantity; referrer_id)',
     [(10, 'buy', 'sql_select', sql_stage(
         'select project.ti_bonus_app_cards_buy($user.id::uuid, #items::text, #code::text, #quantity::text,\n'
         '                                      #referrer_id::text)', 'object')),
      (20, '_body', 'js_eval_handler', js_parse('buy'))]),
]


def q(s):
    return "'" + s.replace("'", "''") + "'"


n_end = len(ENDPOINTS)
n_stages = sum(len(e[6]) for e in ENDPOINTS)
paths = ', '.join(q(e[1]) for e in ENDPOINTS)

end_rows = ['(%d, %s, %s, %s, %s, %s, %s)' % (i, q(method), q(path), q(auth), 'true' if tx else 'false', q(grp), q(note))
            for i, (method, path, auth, tx, grp, note, _) in enumerate(ENDPOINTS, 1)]
stage_rows = []
k = 0
for method, path, auth, tx, grp, note, stages in ENDPOINTS:
    for sort, alias, handler, attrs in stages:
        k += 1
        json.loads(attrs)  # JSON валиден
        stage_rows.append('(%d, %s, %s, %d, %s, %s,\n                       %s)'
                          % (k, q(method), q(path), sort, q(alias), q(handler), q(attrs)))
lines = ['--   %-5s %-38s %-6s %s' % (e[0], e[1], e[2], 'транзакция' if e[3] else '') for e in ENDPOINTS]

header = f"""-- =====================================================================================
-- Platon, 14.12.2026 (P05): бонусные карты — покупка нескольких карт одним платежом.
--
-- База — platon, не microservice. Сначала в microservice должна быть миграция
-- 10-Покупка-нескольких-карт.sql: стадия вызывает её функцию.
--
-- Эндпоинты ({n_end}, стадий {n_stages}):
""" + '\n'.join(x.rstrip() for x in lines) + f"""
--
-- Покупка в приложении — как одной карты (P04), только шаг 2 другой:
--   1. GET  v1/ti/bonus/card-types — цены (P03) и пределы заказа order_max_count, order_max_uzs (после 10).
--   2. POST v1/ti/bonus/cards/buy:
--        items       — что купить: [{{"code": "X2", "quantity": 2}}, {{"code": "X5"}}] (quantity по умолчанию 1)
--                      или просто коды ["X2", "X2", "X5"]; одинаковые коды складываются; строка с quantity 0
--                      пропускается — корзину можно прислать целиком;
--        code, quantity — то же для одного типа, если items нет: {{"code": "X2", "quantity": 3}};
--        referrer_id — кто привёл, необязательно.
--      Ответ: payment_id, kassa_id, amount (тийины, вся сумма), count (сколько карт), price_usd и price_uzs
--      (весь заказ), rate, rate_date, items (code, quantity, цена одной карты price_usd и price_uzs,
--      card_ids). reason не пустой — заказа нет: NO_USER, NO_ITEMS, BAD_ITEMS, BAD_QUANTITY, BAD_TYPE,
--      TOO_MANY (карт больше card_order_max_count), NO_KASSA, NO_OWNER, NO_RATE, TOO_MUCH (сумма больше
--      card_order_max_amount — касса Realsoft больше не примет).
--   3. POST v1/ti/real-pay/auth/sdk — токен RealPay SDK для кассы Realsoft (P04).
--   4. RealPay SDK с этим токеном: kassa_id, payment_id и ровно amount — один платёж за весь заказ.
--   5. RealPay вызывает v1/ti/real-pay/callback/* (P04): в чеке строка на каждую карту, SUCCESS
--      активирует все карты заказа, возврат — только всего заказа.
--   6. GET  v1/ti/bonus/my-cards — карты с номерами (P03).
-- card/buy (одна карта, P04) остаётся как есть.
--
-- Запуск: DataGrip, консоль на базе platon → весь файл (Ctrl+A, Ctrl+Enter). Повторный запуск
-- ничего не задвоит: эндпоинт с тем же методом и путём пропускается.
--
-- Как устроено: id — отрицательные, ниже текущего минимума; подстановки платформы (решётка, доллар
-- перед именем) в JSON записаны escape-ами \\u0023, \\u0024, в базе это обычные символы. Ответ собирает
-- SQL-функция (jsonb), JS-стадия _body делает JSON.parse, как в P03 и P04. items приходит в SQL текстом
-- JSON, как массивы в боевых v2/hotels и в P02.
-- =====================================================================================
"""

sql = header + f"""
begin;

-- 1. Эндпоинт
insert into api_endpoints (id, state, version, created_at, attributes, method, path, auth_handler,
                           has_transaction, group_by, result_cached_seconds, note)
select (select least(min(id), 0) from api_endpoints) - row_number() over (order by v.ord),
       1, 1, now(), '{{}}', v.method, v.path, v.auth, v.tx, v.grp, 0, v.note
from (values {(',' + chr(10) + '             ').join(end_rows)})
         as v(ord, method, path, auth, tx, grp, note)
where not exists (select 1 from api_endpoints e where e.method = v.method and e.path = v.path);

-- 2. Стадии
insert into api_stages (id, endpoint_id, sort_order, alias, handler, serialize_result, state, version, created_at,
                        attributes)
select (select least(min(id), 0) from api_stages) - row_number() over (order by s.ord),
       e.id, s.sort_order, s.alias, s.handler, true, 1, 1, now(), s.attributes::json
from api_endpoints e
         join (values {(',' + chr(10) + '                      ').join(stage_rows)})
    as s(ord, method, path, sort_order, alias, handler, attributes) on s.method = e.method and s.path = e.path
where not exists (select 1 from api_stages x where x.endpoint_id = e.id);

commit;

-- Проверка 1: {n_end} эндпоинт, {n_stages} стадии; bearer, транзакция
select e.id, e.method, e.path, e.auth_handler, e.has_transaction, count(s.id) as stages
from api_endpoints e
         left join api_stages s on s.endpoint_id = e.id
where e.path in ({paths})
group by e.id, e.method, e.path, e.auth_handler, e.has_transaction
order by e.path, e.method;

-- Проверка 2: стадии как их прочтёт платформа — решётки и доллар на месте
select e.path, s.sort_order, s.alias, s.handler, coalesce(s.attributes ->> 'sql', s.attributes ->> 'js_eval') as body
from api_endpoints e
         join api_stages s on s.endpoint_id = e.id
where e.path in ({paths})
order by e.path, e.method, s.sort_order;
"""

with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
    f.write(sql)
print('written', OUT, 'endpoints', n_end, 'stages', n_stages)
