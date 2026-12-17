# Генератор двух коллекций Postman для проверки API бонусных карт на сервере easy-trip: админка (P02)
# и приложение (P03, P04, P05).
#   python -I tools/gen_postman.py Bonus-easy-trip.postman_collection.json Bonus-app-easy-trip.postman_collection.json
# Токенов в коллекциях нет: et_token пустой, его вписывают в Postman (в v12 — значение, в старых
# версиях — Current value; и то и другое остаётся только на этом компьютере).
# Проведения розыгрыша, движений фонда и выплат в коллекциях нет намеренно: их не откатить. Коллекция
# приложения ничего не пишет: скидка — к несуществующему платежу, покупка — несуществующей карты,
# заказ нескольких карт — с ошибкой в составе.
# Важные значения выведены в названия проверок: в Runner тело ответа по умолчанию не видно.
import json
import sys

API = 'v1/ti/bonus/admin/'

# Перед каждым запросом. Токен могли скопировать с «Bearer», кавычками или переносом строки.
# pm.variables.set меняет его только на время прогона.
PRE = [
    'const raw = String(pm.variables.get("et_token") || "");',
    'const token = raw.replace(/["\'\\s]/g, "").replace(/^(Authorization:)?(Bearer)?/i, "");',
    'if (token !== raw) { pm.variables.set("et_token", token); }',
]

# Ответ платформы — обёртка, сам результат в data.
HEAD = [
    'let j = null;',
    'try { j = pm.response.json(); } catch (e) { j = null; }',
    'const d = j && j.data !== undefined && j.data !== null ? j.data : (j || {});',
    'const ok = pm.response.code === 200;',
    'const why = pm.response.code === 401 ? "токен пустой или просрочен, впишите свежий в et_token"',
    '    : (j ? (j.message || j.error) : "ответ не JSON");',
    'pm.test("ответ 200" + (ok ? "" : ", пришло " + pm.response.code + ": " + why), () => pm.expect(pm.response.code).to.eql(200));',
]

# Остановить прогон коллекции: дальше без этого всё равно одни ошибки.
STOP = ('if (pm.execution && pm.execution.setNextRequest) { pm.execution.setNextRequest(null); } '
        'else { postman.setNextRequest(null); }')


def url(path, query=None):
    raw = '{{base}}/' + path
    u = {'raw': raw, 'host': ['{{base}}'], 'path': path.split('/')}
    if query:
        u['query'] = [dict(q) for q in query]
        on = ['%s=%s' % (q['key'], q['value']) for q in query if not q.get('disabled')]
        if on:
            u['raw'] = raw + '?' + '&'.join(on)
    return u


# Проверки содержимого — только при ответе 200: иначе красная одна строка с причиной.
def events(tests, pre, stop_if):
    ev = []
    if pre:
        ev.append({'listen': 'prerequest', 'script': {'type': 'text/javascript', 'exec': pre}})
    code = HEAD + ['if (ok) {'] + ['    ' + t for t in tests] + ['}']
    if stop_if:
        code += ['if (!ok || %s) { %s }' % (stop_if, STOP)]
    ev.append({'listen': 'test', 'script': {'type': 'text/javascript', 'exec': code}})
    return ev


def get(name, path, desc, tests, query=None, stop_if=None):
    return {'name': name, 'event': events(tests, None, stop_if),
            'request': {'method': 'GET', 'header': [], 'url': url(API + path, query), 'description': desc}}


def post(name, path, desc, body, tests, pre=None, stop_if=None):
    return {'name': name, 'event': events(tests, pre, stop_if),
            'request': {'method': 'POST',
                        'header': [{'key': 'Content-Type', 'value': 'application/json'}],
                        'body': {'mode': 'raw', 'raw': json.dumps(body, ensure_ascii=False, indent=2),
                                 'options': {'raw': {'language': 'json'}}},
                        'url': url(API + path), 'description': desc}}


def is_array(label, last=None):
    out = ['const list = Array.isArray(d) ? d : [];']
    tail = ' + (list.length ? ", последняя: " + %s : "")' % last if last else ''
    return out + ['pm.test("%s: " + list.length%s, () => pm.expect(Array.isArray(d)).to.eql(true));' % (label, tail)]


