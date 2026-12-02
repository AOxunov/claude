"""Проверка миграции 10 (строка кассы Realsoft в merchant) на копии дампа.

  python -I tools/check_10.py [шаблон] [рабочая база]

По умолчанию шаблон microservice_1130, рабочая база ms_check10 (пересоздаётся и в конце удаляется).
Накатывает 08 и 09 под jahongir, потом запускает 10: незаполненную, с кассой объекта, с плохими
значениями, с тестовыми, повторно. Покупка X2 и callback info — в транзакции с откатом. В конце —
повторный запуск 09 после 10: заказа он не создаёт.
"""
import decimal
import json
import os
import re
import subprocess
import sys
import tempfile

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = sys.argv[1] if len(sys.argv) > 1 else 'microservice_1130'
DB = sys.argv[2] if len(sys.argv) > 2 else 'ms_check10'
PSQL = 'D:/tools/pgsql17/bin/psql.exe'
ENV = dict(os.environ, PGHOST='127.0.0.1', PGPORT='5435', PGCLIENTENCODING='UTF8')
F08 = os.path.join(HERE, '08-Тийины-и-API-приложения.sql')
F09 = os.path.join(HERE, '09-Покупка-карты-и-касса-Realsoft.sql')
F10 = os.path.join(HERE, '10-Касса-Realsoft-строка-merchant.sql')
TMP = os.path.join(tempfile.gettempdir(), 'check10_run.sql')
SRC = open(F10, encoding='utf-8').read()

KASSA = 'c4a5e1f0-1234-4abc-9def-0123456789ab'
TIN, SPIC, PACKAGE, VAT = '301234567', '12345678901234567', '7654321', '12'
USER = '11111111-2222-4333-8444-555555555555'
ZERO = '00000000-0000-0000-0000-000000000000'

passed = 0
failed = []


def check(cond, name, info=None):
    global passed
    if cond:
        passed += 1
        print('ok   ', name)
    else:
        failed.append(name)
        print('FAIL ', name, '' if info is None else '→ %s' % (info,))


def psql(args, user='postgres', db=DB):
    r = subprocess.run([PSQL, '-X', '-v', 'ON_ERROR_STOP=1', '-d', db] + args, env=dict(ENV, PGUSER=user),
                       capture_output=True)
    return (r.returncode, r.stdout.decode('utf-8', 'replace').replace('\r\n', '\n'),
            r.stderr.decode('utf-8', 'replace').replace('\r\n', '\n'))


