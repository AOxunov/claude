# Генератор коллекции Postman для проверки API админки бонусных карт на сервере easy-trip.
#   python -I tools/gen_postman.py Bonus-easy-trip.postman_collection.json
# Токенов в коллекции нет: et_token пустой, его вписывают в Postman в Current value.
# Проведения розыгрыша, движений фонда и выплат в коллекции нет намеренно: их не откатить.
import json
import sys

API = 'v1/ti/bonus/admin/'

# Ответ платформы — обёртка, сам результат в data.
HEAD = [
    'const j = pm.response.json();',
    'const d = j && j.data !== undefined && j.data !== null ? j.data : j;',
    'pm.test("ответ 200" + (pm.response.code === 200 ? "" : ": " + (j.message || j.error)), () => pm.expect(pm.response.code).to.eql(200));',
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


def events(tests, pre):
    ev = []
    if pre:
        ev.append({'listen': 'prerequest', 'script': {'type': 'text/javascript', 'exec': pre}})
    ev.append({'listen': 'test', 'script': {'type': 'text/javascript', 'exec': HEAD + tests}})
    return ev


def get(name, path, desc, tests, query=None):
    return {'name': name, 'event': events(tests, None),
            'request': {'method': 'GET', 'header': [], 'url': url(API + path, query), 'description': desc}}


def post(name, path, desc, body, tests, pre=None):
    return {'name': name, 'event': events(tests, pre),
            'request': {'method': 'POST',
                        'header': [{'key': 'Content-Type', 'value': 'application/json'}],
                        'body': {'mode': 'raw', 'raw': json.dumps(body, ensure_ascii=False, indent=2),
                                 'options': {'raw': {'language': 'json'}}},
                        'url': url(API + path), 'description': desc}}


def is_array(label):
    return ['pm.test("%s", () => pm.expect(Array.isArray(d)).to.eql(true));' % label]


read = [
    get('01 me — есть ли доступ', 'me',
        'Кто я и открыта ли админка. is_admin = false — нет строки в ti_bonus_admins (база microservice).',
        ['pm.test("is_admin = true (нет — insert в ti_bonus_admins)", () => pm.expect(d.is_admin).to.eql(true));',
         'if (d.is_admin !== true) { ' + STOP + ' }']),
    get('02 health — состояние модуля', 'health',
        'Сводка: ежедневные розыгрыши, цепочка хешей, сверка карт, курс ЦБ. Курс появится после первого '
        'запуска cron TiCurrencyLoad (P01).',
        ['pm.test("ежедневные розыгрыши включены", () => pm.expect(d.daily_draws).to.eql("TOURIST,OBJECT"));',
         'pm.test("цепочка розыгрышей цела", () => pm.expect(d.chain_ok).to.eql(true));',
         'pm.test("карты сходятся с журналом", () => pm.expect(d.card_mismatches).to.eql(0));',
         'pm.test("розыгрышей с ошибкой нет", () => pm.expect(d.draws_with_errors).to.eql(0));',
         'pm.test("курс ЦБ загружен (после первого запуска TiCurrencyLoad)", () => pm.expect(d.rate_fresh).to.eql(true));']),
    get('03 draws — розыгрыши', 'draws',
        'Список розыгрышей. После миграции 07 — ежедневные TOURIST и OBJECT с призом 1.00.',
        ['const daily = (Array.isArray(d) ? d : []).filter((x) => x.kind === "DAILY").map((x) => x.audience);',
         'pm.test("есть ежедневный для туристов", () => pm.expect(daily.includes("TOURIST")).to.eql(true));',
         'pm.test("есть ежедневный для объектов", () => pm.expect(daily.includes("OBJECT")).to.eql(true));'],
        [{'key': 'limit', 'value': '20'}]),
    get('04 fund — фонды', 'fund',
        'Фонды туристов и объектов: остатки и движения. До первых карт — нули.',
        ['pm.test("два фонда: TOURIST и OBJECT", () => pm.expect((Array.isArray(d) ? d : []).map((x) => x.fund).join()).to.eql("TOURIST,OBJECT"));']),
    get('05 fund/ledger — движения фонда', 'fund/ledger', 'До первых карт список пустой.',
        is_array('список (может быть пустым)'), [{'key': 'limit', 'value': '20'}]),
    get('06 winners — победители', 'winners', 'До первых розыгрышей с участниками список пустой.',
        is_array('список (может быть пустым)'), [{'key': 'limit', 'value': '20'}]),
    get('07 errors — сбои', 'errors', 'Сбои модуля и cron розыгрышей. Пустой список — хорошо.',
        is_array('список (может быть пустым)'), [{'key': 'limit', 'value': '20'}]),
]

write = [
    post('08 draw/create — пробный черновик', 'draw/create',
         'Пишет в базу: черновик за период через месяц. Проверяет запись из стадии и призы массивом. '
         'id сохраняется в переменную draw_id, отменяет его запрос 11.',
         {'audience': 'TOURIST', 'date_from': '{{date_from}}', 'date_to': '{{date_to}}', 'prizes': [2, 1],
          'title': 'Проверка API'},
         ['pm.test("черновик создан", () => pm.expect(d.status).to.eql("DRAFT"));',
          'pm.test("призы из массива", () => pm.expect(d.prizes).to.eql("2.00 + 1.00"));',
          'pm.collectionVariables.set("draw_id", d.id || "");',
          'if (!d.id) { ' + STOP + ' }'],
         ['// id прошлого прогона не должен остаться, если этот запрос упадёт',
          'pm.collectionVariables.set("draw_id", "");',
          'const day = (n) => new Date(Date.now() + n * 86400000).toISOString().slice(0, 10);',
          'pm.collectionVariables.set("date_from", day(30));',
          'pm.collectionVariables.set("date_to", day(36));']),
    get('09 draw — черновик целиком', 'draw',
        'Сохранился ли черновик: отдельный запрос читает его из базы.',
        ['pm.test("черновик сохранился в базе", () => pm.expect(d.id).to.eql(pm.collectionVariables.get("draw_id")));',
         'pm.test("два приза", () => pm.expect((d.prizes || []).length).to.eql(2));'],
        [{'key': 'id', 'value': '{{draw_id}}'}]),
    post('10 draw/prizes — новые призы', 'draw/prizes', 'Призы строкой через запятую.',
         {'id': '{{draw_id}}', 'prizes': '3, 2, 1'},
         ['pm.test("призы из строки", () => pm.expect(d.prizes).to.eql("3.00 + 2.00 + 1.00"));']),
    post('11 draw/cancel — отменить пробный', 'draw/cancel',
         'Отменяет пробный черновик. Запускать всегда, если прошёл 08.',
         {'id': '{{draw_id}}', 'reason': 'Проверка API'},
         ['pm.test("черновик отменён", () => pm.expect(d.status).to.eql("CANCELLED"));']),
]

collection = {
    'info': {
        'name': 'easy-trip — бонусные карты, админка',
        'description': (
            'Проверка API админки бонусных карт на сервере easy-trip. Перед запуском вписать в переменную '
            'коллекции et_token свой токен easy-trip (только в Current value, чтобы он не попал в экспорт). '
            'Запускать целиком (Run collection): чтение, потом пробный черновик розыгрыша, он в конце отменяется. '
            'Порядок и ожидаемые ответы — 00-Обзор.md, «Проверка на сервере». Генерирует tools/gen_postman.py.'),
        'schema': 'https://schema.getpostman.com/json/collection/v2.1.0/collection.json',
    },
    'auth': {'type': 'bearer', 'bearer': [{'key': 'token', 'value': '{{et_token}}', 'type': 'string'}]},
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
