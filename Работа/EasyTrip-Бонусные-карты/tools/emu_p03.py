"""Сценарий P03 на локальных копиях: API приложения и оплата целиком настоящими стадиями из дампа —
payment/create, скидка, callback-и RealPay info, payment, check-status, cancel (их JS выполняет Node).

  python -I emu_p03.py <emu.py> <папка для временных файлов> [база platon] [база microservice]

Базы по умолчанию — pl_check (дамп platon и P03) и ms_check (дамп microservice, 01, 07, 08). Копии
одноразовые: сценарий пишет в ms_check платежи, карты и розыгрыш.
"""
import json
import sys

emu_path, work = sys.argv[1:3]
db_pl = sys.argv[3] if len(sys.argv) > 3 else 'pl_check'
db_ms = sys.argv[4] if len(sys.argv) > 4 else 'ms_check'

# emu.py без вызова main(): нужны его функции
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

# боевые эндпоинты — по id: у callback-ов есть дубли (-11…-15) с чужим кодом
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
  and (e.path in ('v1/ti/bonus/card-types', 'v1/ti/bonus/my-cards', 'v1/ti/bonus/card-history', 'v1/ti/bonus/draws',
                  'v1/ti/bonus/discount', 'v1/ti/bonus/discount/apply')
    or e.id in (67, -103, -106, -107, -108));
""").strip()
eps = {(x['method'], x['path']): x for x in json.loads(rows)}

TOURIST = '00000000-0000-4000-8000-000000000a01'
OTHER = '00000000-0000-4000-8000-000000000a02'
OWNER = '00000000-0000-4000-8000-000000000a03'
HOTEL = '00000000-0000-4000-8000-000000000aa1'
CARDS = '00000000-0000-4000-8000-000000000aa2'
NOID = '00000000-0000-4000-8000-000000000fff'
CB = 'v1/real-pay/callback/'
APP = 'v1/ti/bonus/'


def call(method, path, params=None, user=None):
    body, log, err = emu_call(eps, method, path, params, {'id': user, 'username': 'emu'} if user else {})
    return body, err


def ms(sql):
    return psql('microservice', sql).strip()


def setup():
    ms("""
create schema if not exists auth;
create table if not exists auth.pa_auth_users (id uuid primary key, username varchar(255), full_name varchar(255),
                                               mobile_phone varchar(255), state smallint default 1);
insert into auth.pa_auth_users (id, username, full_name, mobile_phone)
values ('%(t)s', 'emu-a01', 'Karimov Aziz', '998901112233'), ('%(o)s', 'emu-a02', 'Aliyev Vali', '998902223344')
on conflict do nothing;
insert into project.ti_currency_rates (currency, rate_date, rate, source)
values ('USD', (now() at time zone 'Asia/Tashkent')::date, 12650.43, 'TEST')
on conflict (currency, rate_date) do update set rate = excluded.rate;
insert into project.places (id, place_type, name_uz, name_ru, card_discount_percentage, state, moderator_status, user_id)
values ('%(h)s', 'HOTEL', 'E8 mehmonxona', 'E8 отель', 10, 1, 'ACCEPTED', '%(w)s'),
       ('%(c)s', 'HOTEL', 'E8 kartalar', 'E8 карты', 0, 1, 'ACCEPTED', null)
