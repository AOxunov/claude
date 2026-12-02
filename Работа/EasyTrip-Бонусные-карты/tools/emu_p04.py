"""Сценарий P04 на локальных копиях: покупка карты через кассу Realsoft и её callback-и, вместе с
боевыми стадиями оплаты объекту (payment/create, info, payment) из дампа — их JS выполняет Node.

  python -I emu_p04.py <emu.py> <папка для временных файлов> [база platon] [база microservice]

Базы по умолчанию — pl_check (дамп platon, P03 и P04) и ms_check (дамп microservice, 08 и 09). Копии
одноразовые: сценарий пишет в ms_check платежи, карты и мерчанта.
"""
import json
import sys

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

TOURIST = '00000000-0000-4000-8000-000000000c01'
OWNER = '00000000-0000-4000-8000-000000000c03'
HOTEL = '00000000-0000-4000-8000-000000000cc1'
RS_PLACE = '00000000-0000-4000-8000-000000000cc2'
RS_OWNER = '00000000-0000-4000-8000-000000000c04'
KASSA = 'TEST-EMU-REALSOFT'
CB = 'v1/ti/real-pay/callback/'
APP = 'v1/ti/bonus/'


def call(method, path, params=None, user=None):
    body, log, err = emu_call(eps, method, path, params, {'id': user, 'username': 'emu'} if user else {})
    return body, err


def ms(sql):
    return psql('microservice', sql).strip()


def info(pay, amount, kassa=KASSA, path=CB + 'info'):
    return call('POST', path, {'amount': amount, 'kassa_id': kassa, 'body': {'payment_id': pay}})


def payment(pay, amount, status, tx, kassa=KASSA, path=CB + 'payment'):
    return call('POST', path, {'transaction_id': tx, 'time': '2026-12-02 12:00:00', 'kassa_id': kassa, 'amount': amount,
                               'status': status, 'description': None, 'payment_type': 'PAYMENT', 'body': {'payment_id': pay}})


def buy(code, user=TOURIST, referrer=None):
    p = {'code': code}
    if referrer:
        p['referrer_id'] = referrer
    return call('POST', APP + 'card/buy', p, user)


def buy_and_pay(code, tx):
    b, err = buy(code)
    for st in ('IN_PROGRESS', 'SUCCESS'):
        payment(b['payment_id'], b['amount'], st, tx)
    return b