read = [
    get('01 me — есть ли доступ', 'me',
        'Кто я и открыта ли админка. is_admin = false — нет строки в ti_bonus_admins (база microservice).',
        ['pm.test("is_admin = true" + (d.is_admin === true ? "" : ": нет строки в ti_bonus_admins, ваш user_id " + d.user_id),',
         '    () => pm.expect(d.is_admin).to.eql(true));'],
        stop_if='d.is_admin !== true'),
    get('02 health — состояние модуля', 'health',
        'Сводка: ежедневные розыгрыши, цепочка хешей, сверка карт, курс ЦБ, сбои за сутки. Курс появляется '
        'после первого запуска cron TiCurrencyLoad (P01).',
        ['pm.test("ежедневные розыгрыши включены: " + d.daily_draws, () => pm.expect(d.daily_draws).to.eql("TOURIST,OBJECT"));',
         'pm.test("цепочка розыгрышей цела", () => pm.expect(d.chain_ok).to.eql(true));',
         'pm.test("карт, не сошедшихся с журналом: " + d.card_mismatches, () => pm.expect(d.card_mismatches).to.eql(0));',
         'pm.test("розыгрышей с ошибкой: " + d.draws_with_errors, () => pm.expect(d.draws_with_errors).to.eql(0));',
         'pm.test("курс ЦБ свежий: " + d.usd_rate + " на " + d.usd_rate_date, () => pm.expect(d.rate_fresh).to.eql(true));',
         'pm.test("сбоев за сутки: " + d.errors_24h, () => pm.expect(d.errors_24h).to.eql(0));']),
    get('03 draws — розыгрыши', 'draws',
        'Список розыгрышей. После миграции 07 — ежедневные TOURIST и OBJECT с призом 1.00.',
        ['const list = Array.isArray(d) ? d : [];',
         'const daily = (a) => list.filter((x) => x.kind === "DAILY" && x.audience === a);',
         'const show = (a) => daily(a).slice(0, 2).map((x) => x.date_from + " " + x.status + (x.error ? " (" + x.error + ")" : "")).join(", ") || "нет";',
         'pm.test("ежедневный для туристов: " + show("TOURIST"), () => pm.expect(daily("TOURIST").length > 0).to.eql(true));',
         'pm.test("ежедневный для объектов: " + show("OBJECT"), () => pm.expect(daily("OBJECT").length > 0).to.eql(true));'],
        [{'key': 'limit', 'value': '20'}]),
    get('04 fund — фонды', 'fund',
        'Фонды туристов и объектов: остатки и движения. До первых карт — нули.',
        ['const list = Array.isArray(d) ? d : [];',
         'pm.test("два фонда: " + list.map((x) => x.fund + " " + x.balance_usd).join(", "), () => pm.expect(list.map((x) => x.fund).join()).to.eql("TOURIST,OBJECT"));']),
    get('05 fund/ledger — движения фонда', 'fund/ledger', 'До первых карт список пустой.',
        is_array('движений фонда'), [{'key': 'limit', 'value': '20'}]),
    get('06 winners — победители', 'winners', 'До первых розыгрышей с участниками список пустой.',
        is_array('победителей'), [{'key': 'limit', 'value': '20'}]),
    get('07 errors — сбои', 'errors', 'Сбои модуля и cron розыгрышей. Пустой список — хорошо.',
        is_array('записей о сбоях', 'list[0].created_at + " " + list[0].source + ": " + list[0].message'),
        [{'key': 'limit', 'value': '20'}]),
]

write = [
    post('08 draw/create — пробный черновик', 'draw/create',
         'Пишет в базу: черновик за период через месяц. Проверяет запись из стадии и призы массивом. '
         'id сохраняется в переменную draw_id, отменяет его запрос 11.',
         {'audience': 'TOURIST', 'date_from': '{{date_from}}', 'date_to': '{{date_to}}', 'prizes': [2, 1],
          'title': 'Проверка API'},
         ['pm.test("черновик создан: " + d.status, () => pm.expect(d.status).to.eql("DRAFT"));',
          'pm.test("призы из массива: " + d.prizes, () => pm.expect(d.prizes).to.eql("2.00 + 1.00"));',
          'pm.collectionVariables.set("draw_id", d.id || "");'],
         ['// id прошлого прогона не должен остаться, если этот запрос упадёт',
          'pm.collectionVariables.set("draw_id", "");',
          'const day = (n) => new Date(Date.now() + n * 86400000).toISOString().slice(0, 10);',
          'pm.collectionVariables.set("date_from", day(30));',
          'pm.collectionVariables.set("date_to", day(36));'],
         stop_if='!d.id'),
    get('09 draw — черновик целиком', 'draw',
        'Сохранился ли черновик: отдельный запрос читает его из базы.',
        ['pm.test("черновик сохранился в базе", () => pm.expect(d.id).to.eql(pm.collectionVariables.get("draw_id")));',
         'pm.test("призов в базе: " + (d.prizes || []).length, () => pm.expect((d.prizes || []).length).to.eql(2));'],
        [{'key': 'id', 'value': '{{draw_id}}'}]),
    post('10 draw/prizes — новые призы', 'draw/prizes', 'Призы строкой через запятую.',
         {'id': '{{draw_id}}', 'prizes': '3, 2, 1'},
         ['pm.test("призы из строки: " + d.prizes, () => pm.expect(d.prizes).to.eql("3.00 + 2.00 + 1.00"));']),
    post('11 draw/cancel — отменить пробный', 'draw/cancel',
         'Отменяет пробный черновик. Запускать всегда, если прошёл 08.',
         {'id': '{{draw_id}}', 'reason': 'Проверка API'},
         ['pm.test("черновик отменён: " + d.status, () => pm.expect(d.status).to.eql("CANCELLED"));']),
]

