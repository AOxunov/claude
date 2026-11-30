# Генератор коллекции Postman для проверки API админки бонусных карт на сервере easy-trip.
#   python -I tools/gen_postman.py Bonus-easy-trip.postman_collection.json
# Токенов в коллекции нет: et_token пустой, его вписывают в Postman (в v12 — значение, в старых
# версиях — Current value; и то и другое остаётся только на этом компьютере).
# Проведения розыгрыша, движений фонда и выплат в коллекции нет намеренно: их не откатить.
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

collection = {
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

with open(sys.argv[1], 'w', encoding='utf-8', newline='\n') as fh:
    json.dump(collection, fh, ensure_ascii=False, indent=2)
    fh.write('\n')
print('requests:', len(read) + len(write))
