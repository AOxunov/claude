"""Сценарий P05 на локальных копиях: заказ нескольких карт (cards/buy) через стадии platon, оплата
callback-ами кассы Realsoft (P04), возврат и два одновременных нажатия.

  python -I emu_p05.py <emu.py> <папка для временных файлов> [база platon] [база microservice]

Базы по умолчанию — pl_check (platon с P04 и P05) и ms_check (microservice с 08, 09 и 10). Копии
одноразовые: сценарий пишет в microservice платежи, карты и мерчанта.
"""
import json
import os
import re
import subprocess
import sys
import time

emu_path, work = sys.argv[1:3]
db_pl = sys.argv[3] if len(sys.argv) > 3 else 'pl_check'
db_ms = sys.argv[4] if len(sys.argv) > 4 else 'ms_check'

src = open(emu_path, encoding='utf-8').read()
src = src[:src.rindex('\nmain()')]
saved = sys.argv
sys.argv = ['emu', work]
ns = {'__name__': 'emu'}
exec(compile(src, 'emu.py', 'exec'), ns)
sys.argv = saved
orig = ns['psql']
ns['psql'] = lambda db, sql: orig({'platon': db_pl, 'microservice': db_ms}[db], sql)
psql, emu_call, check = ns['psql'], ns['call'], ns['check']

rows = psql('platon', """
select json_agg(json_build_object(
        'method', e.method, 'path', e.path, 'auth', e.auth_handler, 'tx', e.has_transaction,
        'stages', (select json_agg(json_build_object('sort', s.sort_order, 'alias', s.alias, 'handler', s.handler,
                                                     'attributes', s.attributes, 'cond', s.access_condition,
                                                     'state', s.state, 'ser', s.serialize_result)
                                   order by s.sort_order)
                   from api_stages s where s.endpoint_id = e.id)))
from api_endpoints e
where e.state = 1
  and (e.path like 'v1/ti/real-pay/callback/%' or e.path like 'v1/ti/bonus/%' or e.id in (67, -103, -106));
""").strip()
eps = {(x['method'], x['path']): x for x in json.loads(rows)}

TOURIST = '00000000-0000-4000-8000-000000000d01'
TOURIST2 = '00000000-0000-4000-8000-000000000d02'
TOURIST3 = '00000000-0000-4000-8000-000000000d05'
OWNER = '00000000-0000-4000-8000-000000000d03'
RS_OWNER = '00000000-0000-4000-8000-000000000d04'
HOTEL = '00000000-0000-4000-8000-000000000dd1'
RS_PLACE = '00000000-0000-4000-8000-000000000dd2'
KASSA = 'TEST-EMU10-REALSOFT'
CB = 'v1/ti/real-pay/callback/'
APP = 'v1/ti/bonus/'
X2, X5, X10 = 25300900, 63252200, 126504300


def call(method, path, params=None, user=None):
    body, log, err = emu_call(eps, method, path, params, {'id': user, 'username': 'emu'} if user else {})
    return body, err


def ms(sql):
    return psql('microservice', sql).strip()


def buy(params, user=TOURIST):
    return call('POST', APP + 'cards/buy', params, user)


def payment(pay, amount, status, tx, kassa=KASSA, path=CB + 'payment'):
    return call('POST', path, {'transaction_id': tx, 'time': '2026-12-14 12:00:00', 'kassa_id': kassa, 'amount': amount,
                               'status': status, 'description': None, 'payment_type': 'PAYMENT', 'body': {'payment_id': pay}})


def info(pay, amount, kassa=KASSA):
    return call('POST', CB + 'info', {'amount': amount, 'kassa_id': kassa, 'body': {'payment_id': pay}})