admin = {
    'info': {
        'name': 'easy-trip — бонусные карты, админка',
        'description': (
            'Проверка API админки бонусных карт на сервере easy-trip.\n\n'
            '1. Вкладка Variables этой коллекции: вписать в et_token свой токен easy-trip. Значение остаётся '
            'только на этом компьютере, кнопку Share не нажимать.\n'
            '2. Запустить коллекцию целиком (Run): чтение, потом пробный черновик розыгрыша, он в конце '
            'отменяется.\n\n'
            'Порядок и ожидаемые ответы — 00-Обзор.md, «Проверка на сервере». Генерирует tools/gen_postman.py.'),
        'schema': 'https://schema.getpostman.com/json/collection/v2.1.0/collection.json',
    },
    'auth': {'type': 'bearer', 'bearer': [{'key': 'token', 'value': '{{et_token}}', 'type': 'string'}]},
    'event': [{'listen': 'prerequest', 'script': {'type': 'text/javascript', 'exec': PRE}}],
    'variable': [
        {'key': 'base', 'value': 'https://easy-trip.com/endpoint/api'},
        {'key': 'et_token', 'value': ''},
        {'key': 'draw_id', 'value': ''},
        {'key': 'date_from', 'value': ''},
        {'key': 'date_to', 'value': ''},
    ],
    'item': [
        {'name': '1. Чтение', 'item': read},
        {'name': '2. Запись: пробный черновик', 'item': write},
    ],
}

API = 'v1/ti/bonus/'
# Заведомо несуществующий id. Нулевой не годится: с 02.12.2026 это id объекта и мерчанта Realsoft.
NOID = 'ffffffff-ffff-4fff-bfff-ffffffffffff'


def post_path(name, path, desc, tests):
    """POST по полному пути (не из API), без тела."""
    item = post(name, '', desc, {}, tests)
    item['request']['url'] = url(path)
    return item


# Токен RealPay SDK: в data строка из трёх частей через точку. Сам токен в названия проверок не попадает.
SDK_TOKEN = [
    'const isJwt = typeof d === "string" && d.split(".").length === 3;',
    'pm.test("токен есть" + (isJwt ? " (длина " + d.length + ")" : ": в data не токен — смотрите стадии v1/real-pay/token"),',
    '    () => pm.expect(isJwt).to.eql(true));',
]

def CARDS_BUY_FAIL(reason):
    """Проверки отказа cards/buy: причина, заказа нет, ответ — от функции миграции 10 (все ключи на месте)."""
    return ['pm.test("причина: " + d.reason, () => pm.expect(d.reason).to.eql("%s"));' % reason,
            'pm.test("заказа нет", () => pm.expect(d.payment_id === null && d.items === null).to.eql(true));',
            'pm.test("ответ миграции 10: есть count и items", () => pm.expect("count" in d && "items" in d).to.eql(true));']