def main():
    print('эндпоинтов из platon:', len(eps), ' стадий:', sum(len(x['stages']) for x in eps.values()))
    cbs = [(m, CB + p) for m, p in (('POST', 'info'), ('POST', 'payment'), ('GET', 'check-status'), ('PUT', 'cancel'), ('GET', 'reconciliation'))]
    check(all(eps[k]['auth'] == 'basic' for k in cbs) and eps[('POST', APP + 'card/buy')]['auth'] == 'bearer',
          'callback-и — basic, покупка — bearer')
    check([eps[k]['tx'] for k in cbs] == [False, True, False, True, False] and eps[('POST', APP + 'card/buy')]['tx'] is True,
          'транзакция — у payment, cancel и card/buy')

    ms("""
create schema if not exists auth;
create table if not exists auth.pa_auth_users (id uuid primary key, username varchar(255), full_name varchar(255),
                                               mobile_phone varchar(255), state smallint default 1);
insert into auth.pa_auth_users (id, username, full_name, mobile_phone) values ('%(t)s', 'emu-c01', 'Karimov Aziz', '998901112233'), ('%(w)s', 'emu-c03', 'Aliyev Vali', '998902223344')
on conflict do nothing;
insert into project.ti_currency_rates (currency, rate_date, rate, source)
values ('USD', (now() at time zone 'Asia/Tashkent')::date, 12650.43, 'TEST')
on conflict (currency, rate_date) do update set rate = excluded.rate;
insert into project.places (id, place_type, name_uz, card_discount_percentage, state, moderator_status, user_id)
values ('%(h)s', 'HOTEL', 'E9 mehmonxona', 10, 1, 'ACCEPTED', '%(w)s') on conflict do nothing;
insert into project.merchant (place_id, kassa_id, state, name, tin_or_pinfl)
values ('%(h)s', 'TEST-EMU-HOTEL9', 1, 'hotel', 123456789);
insert into project.places (id, place_type, name_uz, card_discount_percentage, state, moderator_status, user_id)
values ('%(r)s', 'FINANCE', 'E9 REALSOFT', 0, 1, 'CREATED', null) on conflict do nothing;
insert into project.merchant (place_id, kassa_id, state, name, brand_name, tin_or_pinfl, spic, package_code, vat_percent)
values ('%(r)s', '%(k)s', 1, 'Realsoft', 'Realsoft', 301234567, '12345678901234567', '7654321', 12);
update project.ti_bonus_settings set value = 'TEST-EMU-NONE' where code = 'card_kassa_id';
""" % {'t': TOURIST, 'w': OWNER, 'h': HOTEL, 'k': KASSA, 'r': RS_PLACE})

    print('== касса не вписана, у объекта кассы нет владельца')
    b, err = buy('X2')
    check(err is None and b['reason'] == 'NO_KASSA' and b['payment_id'] is None, 'card/buy без строки кассы — NO_KASSA, ничего не создано', (b, err))
    b, err = buy('X7')
    check(err is None and b['reason'] == 'BAD_TYPE', 'card/buy неизвестной карты — BAD_TYPE', (b, err))
    ms("update project.ti_bonus_settings set value = '%s' where code = 'card_kassa_id';" % KASSA)
    b, err = buy('X2')
    check(err is None and b['reason'] == 'NO_OWNER' and b['payment_id'] is None, 'card/buy, у объекта кассы нет владельца — NO_OWNER', (b, err))
    check(ms("select count(*) from project.realpay_transaction where user_id = '%s';" % TOURIST) == '0', 'платежей не создано')
    ms("update project.places set user_id = '%s' where id = '%s';" % (RS_OWNER, RS_PLACE))

    print('== покупка X2')
    b, err = buy('X2')
    check(err is None and b['reason'] is None and b['kassa_id'] == KASSA and b['amount'] == 25300900 and b['code'] == 'X2'
          and b['price_uzs'] == 253009 and isinstance(b['amount'], int), 'card/buy: 25 300 900 тийинов на кассу Realsoft', (b, err))
    pay = b['payment_id']
    check(ms("select place_id::text || '|' || (merchant_id = (select id from project.merchant where kassa_id = '%s'))::text "
             "from project.realpay_transaction where id = '%s';" % (KASSA, pay)) == RS_PLACE + '|true',
          'платёж записан на объект и мерчанта кассы Realsoft')
    b2, err = buy('X2')
    check(err is None and b2['payment_id'] == pay, 'повторное нажатие — тот же заказ', (b2, err))
    r, err = info(pay, 253009)
    check(err is None and r['response_code'] == -3, 'info с суммой в сумах — −3', (r, err))
    r, err = info(pay, 25300900, 'TEST-EMU-HOTEL9')
    check(err is None and r['response_code'] == -1, 'info с кассой объекта — −1', (r, err))
    r, err = info(pay, 25300900)
    it = (r or {}).get('ofd', {}).get('items', [{}])[0]
    check(err is None and r['response_code'] == 0 and r['additional'] == {'product_name': 'Easy-trip: X2 chegirma kartasi'}
          and it['name'] == 'Easy-trip X2 chegirma kartasi' and it['price'] == 25300900 and it['vat'] == 2710811
          and it['spic'] == '12345678901234567' and r['ofd']['extra_info'] == {'phone_number': '998901112233'},
          'info: 0, позиция чека с ИКПУ и НДС, телефон', (r, err))
    r, err = payment(pay, 25300900, 'IN_PROGRESS', 'RS-1')
    check(err is None and r['response_code'] == 0 and r['status'] == 'IN_PROGRESS' and r['external_id'] == pay, 'payment IN_PROGRESS', (r, err))
    r, err = payment(pay, 25300900, 'SUCCESS', 'RS-1')
    check(err is None and r['response_code'] == 0 and r['status'] == 'SUCCESS' and r['amount'] == 25300900, 'payment SUCCESS', (r, err))
    r, err = call('GET', CB + 'check-status', {'transaction_id': 'RS-1'})
    check(err is None and r['status'] == 'SUCCESS' and r['response_code'] == 0, 'check-status', (r, err))
    r, err = call('GET', CB + 'check-status', {'transaction_id': 'NONE'})
    check(err is None and r['response_code'] == -99999, 'check-status неизвестной — −99999', (r, err))
    c, err = call('GET', APP + 'my-cards', {}, TOURIST)
    check(err is None and c['balance_usd'] == 20 and len(c['items']) == 1 and c['items'][0]['status'] == 'ACTIVE',
          'my-cards: карта активна, $20', (c, err))

    print('== карта в деле: оплата объекту боевыми стадиями')
    p, err = call('POST', 'v1/real-pay/payment/create', {'place_id': HOTEL, 'amount': 30000000}, TOURIST)
    po = p['payment_id']
    a, err = call('POST', APP + 'discount/apply', {'payment_id': po}, TOURIST)
    check(err is None and a['amount'] == 27000000, 'скидка 10 %: 300 000 → 270 000 сум', (a, err))
    r, err = info(po, 27000000, 'TEST-EMU-HOTEL9')
    check(err is None and r['response_code'] == -1, 'наш callback info оплату объекту не видит', (r, err))
    r, err = info(po, 27000000, 'TEST-EMU-HOTEL9', 'v1/real-pay/callback/info')
    check(err is None and r['response_code'] == 0, 'боевой callback info её принимает', (r, err))
    for st in ('IN_PROGRESS', 'SUCCESS'):
        r, err = payment(po, 27000000, st, 'OBJ-1', 'TEST-EMU-HOTEL9', 'v1/real-pay/callback/payment')
    check(err is None and r['status'] == 'SUCCESS', 'оплата объекту прошла боевым callback-ом', (r, err))
    r, err = call('PUT', CB + 'cancel', {'transaction_id': 'RS-1'})
    check(err is None and r['response_code'] == -3, 'cancel карты после скидки — −3', (r, err))
    r, err = call('PUT', CB + 'cancel', {'transaction_id': 'OBJ-1'})
    check(err is None and r['response_code'] == -1, 'cancel оплаты объекту через callback карт — −1', (r, err))

    print('== отказ банка и отмена неиспользованной карты')
    b, err = buy('X5')
    payment(b['payment_id'], b['amount'], 'IN_PROGRESS', 'RS-2')
    r, err = payment(b['payment_id'], b['amount'], 'ERROR', 'RS-2')
    check(err is None and r['status'] == 'ERROR', 'payment ERROR', (r, err))
    r, err = call('PUT', CB + 'cancel', {'transaction_id': 'RS-2'})
    check(err is None and r['response_code'] == -2, 'cancel не SUCCESS — −2', (r, err))
    b = buy_and_pay('X2', 'RS-3')
    c, err = call('GET', APP + 'my-cards', {}, TOURIST)
    check(err is None and len(c['items']) == 2 and abs(c['balance_usd'] - (20 - 2.37 + 20)) < 0.005, 'вторая X2 активна: $17.63 + $20', (c, err))
    r, err = call('PUT', CB + 'cancel', {'transaction_id': 'RS-3'})
    check(err is None and r['response_code'] == 0 and r['status'] == 'CANCELLED', 'cancel неиспользованной — CANCELLED', (r, err))
    r2, err = call('PUT', CB + 'cancel', {'transaction_id': 'RS-3'})
    check(err is None and r2['status'] == 'CANCELLED' and r2['response_code'] == 0, 'повтор cancel — тот же успех', (r2, err))
    c, err = call('GET', APP + 'my-cards', {}, TOURIST)
    check(err is None and sorted(x['status'] for x in c['items']) == ['ACTIVE', 'REVOKED'] and abs(c['balance_usd'] - 17.63) < 0.005,
          'my-cards: отменённая отозвана, остаток только у первой', (c, err))

    print('== сверка и прочее')
    r, err = call('GET', CB + 'reconciliation', {'from_date': '2026-12-02 00:00:00', 'to_date': '2026-12-02 23:59:59'})
    txs = {x['transaction_id']: x['status'] for x in (r or {}).get('transactions', [])}
    check(err is None and r['response_code'] == 0 and txs == {'RS-1': 'SUCCESS', 'RS-2': 'ERROR', 'RS-3': 'CANCELLED'},
          'reconciliation: три транзакции за карты, оплаты объекту нет', (r, err))
    r, err = call('GET', CB + 'reconciliation', {'from_date': 'вчера', 'to_date': ''})
    check(err is None and r['response_code'] == -1, 'reconciliation с мусором — −1, не ошибка', (r, err))
    po2 = call('POST', 'v1/real-pay/payment/create', {'place_id': HOTEL, 'amount': 30000000}, OWNER)[0]['payment_id']
    ms("""select project.ti_bonus_app_card_buy('%s', 'X2');""" % OWNER)
    a, err = call('POST', APP + 'discount/apply', {'payment_id': po2}, OWNER)
    check(err is None and a['reason'] == 'OWN_PLACE', 'владелец без карты в своём объекте — тоже OWN_PLACE', (a, err))
    pw = ms("select payment_id from project.ti_bonus_cards where user_id = '%s' and status = 'PENDING' limit 1;" % OWNER)
    payment(pw, 25300900, 'SUCCESS', 'RS-W')
    a, err = call('POST', APP + 'discount/apply', {'payment_id': po2}, OWNER)
    check(err is None and a['reason'] == 'OWN_PLACE' and a['amount'] == 30000000, 'владелец в своём объекте — OWN_PLACE, сумма полная', (a, err))

    print('== итог')
    check(ms('select count(*) from project.ti_bonus_card_mismatches;') == '0', 'остатки сходятся с журналом')
    check(ms("select count(*) from project.ti_bonus_errors where created_at > now() - interval '1 hour';") == '0', 'сбоев нет')
    print('== P04:', 'ВСЁ ПРОШЛО' if ns['fails'] == 0 else 'ОШИБОК: %d' % ns['fails'])
    sys.exit(1 if ns['fails'] else 0)


main()
