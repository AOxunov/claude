"""Генератор P04-Platon-покупка-карты.sql (база platon).

  python -I tools/gen_p04.py P04-Platon-покупка-карты.sql

Подстановки платформы (#field, $user) внутри JSON стадий пишутся JSON-escape-ом, чтобы DataGrip не
принял их за свои параметры. Как в gen_p02.py и gen_p03.py.
"""
import json
import re
import sys

BS = chr(92)
OUT = sys.argv[1]
GROUP_APP = 'Bonus cards app (Mutalib)'
GROUP_RP = 'Bonus cards RealPay (Mutalib)'
CB = 'v1/ti/real-pay/callback/'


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


def callback(alias, sql):
    return [(10, alias, 'sql_select', sql_stage(sql, 'object')), (20, '_body', 'js_eval_handler', js_parse(alias))]


# (method, path, auth, has_transaction, group, note, [(sort, alias, handler, attributes)])
ENDPOINTS = [
    ('POST', 'v1/ti/bonus/card/buy', 'bearer', True, GROUP_APP,
     'Бонусные карты, приложение: заказ карты — платёж на кассу Realsoft в тийинах и карта PENDING (code, referrer_id)',
     [(10, '_body', 'sql_select', sql_stage(
         'select * from project.ti_bonus_app_card_buy($user.id::uuid, #code::text, #referrer_id::text)', 'map'))]),

    ('POST', CB + 'info', 'basic', False, GROUP_RP,
     'Бонусные карты: callback RealPay info кассы Realsoft — можно ли оплатить заказ карты',
     callback('res', 'select project.ti_bonus_rp_info(#body.payment_id::text, #kassa_id::text, #amount::text)')),

    ('POST', CB + 'payment', 'basic', True, GROUP_RP,
     'Бонусные карты: callback RealPay payment кассы Realsoft — IN_PROGRESS, SUCCESS (карта активна), ERROR',
     callback('res', 'select project.ti_bonus_rp_payment(#transaction_id::text, #time::text, #kassa_id::text, #amount::text,\n'
                     '                                   #status::text, #description::text, #payment_type::text,\n'
                     '                                   #body.payment_id::text)')),

    ('GET', CB + 'check-status', 'basic', False, GROUP_RP,
     'Бонусные карты: callback RealPay check-status кассы Realsoft',
     callback('res', 'select project.ti_bonus_rp_check_status(#transaction_id::text)')),

    ('PUT', CB + 'cancel', 'basic', True, GROUP_RP,
     'Бонусные карты: callback RealPay cancel кассы Realsoft — возврат, если средствами карты не пользовались',
     callback('res', 'select project.ti_bonus_rp_cancel(#transaction_id::text)')),

    ('GET', CB + 'reconciliation', 'basic', False, GROUP_RP,
     'Бонусные карты: callback RealPay reconciliation кассы Realsoft — платежи за карты за период',
     callback('res', 'select project.ti_bonus_rp_reconciliation(#from_date::text, #to_date::text)')),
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
-- Platon, 02.12.2026 (P04): бонусные карты — покупка карты и callback-и кассы Realsoft.
--
-- База — platon, не microservice. Сначала в microservice должна быть миграция
-- 09-Покупка-карты-и-касса-Realsoft.sql: стадии вызывают её функции.
--
-- Эндпоинты ({n_end}, стадий {n_stages}):
""" + '\n'.join(x.rstrip() for x in lines) + f"""
--
-- Покупка в приложении:
--   1. GET  v1/ti/bonus/card-types — цена (P03).
--   2. POST v1/ti/bonus/card/buy (code: X2 / X5 / X10, referrer_id — кто привёл, необязательно):
--      payment_id, kassa_id и amount (тийины). reason не пустой — заказа нет: NO_KASSA (касса карт не
--      вписана или у неё нет строки в merchant с объектом), NO_OWNER (у объекта кассы нет владельца),
--      NO_RATE, BAD_TYPE, NO_USER.
--   3. RealPay SDK: kassa_id, payment_id и ровно amount.
--   4. RealPay вызывает v1/ti/real-pay/callback/* (адрес кассы Realsoft): SUCCESS активирует карту.
--   5. GET  v1/ti/bonus/my-cards — карта с номером (P03).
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
-- перед именем) в JSON записаны escape-ами \\u0023, \\u0024, в базе это обычные символы. Ответ собирает
-- SQL-функция (jsonb), JS-стадия _body делает JSON.parse, как в P02 и P03.
-- =====================================================================================
"""

sql = header + f"""
begin;

-- 1. Эндпоинты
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

-- Проверка 1: {n_end} эндпоинтов, всего {n_stages} стадий; callback-и — basic, покупка — bearer
select e.id, e.method, e.path, e.auth_handler, e.has_transaction, count(s.id) as stages
from api_endpoints e
         left join api_stages s on s.endpoint_id = e.id
where e.path in ({paths})
group by e.id, e.method, e.path, e.auth_handler, e.has_transaction
order by e.path, e.method;

-- Проверка 2: стадии как их прочтёт платформа — решётки и доллары на месте
select e.path, s.sort_order, s.alias, s.handler, coalesce(s.attributes ->> 'sql', s.attributes ->> 'js_eval') as body
from api_endpoints e
         join api_stages s on s.endpoint_id = e.id
where e.path in ({paths})
order by e.path, e.method, s.sort_order;
"""

with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
    f.write(sql)
print('written', OUT, 'endpoints', n_end, 'stages', n_stages)