app = [
    get('01 card-types — типы карт', 'card-types',
        'Типы карт в продаже и цена в сумах по курсу ЦБ на сегодня. price_uzs пусто — нет свежего курса. '
        'order_max_count и order_max_uzs — пределы одного заказа cards/buy, одинаковые у всех типов (нужна 10).',
        ['const list = Array.isArray(d) ? d : [];',
         'pm.test("типы карт: " + list.map((x) => x.code + " $" + x.price_usd + " = " + x.price_uzs + " сум").join(", "), '
         '() => pm.expect(list.map((x) => x.code).join()).to.eql("X2,X5,X10"));',
         'pm.test("накопление $" + list.map((x) => Number(x.total_usd)).join(" / "), '
         '() => pm.expect(list.map((x) => Number(x.total_usd)).join()).to.eql("40,250,1000"));',
         'pm.test("курс " + (list[0] || {}).rate + " на " + (list[0] || {}).rate_date, '
         '() => pm.expect(list.length > 0 && list.every((x) => Math.abs(x.price_uzs - x.price_usd * x.rate) <= 1)).to.eql(true));',
         'const lim = list[0] || {};',
         'pm.test("пределы заказа: " + lim.order_max_count + " карт, до " + (lim.order_max_uzs === null ? "∞" : lim.order_max_uzs) + " сум", '
         '() => pm.expect(list.length > 0 && list.every((x) => Number.isInteger(x.order_max_count) && x.order_max_count === lim.order_max_count '
         '&& x.order_max_uzs === lim.order_max_uzs && (x.order_max_uzs === null || x.order_max_uzs > 0))).to.eql(true));'],
        [{'key': 'locale', 'value': 'ru'}], stop_if='!Array.isArray(d)'),
    get('02 my-cards — мои карты', 'my-cards',
        'Карты пользователя из токена и остатки. До первой покупки — нули и пустой список.',
        ['pm.test("остаток $" + d.balance_usd + ", в резерве $" + d.reserved_usd + ", карт: " + (d.items || []).length,',
         '    () => pm.expect(Array.isArray(d.items) && typeof d.balance_usd === "number").to.eql(true));'],
        [{'key': 'locale', 'value': 'ru'}]),
    get('03 card-history — движения', 'card-history', 'Движения по картам, новые первыми.',
        ['pm.test("движений: " + d.total, () => pm.expect(Array.isArray(d.items) && typeof d.total === "number").to.eql(true));',
         'pm.test("страница 1 по 5", () => pm.expect(d.page + "/" + d.size).to.eql("1/5"));'],
        [{'key': 'page', 'value': '1'}, {'key': 'size', 'value': '5'}, {'key': 'locale', 'value': 'ru'}]),
    get('04 draws — проведённые розыгрыши', 'draws',
        'Проведённые розыгрыши для всех: имена скрыты, телефонов и id туристов нет.',
        ['pm.test("проведённых розыгрышей: " + d.total, () => pm.expect(Array.isArray(d.items) && typeof d.total === "number").to.eql(true));',
         'pm.test("личных данных в ответе нет", () => pm.expect(/user_phone|user_name|user_id/.test(JSON.stringify(d))).to.eql(false));'],
        [{'key': 'size', 'value': '5'}, {'key': 'locale', 'value': 'ru'}]),
    get('05 discount — скидка в объекте', 'discount',
        'Какая была бы скидка при оплате 600 000 сум (60000000 тийинов) в объекте place_id. Карты нет — NO_CARD, '
        'это правильно. Ничего не резервирует.',
        ['const known = [null, "NO_CARD", "NO_BALANCE"];',
         'pm.test("скидка объекта " + d.discount_percent + " %: " + (d.reason || "применима") + (known.includes(d.reason || null) ? "" : " — впишите в place_id объект со скидкой"),',
         '    () => pm.expect(known.includes(d.reason || null) && d.discount_percent > 0).to.eql(true));',
         'pm.test("сумма " + d.full_amount + ", скидка " + d.discount_amount + ", к оплате " + d.amount,',
         '    () => pm.expect(d.full_amount === 60000000 && d.amount === d.full_amount - d.discount_amount).to.eql(true));'],
        [{'key': 'place_id', 'value': '{{place_id}}'}, {'key': 'amount', 'value': '60000000'}]),
    get('06 discount — нет такого объекта', 'discount', 'Ответ без ошибки: reason = PLACE_NOT_FOUND, сумма полная.',
        ['pm.test("причина: " + d.reason, () => pm.expect(d.reason).to.eql("PLACE_NOT_FOUND"));',
         'pm.test("к оплате полная сумма: " + d.amount, () => pm.expect(d.amount).to.eql(60000000));'],
        [{'key': 'place_id', 'value': NOID}, {'key': 'amount', 'value': '60000000'}]),
    post('07 discount/apply — нет такого платежа', 'discount/apply',
         'Применить скидку к несуществующему платежу: PAYMENT_NOT_FOUND, в базу ничего не пишется.',
         {'payment_id': NOID},
         ['pm.test("причина: " + d.reason, () => pm.expect(d.reason).to.eql("PAYMENT_NOT_FOUND"));',
          'pm.test("платежа в ответе нет", () => pm.expect(d.payment_id === null || d.payment_id === undefined).to.eql(true));']),
    post('08 card/buy — нет такой карты', 'card/buy',
         'Заказ несуществующей карты X7: BAD_TYPE, в базу ничего не пишется. Есть эндпоинт и миграция 09.',
         {'code': 'X7'},
         ['pm.test("причина: " + d.reason, () => pm.expect(d.reason).to.eql("BAD_TYPE"));',
          'pm.test("заказа нет", () => pm.expect(d.payment_id === null || d.payment_id === undefined).to.eql(true));']),
    post_path('09 auth/sdk — вход SDK для касс объектов', 'v1/real-pay/auth/sdk',
              'Обычная оплата в приложении: токен RealPay SDK (EasyTrip_admin2 из v1/real-pay/token). Должен '
              'приходить, как до try/catch в стадиях. Токен из ответа никуда не пересылать.',
              SDK_TOKEN),
    post_path('10 ti auth/sdk — вход SDK кассы Realsoft', 'v1/ti/real-pay/auth/sdk',
              'Покупка карты: токен RealPay SDK кассы Realsoft (EasyTrip_admin3 из v1/real-pay/token). Нужен P04. '
              'Ответ 400 «Realsoft kassasi uchun RealPay tokeni olinmadi» — логин Realsoft не входит: проверьте '
              'стадию EasyTrip_admin3 и активацию кассы. Токен из ответа никуда не пересылать.',
              SDK_TOKEN),
    post('11 cards/buy — нет такой карты', 'cards/buy',
         'Заказ нескольких карт, среди них несуществующая X7: BAD_TYPE, в базу ничего не пишется. Нужны 10 и P05.',
         {'items': [{'code': 'X2', 'quantity': 2}, {'code': 'X7'}]},
         CARDS_BUY_FAIL('BAD_TYPE')),
    post('12 cards/buy — количество −1', 'cards/buy',
         'quantity −1: BAD_QUANTITY, в базу ничего не пишется.',
         {'items': [{'code': 'X2', 'quantity': -1}]},
         CARDS_BUY_FAIL('BAD_QUANTITY')),
    post('13 cards/buy — больше 10 карт', 'cards/buy',
         '11 карт X10 при пределе card_order_max_count = 10: TOO_MANY, в базу ничего не пишется (11 × X10 больше '
         'и предела суммы card_order_max_amount).',
         {'code': 'X10', 'quantity': 11},
         CARDS_BUY_FAIL('TOO_MANY')),
    post('14 cards/buy — пустая корзина', 'cards/buy',
         'Корзина, где у всех карт 0: строки с 0 пропускаются, покупать нечего — NO_ITEMS (до правки 10 от 17.12 '
         'было BAD_QUANTITY). В базу ничего не пишется.',
         {'items': [{'code': 'X10', 'quantity': 0}, {'code': 'X5', 'quantity': 0}, {'code': 'X2', 'quantity': 0}]},
         CARDS_BUY_FAIL('NO_ITEMS')),
]