def sql_file(text):
    with open(TMP, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    return TMP


def one(query):
    rc, out, err = psql(['-At', '-F', '|', '-c', query])
    assert rc == 0, err
    return out.strip()


def run10(kassa='', tin='', spic='', package='', vat=''):
    s = SRC
    for name, val in (('v_kassa', kassa), ('v_tin', tin), ('v_spic', spic), ('v_package', package), ('v_vat', vat)):
        pat = re.compile(r"(    %s +text := ')(')" % name)
        assert len(pat.findall(s)) == 1, name
        s = pat.sub(lambda m: m.group(1) + val + m.group(2), s)
    return psql(['-f', sql_file(s)], user='jahongir')


def state():
    """card_kassa_id | строк merchant без объекта | их значения"""
    return one("select coalesce((select value from project.ti_bonus_settings where code = 'card_kassa_id'), '-'), "
               "(select count(*) from project.merchant where place_id is null), "
               "coalesce((select string_agg(concat_ws('/', kassa_id, tin_or_pinfl, spic, package_code, vat_percent, state), ',') "
               "from project.merchant where place_id is null), '-')")


# ---------------------------------------------------------------------------------------------
print('== DataGrip: в 09 и 10 нет решётки, двоеточия и доллара перед именем, знака вопроса')
for path in (F09, F10):
    # формат времени to_char внутри строки DataGrip пропускает: он есть в 01, 07 и 08, накатанных на сервер
    text = re.sub(r'HH24:MI(:SS){0,1}', '', open(path, encoding='utf-8').read())
    bad = (re.findall(r'#[A-Za-z_]', text) + re.findall(r'(?<!:):[A-Za-z_]', text)
           + re.findall(r'\$[A-Za-z_]', text) + re.findall(r'\?', text))
    check(not bad, os.path.basename(path), bad[:5])

print('== копия дампа: %s из %s, 08 и 09 под jahongir' % (DB, TEMPLATE))
rc, out, err = psql(['-q', '-c', 'drop database if exists %s' % DB, '-c', 'create database %s template %s' % (DB, TEMPLATE)],
                    db='postgres')
assert rc == 0, err
for path in (F08, F09):
    rc, out, err = psql(['-q', '-f', path], user='jahongir')
    check(rc == 0, 'накатилась ' + os.path.basename(path), err[-300:])
check('NO_KASSA' in out and 'BAD_TYPE' in out, '09, проверка 2 до 10: NO_KASSA и BAD_TYPE', out[-300:])
EMPTY = state()
check(EMPTY == '-|0|-', 'до 10: касса не вписана, строк без объекта нет', EMPTY)
check(one("select count(*) from project.realpay_transaction where user_id = '%s'" % ZERO) == '0',
      'проверка 09 ничего не создала')

print('== 10 не заполнена или заполнена неверно — ошибка, ничего не меняется')
PLACE_KASSA = one("select kassa_id from project.merchant where place_id is not null and state = 1 "
                  "and kassa_id ~ '^[0-9a-f-]{36}$' limit 1")
cases = [
    ('не заполнена', {}, 'kassa_id: нужен UUID'),
    ('kassa_id не UUID', dict(kassa='kassa-1', tin=TIN, spic=SPIC, package=PACKAGE, vat=VAT), 'kassa_id: нужен UUID'),
    ('ИНН из 8 цифр', dict(kassa=KASSA, tin='30123456', spic=SPIC, package=PACKAGE, vat=VAT), 'ИНН: нужно 9 цифр'),
    ('ИКПУ из 16 цифр', dict(kassa=KASSA, tin=TIN, spic=SPIC[:-1], package=PACKAGE, vat=VAT), 'ИКПУ: нужно 17 цифр'),
    ('код упаковки не цифры', dict(kassa=KASSA, tin=TIN, spic=SPIC, package='7654-321', vat=VAT), 'Код упаковки'),
    ('НДС с процентом', dict(kassa=KASSA, tin=TIN, spic=SPIC, package=PACKAGE, vat='12%'), 'НДС: нужно число'),
    ('НДС пустой', dict(kassa=KASSA, tin=TIN, spic=SPIC, package=PACKAGE), 'НДС: нужно число'),
    ('касса объекта', dict(kassa=PLACE_KASSA, tin=TIN, spic=SPIC, package=PACKAGE, vat=VAT), 'касса объекта в merchant'),
]
for name, kw, msg in cases:
    rc, out, err = run10(**kw)
    check(rc != 0 and msg in err and state() == EMPTY, name, (rc, err.strip()[-160:], state()))

print('== 10 заполнена — строка добавлена, касса вписана')
rc, out, err = run10(KASSA, TIN, SPIC, PACKAGE, VAT)
check(rc == 0 and 'добавлена' in err, 'накатилась, NOTICE «добавлена»', (rc, err[-300:]))
check(state() == '%s|1|%s/%s/%s/%s/%s.00/1' % (KASSA, KASSA, TIN, SPIC, PACKAGE, VAT), 'строка и настройка', state())
check(re.search(r'\|\s*1\s*\|\s*1\s*\|\s*\|\s*%s' % TIN, out) is not None, 'проверка 1 файла: merchant_rows 1, place_id пусто', out)
check(re.search(r'\bt\s*\|\s*t\s*\|\s*\d+', out) is not None, 'проверка 2 файла: да, да и цена X2', out)
row = one("select coalesce(name, '-'), coalesce(brand_name, '-'), coalesce(name_ru, '-'), update_id is null "
          "from project.merchant where kassa_id = '%s'" % KASSA)
check(row == 'REALSOFT MChJ|Easy-trip|Easy-trip BonuseCard kassa|t', 'названия кассы', row)

print('== покупка X2 и info — в транзакции с откатом')
rc, out, err = psql(['-At', '-f', sql_file("""
begin;
select b.payment_id, b.kassa_id, b.amount, coalesce(b.reason, 'OK') as reason
from project.ti_bonus_app_card_buy('%(u)s', 'X2') b \\gset
\\echo BUY :reason :kassa_id :amount
select project.ti_bonus_rp_info(:'payment_id', :'kassa_id', :'amount')::text as info \\gset
\\echo INFO :info
rollback;
""" % {'u': USER})])
buy = re.search(r'^BUY (\S+) (\S+) (\d+)$', out, re.M)
info = re.search(r'^INFO (.*)$', out, re.M)
check(rc == 0 and buy and buy.group(1) == 'OK' and buy.group(2) == KASSA, 'card/buy: заказ на кассу карт', (rc, out, err[-300:]))
if buy and info:
    amount = int(buy.group(3))
    j = json.loads(info.group(1))
    it = j['ofd']['items'][0]
    vat = int((decimal.Decimal(amount) * 12 / 112).quantize(decimal.Decimal(1), rounding=decimal.ROUND_HALF_UP))
    check(j['response_code'] == 0 and j['additional'] == {'product_name': 'Easy-trip: X2 chegirma kartasi'},
          'info: 0 и product_name', j)
    check(it['spic'] == SPIC and it['package_code'] == PACKAGE and it['vat_percent'] == 12 and it['vat'] == vat
          and it['price'] == amount, 'info: ИКПУ, код упаковки и НДС из строки кассы', it)
    check(it['commission_info'] == {'tin': TIN, 'pinfl': ''}, 'info: ИНН Realsoft в commission_info', it['commission_info'])
check(one("select count(*) from project.realpay_transaction where user_id = '%s'" % USER) == '0', 'откат: заказа не осталось')

print('== повторный запуск 10 — та же строка обновляется')
rc, out, err = run10(KASSA.upper(), TIN, '10899002001000000', '1165336', '0')
check(rc == 0 and 'обновлена' in err, 'накатилась, NOTICE «обновлена» (kassa_id большими буквами)', (rc, err[-300:]))
check(state() == '%s|1|%s/%s/10899002001000000/1165336/0.00/1' % (KASSA, KASSA, TIN), 'одна строка, новые коды', state())
check(one("select update_id is not null from project.merchant where kassa_id = '%s'" % KASSA) == 't', 'update_id проставлен')

print('== повторный запуск 09 после 10 — заказа не создаёт, касса на месте')
rc, out, err = psql(['-q', '-f', F09], user='jahongir')
check(rc == 0, 'накатилась 09', err[-300:])
check('BAD_TYPE' in out and 'NO_KASSA' not in out, '09, проверка 2 после 10: x2 пусто, x7 BAD_TYPE', out[-400:])
check(one("select count(*) from project.realpay_transaction where user_id = '%s'" % ZERO) == '0',
      'у нулевого пользователя заказов нет')
check(state() == '%s|1|%s/%s/10899002001000000/1165336/0.00/1' % (KASSA, KASSA, TIN), 'касса и строка не тронуты', state())

psql(['-q', '-c', 'drop database if exists %s' % DB], db='postgres')
os.remove(TMP)
print('\nпроверок: %d, не прошло: %d' % (passed + len(failed), len(failed)))
for f in failed:
    print('  -', f)
sys.exit(1 if failed else 0)
