"""Генератор P03-Platon-приложение.sql (база platon).

  python -I tools/gen_p03.py P03-Platon-приложение.sql

Подстановки платформы (:alias, #field, $user) внутри JSON стадий пишутся JSON-escape-ом, чтобы
DataGrip не принял их за свои параметры. Как в gen_p02.py.
"""
import json
import re
import sys

BS = chr(92)
OUT = sys.argv[1]
GROUP = 'Bonus cards app (Mutalib)'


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


U = '$user.id::uuid'

# (method, path, has_transaction, note, [(sort, alias, handler, attributes)])
ENDPOINTS = [
    ('GET', 'v1/ti/bonus/card-types', False,
     'Бонусные карты, приложение: типы карт и цена в сумах (locale)',
     [(10, '_body', 'sql_select', sql_stage('select * from project.ti_bonus_app_card_types(#locale::varchar)', 'list'))]),

    ('GET', 'v1/ti/bonus/my-cards', True,
     'Бонусные карты, приложение: мои карты и остатки (locale)',
     [(10, 'cards', 'sql_select', sql_stage('select project.ti_bonus_app_my_cards(%s, #locale::varchar)' % U, 'object')),
      (20, '_body', 'js_eval_handler', js_parse('cards'))]),

    ('GET', 'v1/ti/bonus/card-history', False,
     'Бонусные карты, приложение: движения по моим картам (card_id, page, size, locale)',
     [(10, 'history', 'sql_select', sql_stage(
         'select project.ti_bonus_app_card_history(%s, #card_id::text, #page::text, #size::text, #locale::varchar)' % U, 'object')),
      (20, '_body', 'js_eval_handler', js_parse('history'))]),

    ('GET', 'v1/ti/bonus/draws', False,
     'Бонусные карты, приложение: проведённые розыгрыши (id, audience, kind, winners, page, size, locale)',
     [(10, 'draws', 'sql_select', sql_stage(
         'select project.ti_bonus_app_draws(%s, #id::text, #audience::varchar, #kind::varchar, #winners::text,\n'
         '                                  #page::text, #size::text, #locale::varchar)' % U, 'object')),
      (20, '_body', 'js_eval_handler', js_parse('draws'))]),

    ('GET', 'v1/ti/bonus/discount', False,
     'Бонусные карты, приложение: какая будет скидка в этом объекте, ничего не резервирует (place_id, amount — тийины)',
     [(10, '_body', 'sql_select', sql_stage(
         'select * from project.ti_bonus_app_discount(%s, #place_id::text, #amount::text)' % U, 'map'))]),

    ('POST', 'v1/ti/bonus/discount/apply', True,
     'Бонусные карты, приложение: применить скидку к своему новому платежу — после payment/create, до RealPay (payment_id)',
     [(10, '_body', 'sql_select', sql_stage(
         'select * from project.ti_bonus_app_discount_apply(%s, #payment_id::text)' % U, 'map'))]),
]


def q(s):
    return "'" + s.replace("'", "''") + "'"


n_end = len(ENDPOINTS)
n_stages = sum(len(e[4]) for e in ENDPOINTS)
paths = ', '.join(q(e[1]) for e in ENDPOINTS)

end_rows = ['(%d, %s, %s, %s, %s)' % (i, q(method), q(path), 'true' if tx else 'false', q(note))
            for i, (method, path, tx, note, _) in enumerate(ENDPOINTS, 1)]
stage_rows = []
k = 0
for method, path, tx, note, stages in ENDPOINTS:
    for sort, alias, handler, attrs in stages:
        k += 1
        json.loads(attrs)  # JSON валиден
        stage_rows.append('(%d, %s, %s, %d, %s, %s,\n                       %s)'
                          % (k, q(method), q(path), sort, q(alias), q(handler), q(attrs)))
lines = ['--   %-5s %-30s %s' % (e[0], e[1], 'транзакция' if e[2] else '') for e in ENDPOINTS]

header = f"""-- =====================================================================================
-- Platon, 30.11.2026 (P03): бонусные карты — API приложения.
--
-- База — platon, не microservice. Сначала в microservice должна быть миграция
-- 08-Тийины-и-API-приложения.sql: стадии вызывают её функции.
--
-- Эндпоинты ({n_end}, стадий {n_stages}), все — bearer, пользователь из токена:
""" + '\n'.join(x.rstrip() for x in lines) + f"""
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
--   * подстановки платформы (решётка, доллар перед именем) в JSON записаны escape-ами \\u0023, \\u0024,
--     чтобы DataGrip не принял их за свои параметры. В базе это обычные символы — их покажет
--     проверка в конце файла;
--   * ответ со вложенными данными — как у v1/hotels: SQL-стадия отдаёт jsonb, JS-стадия _body делает
--     JSON.parse(variables.cards.value);
--   * has_transaction = true у тех, кто пишет: discount/apply и my-cards (догоняет начисления и
--     сгорания, если они уже подошли).
-- =====================================================================================
"""

sql = header + f"""
begin;

-- 1. Эндпоинты
insert into api_endpoints (id, state, version, created_at, attributes, method, path, auth_handler,
                           has_transaction, group_by, result_cached_seconds, note)
select (select least(min(id), 0) from api_endpoints) - row_number() over (order by v.ord),
       1, 1, now(), '{{}}', v.method, v.path, 'bearer', v.tx, {q(GROUP)}, 0, v.note
from (values {(',' + chr(10) + '             ').join(end_rows)})
         as v(ord, method, path, tx, note)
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

-- Проверка 1: {n_end} эндпоинтов, всего {n_stages} стадий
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