app_collection = {
    'info': {
        'name': 'easy-trip — бонусные карты, приложение',
        'description': (
            'Проверка API приложения бонусных карт на сервере easy-trip. В базу ничего не пишет; 09 и 10 входят '
            'в RealPay и кешируют токен — как приложение перед оплатой.\n\n'
            '1. Вкладка Variables этой коллекции: вписать в et_token свой токен easy-trip. Значение остаётся '
            'только на этом компьютере, кнопку Share не нажимать.\n'
            '2. Запустить коллекцию целиком (Run). 08 и 10 работают только после 09 и P04, 11–14 и пределы заказа '
            'в 01 — после 10 и P05.\n'
            '3. Токены SDK из ответов 09 и 10 никуда не пересылать.\n\n'
            'Ожидаемые ответы — 00-Обзор.md, «Проверка на сервере». Генерирует tools/gen_postman.py.'),
        'schema': 'https://schema.getpostman.com/json/collection/v2.1.0/collection.json',
    },
    'auth': admin['auth'],
    'event': admin['event'],
    'variable': [
        {'key': 'base', 'value': 'https://easy-trip.com/endpoint/api'},
        {'key': 'et_token', 'value': ''},
        {'key': 'place_id', 'value': '867fec8b-2541-42f7-9237-5ad665fd7998'},
    ],
    'item': app,
}

for path, body in zip(sys.argv[1:3], (admin, app_collection)):
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(body, fh, ensure_ascii=False, indent=2)
        fh.write('\n')
print('requests: admin', len(read) + len(write), ' app', len(app))