on conflict do nothing;
insert into project.merchant (place_id, kassa_id, state, name, tin_or_pinfl)
values ('%(h)s', 'TEST-EMU-HOTEL', 1, 'hotel', 123456789), ('%(c)s', 'TEST-EMU-CARDS', 1, 'easy-trip', 987654321);
""" % {'t': TOURIST, 'o': OTHER, 'w': OWNER, 'h': HOTEL, 'c': CARDS})


def buy_card(user, code):
    """Карта, как её создаст будущий card/buy: платёж в тийинах → заказ → callback-и."""
    pay = ms("insert into realpay_transaction (user_id, place_id, merchant_id, kassa_id, amount)\n"
             "select '%s', m.place_id, m.id, m.kassa_id, project.ti_bonus_to_tiyin(q.pay_amount)\n"
             "from project.merchant m cross join project.ti_bonus_card_quote('%s') q where m.place_id = '%s'\n"
             "returning id;" % (user, code, CARDS)).split()[0]
    ms("select project.ti_bonus_card_order('%s', '%s');" % (pay, code))
    amount = int(float(ms("select amount from realpay_transaction where id = '%s';" % pay)))
    for st in ('IN_PROGRESS', 'SUCCESS'):
        rp_payment(pay, 'TEST-EMU-CARDS', amount, st)
    return pay, amount


def rp_info(pay, kassa, amount):
    return call('POST', CB + 'info', {'amount': amount, 'kassa_id': kassa, 'body': {'payment_id': pay}})


def rp_payment(pay, kassa, amount, status):
    return call('POST', CB + 'payment', {'transaction_id': 'T-' + pay, 'time': '2026-11-30 12:00:00', 'kassa_id': kassa,
                                         'amount': amount, 'status': status, 'description': None, 'payment_type': 'CARD',
                                         'body': {'payment_id': pay}})


def create(amount, user=TOURIST, place=HOTEL):
    return call('POST', 'v1/real-pay/payment/create', {'place_id': place, 'amount': amount}, user)


def apply(pay, user=TOURIST):
    return call('POST', APP + 'discount/apply', {'payment_id': pay}, user)


def main():
    print('эндпоинтов из platon:', len(eps), ' стадий:', sum(len(x['stages']) for x in eps.values()))
    check(all(eps[('GET' if p != 'discount/apply' else 'POST', APP + p)]['auth'] == 'bearer'
              for p in ('card-types', 'my-cards', 'card-history', 'draws', 'discount', 'discount/apply')), 'все шесть — bearer')
    check(eps[('GET', APP + 'my-cards')]['tx'] is True and eps[('POST', APP + 'discount/apply')]['tx'] is True
          and not any(eps[('GET', APP + p)]['tx'] for p in ('card-types', 'card-history', 'draws', 'discount')),
          'транзакция — только у my-cards и discount/apply')
    setup()

    print('== до покупки карты')
    b, err = call('GET', APP + 'card-types', {'locale': 'ru'}, TOURIST)
    check(err is None and [(x['code'], x['price_uzs']) for x in b] == [('X2', 253009), ('X5', 632522), ('X10', 1265043)]
          and b[0]['name'] == 'Скидочная карта X2', 'card-types: три карты, цена в сумах', (b, err))
    b, err = call('GET', APP + 'card-types', {}, TOURIST)
    check(err is None and b[0]['name'] == 'X2 chegirma kartasi', 'card-types без locale — узбекский', err)
    b, err = call('GET', APP + 'my-cards', {}, TOURIST)
    check(err is None and b == {'balance_usd': 0, 'reserved_usd': 0, 'items': []}, 'my-cards: пусто', (b, err))
    b, err = call('GET', APP + 'card-history', {}, TOURIST)
    check(err is None and b == {'total': 0, 'page': 1, 'size': 20, 'items': []}, 'card-history: пусто', (b, err))
    b, err = call('GET', APP + 'discount', {'place_id': HOTEL, 'amount': '60000000'}, TOURIST)
    check(err is None and b['reason'] == 'NO_CARD' and b['discount_percent'] == 10 and b['amount'] == 60000000,
          'discount: карты нет — NO_CARD, сумма полная', (b, err))
    b, err = call('GET', APP + 'discount', {}, TOURIST)
    check(err is None and b['reason'] == 'PLACE_NOT_FOUND', 'discount без параметров — PLACE_NOT_FOUND', (b, err))

    print('== покупка карты X2: платёж в тийинах через боевые callback-и')
    pay, amount = buy_card(TOURIST, 'X2')
    check(amount == 25300900, 'платёж за X2 — 25 300 900 тийинов (253 009 сум)', amount)
    b, err = call('GET', APP + 'my-cards', {'locale': 'ru'}, TOURIST)
    check(err is None and b['balance_usd'] == 20 and len(b['items']) == 1 and b['items'][0]['status'] == 'ACTIVE'
          and b['items'][0]['name'] == 'Скидочная карта X2' and b['items'][0]['next_accrual_usd'] == 20,
          'my-cards: карта активна, $20, следующее начисление $20', (b, err))
    b, err = apply(pay)
    check(err is None and b['reason'] == 'PAYMENT_NOT_NEW', 'discount/apply к оплаченной карте — PAYMENT_NOT_NEW', (b, err))

    print('== оплата объекту со скидкой')
    b, err = call('GET', APP + 'discount', {'place_id': HOTEL, 'amount': '60000000'}, TOURIST)
    check(err is None and b['reason'] is None and b['amount'] == 54000000 and b['discount_amount'] == 6000000
          and b['full_amount'] == 60000000 and b['discount_usd'] == 4.74, 'discount: 600 000 сум → к оплате 540 000', (b, err))
    b, err = create(60000000)
    check(err is None and b['payment_id'] and b['kassa_id'] == 'TEST-EMU-HOTEL' and b['amount'] == 60000000,
          'payment/create — как раньше, полная сумма', (b, err))
    p1 = b['payment_id']
    b, err = apply(p1, OTHER)
    check(err is None and b['reason'] == 'PAYMENT_NOT_FOUND' and b['amount'] is None, 'discount/apply чужого платежа — PAYMENT_NOT_FOUND', (b, err))
    b, err = apply(p1)
    check(err is None and b['payment_id'] == p1 and b['amount'] == 54000000 and b['full_amount'] == 60000000
          and b['discount_amount'] == 6000000 and b['discount_percent'] == 10 and b['discount_usd'] == 4.74
          and b['balance_usd'] == 15.26 and b['reason'] is None and isinstance(b['amount'], int),
          'discount/apply: к оплате 54 000 000 тийинов, снято $4.74', (b, err))
    b2, err = apply(p1)
    check(err is None and b2 == b, 'discount/apply повторно — тот же ответ', (b2, err))
    b, err = rp_info(p1, 'TEST-EMU-HOTEL', 60000000)
    check(err is None and b['response_code'] == -3, 'callback info с полной суммой — −3', (b, err))
    b, err = rp_info(p1, 'TEST-EMU-HOTEL', 54000000)
    check(err is None and b['response_code'] == 0 and b['ofd']['items'][0]['price'] == 54000000,
          'callback info с суммой со скидкой — 0, в чеке 54 000 000', (b, err))
    b, err = rp_payment(p1, 'TEST-EMU-HOTEL', 54000000, 'IN_PROGRESS')
    check(err is None and b['response_code'] == 0 and b['status'] == 'IN_PROGRESS', 'callback payment IN_PROGRESS', (b, err))
    b, err = rp_payment(p1, 'TEST-EMU-HOTEL', 54000000, 'SUCCESS')
    check(err is None and b['response_code'] == 0 and b['status'] == 'SUCCESS' and b['amount'] == 54000000, 'callback payment SUCCESS', (b, err))
    b, err = call('GET', CB + 'check-status', {'transaction_id': 'T-' + p1})
    check(err is None and b['status'] == 'SUCCESS' and b['amount'] == 54000000, 'callback check-status', (b, err))
    b, err = call('GET', APP + 'card-history', {'locale': 'ru', 'size': '1'}, TOURIST)
    it = b['items'][0] if b else {}
    check(err is None and b['total'] == 2 and it['op_type'] == 'SPEND' and it['amount_usd'] == -4.74 and it['payment_id'] == p1
          and it['place_name'] == 'E8 отель' and it['price_uzs'] == 600000 and it['pay_uzs'] == 540000 and it['discount_status'] == 'CONFIRMED',
          'card-history: списание подтверждено, суммы в сумах', (b, err))

    print('== старая версия приложения: про скидку не знает')
    b, err = create(30000000)
    p2 = b['payment_id']
    check(rp_info(p2, 'TEST-EMU-HOTEL', 30000000)[0]['response_code'] == 0, 'info на полную сумму — 0')
    rp_payment(p2, 'TEST-EMU-HOTEL', 30000000, 'IN_PROGRESS')
    b, err = rp_payment(p2, 'TEST-EMU-HOTEL', 30000000, 'SUCCESS')
    check(err is None and b['status'] == 'SUCCESS' and b['amount'] == 30000000, 'оплата на полную сумму проходит', (b, err))
    b, err = call('GET', APP + 'my-cards', {}, TOURIST)
    check(err is None and b['balance_usd'] == 15.26 and b['reserved_usd'] == 0, 'с карты ничего не снято', (b, err))

    print('== два платежа подряд: скидку дважды не получить')
    pa = create(40000000)[0]['payment_id']
    check(apply(pa)[0]['amount'] == 36000000, 'первый: 400 000 → 360 000 сум')
    b, err = call('GET', APP + 'my-cards', {}, TOURIST)
    check(err is None and b['reserved_usd'] == 3.16 and b['balance_usd'] == 12.10, 'my-cards: $3.16 в резерве', (b, err))
    pb = create(20000000)[0]['payment_id']
    check(apply(pb)[0]['amount'] == 18000000, 'второй: 200 000 → 180 000 сум, резерв первого снят')
    check(rp_info(pa, 'TEST-EMU-HOTEL', 36000000)[0]['response_code'] == -3, 'первый со скидкой больше не оплатить: info −3')
    check(rp_payment(pa, 'TEST-EMU-HOTEL', 36000000, 'IN_PROGRESS')[0]['response_code'] == -2, 'и payment его не принимает: −2')
    b, err = apply(pa)
    check(err is None and b['reason'] == 'RELEASED' and b['amount'] == 40000000, 'discount/apply первого — RELEASED, полная сумма', (b, err))
    check(rp_info(pa, 'TEST-EMU-HOTEL', 40000000)[0]['response_code'] == 0, 'первый можно оплатить полностью')
    rp_payment(pa, 'TEST-EMU-HOTEL', 40000000, 'SUCCESS')
    rp_payment(pb, 'TEST-EMU-HOTEL', 18000000, 'SUCCESS')
    b, err = call('GET', APP + 'my-cards', {}, TOURIST)
    check(err is None and b['balance_usd'] == 13.68 and b['reserved_usd'] == 0, 'оба оплачены: снято только за второй ($1.58)', (b, err))

    print('== отмена и отказ')
    b, err = call('PUT', CB + 'cancel', {'transaction_id': 'T-' + pb})
    check(err is None and b['response_code'] == 0 and b['status'] == 'CANCELLED', 'callback cancel', (b, err))
    b, err = call('GET', APP + 'my-cards', {}, TOURIST)
    check(err is None and b['balance_usd'] == 15.26, 'после отмены $1.58 вернулись на карту', (b, err))
    pc = create(10000000)[0]['payment_id']
    apply(pc)
    rp_payment(pc, 'TEST-EMU-HOTEL', 9000000, 'IN_PROGRESS')
    b, err = rp_payment(pc, 'TEST-EMU-HOTEL', 9000000, 'ERROR')
    check(err is None and b['status'] == 'ERROR', 'RealPay отказал', (b, err))
    b, err = call('GET', APP + 'my-cards', {}, TOURIST)
    check(err is None and b['balance_usd'] == 15.26 and b['reserved_usd'] == 0, 'после отказа резерв вернулся', (b, err))

    print('== скидки нет — платить можно')
    po = create(50000000, OTHER)[0]['payment_id']
    b, err = apply(po, OTHER)
    check(err is None and b['reason'] == 'NO_CARD' and b['amount'] == 50000000 and b['full_amount'] == 50000000, 'нет карты — NO_CARD, полная сумма', (b, err))
    pz = create(100000)[0]['payment_id']
    b, err = apply(pz)
    check(err is None and b['reason'] == 'TOO_SMALL' and b['amount'] == 100000, '1000 сум — TOO_SMALL', (b, err))
    for bad in (None, '', 'abc', NOID):
        b, err = apply(bad)
        check(err is None and b['reason'] == 'PAYMENT_NOT_FOUND', 'discount/apply %r — PAYMENT_NOT_FOUND' % bad, (b, err))
    b, err = create(60000000, TOURIST, NOID)
    check(err is None and b['payment_id'] is None and 'yaratib' in b['message'], 'payment/create без кассы — прежний ответ с message', (b, err))

    print('== розыгрыши')
    ms("update project.ti_bonus_discounts set confirmed_at = '2026-01-10 12:00+05' where payment_id = '%s';" % p1)
    ms("insert into project.ti_bonus_prize_fund_ledger (fund, op_type, amount_usd, occurred_at, comment) values ('TOURIST', 'ADJUST', 10, now(), 'эмуляция');")
    d = ms("select project.ti_bonus_draw_create('TOURIST', '2026-01-10 00:00+05', '2026-01-11 00:00+05', array [2], 'E8 розыгрыш');")
    h = ms("select entries_hash from project.ti_bonus_draw_freeze('%s');" % d)
    ms("select count(*) from project.ti_bonus_draw_run('%s', jsonb_build_object('result', jsonb_build_object('random', jsonb_build_object("
       "'data', jsonb_build_array(0.5), 'userData', jsonb_build_object('draw_id', '%s', 'entries_hash', '%s'), 'serialNumber', 5), "
       "'signature', 'emu'))::text);" % (d, d, h))
    b, err = call('GET', APP + 'draws', {'audience': 'TOURIST', 'winners': 'true'}, TOURIST)
    it = next((x for x in (b or {}).get('items', []) if x['id'] == d), None)
    check(err is None and it and it['my_weight_usd'] == 4.74 and it['my_prize_usd'] == 2 and it['winners'][0]['name'] == 'K*** A***'
          and it['winners'][0]['is_me'] is True and 'random' not in it, 'draws: мой вес и приз, имя скрыто', (b, err))
    b, err = call('GET', APP + 'draws', {'id': d}, OTHER)
    check(err is None and b['total'] == 1 and b['items'][0]['random']['serialNumber'] == 5 and b['items'][0]['signature'] == 'emu'
          and b['items'][0]['my_weight_usd'] is None and b['items'][0]['winners'][0]['is_me'] is False,
          'draws?id: ответ random.org и подпись; посторонний — без веса', (b, err))
    b, err = call('GET', APP + 'draws', {'page': '1', 'size': '1'}, OTHER)
    check(err is None and b['size'] == 1 and len(b['items']) == 1, 'draws: размер страницы строкой из GET', (b, err))

    print('== итог')
    check(ms('select count(*) from project.ti_bonus_card_mismatches;') == '0', 'остатки сходятся с журналом')
    check(ms("select count(*) from project.ti_bonus_errors where created_at > now() - interval '1 hour';") == '0', 'сбоев нет')
    print('== P03:', 'ВСЁ ПРОШЛО' if ns['fails'] == 0 else 'ОШИБОК: %d' % ns['fails'])
    sys.exit(1 if ns['fails'] else 0)


main()