def at_once(user, items):
    """Два одновременных заказа одного пользователя: первый держит транзакцию 2 секунды."""
    q = "select project.ti_bonus_app_cards_buy('%s', '%s') ->> 'payment_id';\n" % (user, json.dumps(items))
    fa, fb = os.path.join(work, 'emu_a.sql'), os.path.join(work, 'emu_b.sql')
    with open(fa, 'w', encoding='utf-8', newline='\n') as f:
        f.write('begin;\n' + q + 'select pg_sleep(2);\ncommit;\n')
    with open(fb, 'w', encoding='utf-8', newline='\n') as f:
        f.write(q)
    cmd = [ns['PSQL'], '-d', db_ms, '-X', '-q', '-At', '-v', 'ON_ERROR_STOP=1', '-f']
    a = subprocess.Popen(cmd + [fa], env=ns['ENV'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    time.sleep(0.7)
    t0 = time.time()
    b = subprocess.run(cmd + [fb], env=ns['ENV'], capture_output=True)
    waited = time.time() - t0
    out_a = a.communicate()[0].decode()
    uuid = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
    ids = re.findall(uuid, out_a) + re.findall(uuid, b.stdout.decode())
    return ids, waited


def main():
    print('эндпоинтов из platon:', len(eps), ' стадий:', sum(len(x['stages']) for x in eps.values()))
    ep = eps.get(('POST', APP + 'cards/buy'))
    check(ep is not None and ep['auth'] == 'bearer' and ep['tx'] is True and len(ep['stages']) == 2,
          'cards/buy: bearer, транзакция, 2 стадии')

    ms("""
create schema if not exists auth;
create table if not exists auth.pa_auth_users (id uuid primary key, username varchar(255), full_name varchar(255),
                                               mobile_phone varchar(255), state smallint default 1);
insert into auth.pa_auth_users (id, username, full_name, mobile_phone) values ('%(t)s', 'emu-d01', 'Karimov Aziz', '998901112233')
on conflict do nothing;
insert into project.ti_currency_rates (currency, rate_date, rate, source)
values ('USD', (now() at time zone 'Asia/Tashkent')::date, 12650.43, 'TEST')
on conflict (currency, rate_date) do update set rate = excluded.rate;
insert into project.places (id, place_type, name_uz, card_discount_percentage, state, moderator_status, user_id)
values ('%(h)s', 'HOTEL', 'E10 mehmonxona', 10, 1, 'ACCEPTED', '%(w)s') on conflict do nothing;
insert into project.merchant (place_id, kassa_id, state, name, tin_or_pinfl)
values ('%(h)s', 'TEST-EMU10-HOTEL', 1, 'hotel', 123456789);
insert into project.places (id, place_type, name_uz, card_discount_percentage, state, moderator_status, user_id)
values ('%(r)s', 'FINANCE', 'E10 REALSOFT', 0, 1, 'CREATED', '%(ro)s') on conflict do nothing;
insert into project.merchant (place_id, kassa_id, state, name, brand_name, tin_or_pinfl, spic, package_code, vat_percent)
values ('%(r)s', '%(k)s', 1, 'Realsoft', 'Realsoft', 301234567, '12345678901234567', '7654321', 12);
update project.ti_bonus_settings set value = '%(k)s' where code = 'card_kassa_id';
""" % {'t': TOURIST, 'w': OWNER, 'h': HOTEL, 'k': KASSA, 'r': RS_PLACE, 'ro': RS_OWNER})

    print('== card-types: пределы заказа для корзины')
    t, err = call('GET', APP + 'card-types', {'locale': 'ru'}, TOURIST)
    check(err is None and [x['code'] for x in t] == ['X2', 'X5', 'X10']
          and all(x['order_max_count'] == 10 and x['order_max_uzs'] == 1500000 for x in t),
          'card-types через стадию P03: у каждого типа order_max_count 10 и order_max_uzs 1 500 000', (t, err))

    print('== отказы: тело запроса как из приложения')
    for params, reason, label in (
            ({}, 'NO_ITEMS', 'пустое тело'),
            ({'items': []}, 'NO_ITEMS', 'items: []'),
            ({'items': {'code': 'X2'}}, 'BAD_ITEMS', 'items — объект, не массив'),
            ({'items': 'X2'}, 'BAD_ITEMS', 'items — строка, не JSON'),
            ({'items': [{'code': 'X7', 'quantity': 1}]}, 'BAD_TYPE', 'неизвестная карта'),
            ({'items': [{'code': 'X10', 'quantity': 0}, {'code': 'X5', 'quantity': 0}, {'code': 'X2', 'quantity': 0}]},
             'NO_ITEMS', 'все счётчики корзины на нуле'),
            ({'items': [{'code': 'X2', 'quantity': -1}]}, 'BAD_QUANTITY', 'quantity −1'),
            ({'code': 'X2', 'quantity': 'uch'}, 'BAD_QUANTITY', 'quantity текстом'),
            ({'code': 'X2', 'quantity': 11}, 'TOO_MANY', '11 карт'),
            ({'items': [{'code': 'X10', 'quantity': 2}]}, 'TOO_MUCH', '2 × X10 — дороже 150 000 000 тийинов')):
        b, err = buy(params)
        check(err is None and b['reason'] == reason and b['payment_id'] is None and b['items'] is None,
              'cards/buy, %s — %s' % (label, reason), (b, err))
    b, err = buy({'items': [{'code': 'X2'}]}, None)
    check(err is None and b['reason'] == 'NO_USER', 'cards/buy без пользователя — NO_USER', (b, err))
    check(ms("select count(*) from project.realpay_transaction where user_id = '%s';" % TOURIST) == '0', 'платежей не создано')

    print('== заказ X2 × 2 и X5')
    b, err = buy({'items': [{'code': 'X2', 'quantity': 2}, {'code': 'x5'}], 'referrer_id': TOURIST2})
    amount = 2 * X2 + X5
    check(err is None and b['reason'] is None and b['kassa_id'] == KASSA and b['amount'] == amount and isinstance(b['amount'], int)
          and b['count'] == 3 and b['price_usd'] == 90 and b['price_uzs'] == 1138540 and b['rate'] == 12650.43,
          'cards/buy: 113 854 000 тийинов за 3 карты, $90', (b, err))
    check([(i['code'], i['quantity'], i['price_usd'], i['price_uzs'], len(i['card_ids'])) for i in b['items']]
          == [('X2', 2, 20, 253009, 2), ('X5', 1, 50, 632522, 1)], 'позиции: X2 × 2 и X5 × 1 с id карт', b['items'])
    pay = b['payment_id']
    check(ms("select count(*) || '|' || bool_and(status = 'PENDING' and referrer_user_id = '%s') from project.ti_bonus_cards "
             "where payment_id = '%s';" % (TOURIST2, pay)) == '3|true', 'в базе 3 карты PENDING на один платёж, кто привёл — у всех')
    b2, err = buy({'items': ['X5', 'X2', 'x2']})
    check(err is None and b2['payment_id'] == pay and b2['items'] == b['items'], 'повторное нажатие (коды строками) — тот же заказ', (b2, err))
    b3, err = buy({'items': json.dumps([{'code': 'X2', 'quantity': 2}, {'code': 'X5', 'quantity': 1}])})
    check(err is None and b3['payment_id'] == pay, 'items строкой с JSON — тот же заказ', (b3, err))
    b4, err = buy({'code': 'X2', 'quantity': '2'})
    check(err is None and b4['payment_id'] != pay and b4['amount'] == 2 * X2 and b4['count'] == 2,
          'code и quantity без items — заказ X2 × 2, отдельный', (b4, err))
    b5, err = call('POST', APP + 'card/buy', {'code': 'X2'}, TOURIST)
    check(err is None and b5['payment_id'] not in (pay, b4['payment_id']) and b5['amount'] == X2, 'card/buy одной карты работает как раньше', (b5, err))

    print('== корзина как на экране: X10 — 1, X5 и X2 — 0')
    b7, err = buy({'items': [{'code': 'X10', 'quantity': 1}, {'code': 'X5', 'quantity': 0}, {'code': 'X2', 'quantity': 0}]}, TOURIST3)
    check(err is None and b7['reason'] is None and b7['amount'] == X10 and b7['count'] == 1
          and [(i['code'], i['quantity'], len(i['card_ids'])) for i in b7['items']] == [('X10', 1, 1)],
          'cards/buy: заказ одной X10, строки с 0 пропущены', (b7, err))
    b8, err = buy({'items': ['X10']}, TOURIST3)
    check(err is None and b8['payment_id'] == b7['payment_id'], 'та же корзина без нулей — тот же заказ', (b8, err))

    print('== чек и оплата заказа')
    r, err = info(pay, X2)
    check(err is None and r['response_code'] == -3, 'info с ценой одной карты — −3', (r, err))
    r, err = info(pay, amount)
    items = (r or {}).get('ofd', {}).get('items', [])
    check(err is None and r['response_code'] == 0
          and r['additional'] == {'product_name': 'Easy-trip: X2 chegirma kartasi (2 ta), X5 chegirma kartasi'}
          and [(x['name'], x['price'], x['vat'], x['amount']) for x in items]
          == [('Easy-trip X2 chegirma kartasi', X2, 2710811, 1)] * 2 + [('Easy-trip X5 chegirma kartasi', X5, 6777021, 1)]
          and r['ofd']['extra_info'] == {'phone_number': '998901112233'},
          'info: 0, в чеке строка на каждую карту, НДС у каждой', (r, err))
    r, err = payment(pay, amount, 'IN_PROGRESS', 'RS10-1')
    check(err is None and r['response_code'] == 0 and r['status'] == 'IN_PROGRESS', 'payment IN_PROGRESS', (r, err))
    r, err = payment(pay, amount, 'SUCCESS', 'RS10-1')
    check(err is None and r['response_code'] == 0 and r['status'] == 'SUCCESS' and r['amount'] == amount, 'payment SUCCESS', (r, err))
    c, err = call('GET', APP + 'my-cards', {}, TOURIST)
    check(err is None and c['balance_usd'] == 90 and len(c['items']) == 3 and all(x['status'] == 'ACTIVE' for x in c['items'])
          and len({x['card_number'] for x in c['items']}) == 3, 'my-cards: 3 карты активны, номера разные, $90', (c, err))
    r, err = call('GET', CB + 'check-status', {'transaction_id': 'RS10-1'})
    check(err is None and r['status'] == 'SUCCESS' and r['amount'] == amount, 'check-status — весь заказ одной транзакцией', (r, err))
    r, err = call('GET', CB + 'reconciliation', {'from_date': '2026-12-14 00:00:00', 'to_date': '2026-12-14 23:59:59'})
    txs = [x['transaction_id'] for x in (r or {}).get('transactions', [])]
    check(err is None and txs.count('RS10-1') == 1, 'reconciliation: заказ одной строкой', (r, err))

    print('== возврат')
    b6, err = buy({'items': ['X2', 'X5']}, TOURIST2)
    for st in ('IN_PROGRESS', 'SUCCESS'):
        payment(b6['payment_id'], b6['amount'], st, 'RS10-2')
    r, err = call('PUT', CB + 'cancel', {'transaction_id': 'RS10-2'})
    check(err is None and r['response_code'] == 0 and r['status'] == 'CANCELLED', 'cancel неиспользованного заказа — CANCELLED', (r, err))
    c, err = call('GET', APP + 'my-cards', {}, TOURIST2)
    check(err is None and sorted(x['status'] for x in c['items']) == ['REVOKED', 'REVOKED'] and c['balance_usd'] == 0,
          'my-cards: обе карты заказа отозваны', (c, err))
    p, err = call('POST', 'v1/real-pay/payment/create', {'place_id': HOTEL, 'amount': 30000000}, TOURIST)
    a, err = call('POST', APP + 'discount/apply', {'payment_id': p['payment_id']}, TOURIST)
    check(err is None and a['amount'] == 27000000, 'скидка 10 % с карт заказа: 300 000 → 270 000 сум', (a, err))
    r, err = call('PUT', CB + 'cancel', {'transaction_id': 'RS10-1'})
    check(err is None and r['response_code'] == -3, 'cancel заказа, когда его картами уже пользовались — −3', (r, err))

    print('== два нажатия одновременно')
    ids, waited = at_once(TOURIST2, [{'code': 'X5', 'quantity': 2}])
    check(len(ids) == 2 and ids[0] == ids[1] and waited > 1, 'второй запрос дождался первого и получил тот же заказ', (ids, round(waited, 1)))
    check(ms("select count(*) from project.realpay_transaction where user_id = '%s' and status = 'NEW';" % TOURIST2) == '1',
          'платёж за X5 × 2 один')

    print('== итог')
    check(ms('select count(*) from project.ti_bonus_card_mismatches;') == '0', 'остатки сходятся с журналом')
    check(ms("select count(*) from project.ti_bonus_errors where created_at > now() - interval '1 hour';") == '0', 'сбоев нет')
    print('== P05:', 'ВСЁ ПРОШЛО' if ns['fails'] == 0 else 'ОШИБОК: %d' % ns['fails'])
    sys.exit(1 if ns['fails'] else 0)


main()
