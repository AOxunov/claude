"""Сценарий P01 «Аптеки» на локальных копиях: стадии через эмулятор бонусных карт (emu.py) и данные
02, 03 в базе. Проверяет часы, фильтры, поиск и цены.

  python -I tools/emu_ph.py <emu.py> <папка для временных файлов> [база platon] [база microservice]

Базы по умолчанию — pl_ph (platon с P01) и ms_ph (microservice с 01, 02, 03). Копии одноразовые:
сценарий добавляет аптеки source = 'test' посреди Кызылкума, где своих нет, и в конце их удаляет.
Модуль годится и для импорта: setup() + call() — так стенд (components/serve.py) ходит в те же стадии.
"""
import json
import sys

ns = {'__name__': 'emu'}
eps = {}
psql = emu_call = check = None
P = 'v1/ti/pharmacy/'


def setup(emu_path, work, db_pl='pl_ph', db_ms='ms_ph'):
    """emu.py с подменой баз; эндпоинты раздела — из platon."""
    global psql, emu_call, check
    src = open(emu_path, encoding='utf-8').read()
    saved, sys.argv = sys.argv, ['emu', work]
    try:
        exec(compile(src[:src.rindex('\nmain()')], 'emu.py', 'exec'), ns)
    finally:
        sys.argv = saved
    orig = ns['psql']
    ns['psql'] = lambda db, sql: orig({'platon': db_pl, 'microservice': db_ms}[db], sql)
    psql, emu_call, check = ns['psql'], ns['call'], ns['check']
    rows = psql('platon', """
select json_agg(json_build_object(
        'method', e.method, 'path', e.path, 'auth', e.auth_handler, 'tx', e.has_transaction, 'cache', e.result_cached_seconds,
        'stages', (select json_agg(json_build_object('sort', s.sort_order, 'alias', s.alias, 'handler', s.handler,
                                                     'attributes', s.attributes, 'cond', s.access_condition,
                                                     'state', s.state, 'ser', s.serialize_result) order by s.sort_order)
                   from api_stages s where s.endpoint_id = e.id)))
from api_endpoints e where e.state = 1 and e.path like 'v1/ti/pharmacy/%';""").strip()
    eps.clear()
    eps.update({(x['method'], x['path']): x for x in json.loads(rows or '[]')})


def call(name, **params):
    """(ответ, ошибка). Параметры — строками, как из адреса."""
    body, _, err = emu_call(eps, 'GET', P + name, {k: str(v) for k, v in params.items()}, {})
    return body, err


def ms(sql):
    return psql('microservice', sql).strip()


def near(**params):
    b, err = call('nearest', **params)
    if err:
        raise SystemExit('nearest: ' + err)
    return b


def at(when, **kw):
    """Функция напрямую, со своим временем: через эндпоинт часы не передать."""
    a = {'lat': '44.0', 'lng': '61.0', 'q': None, 'filters': None, 'limit': None, 'locale': 'la', **kw}
    args = ', '.join(ns['lit'](a[k]) for k in ('lat', 'lng', 'q', 'filters', 'limit', 'locale'))
    return json.loads(ms("select project.ti_pharmacy_nearest(%s, timestamp '%s');" % (args, when)))


def med(q, **params):
    b, err = call('medicines', q=q, **params)
    if err:
        raise SystemExit('medicines: ' + err)
    return b


def names(b):
    return [i['name'] for i in b['items']]


def scenario():
    print('== эндпоинты')
    got = {k: (v['auth'], v['tx'], v['cache'], [s['alias'] for s in v['stages']]) for k, v in eps.items()}
    check(got == {('GET', P + x): (None, False, 0, ['r', '_body']) for x in ('nearest', 'medicines')},
          'P01: 2 открытых GET без кэша и транзакции, по 2 стадии', got)

    print('== аптеки рядом')
    b = near(lat='41.3111', lng='69.2797', locale='la')
    d = [i['distance'] for i in b['items']]
    check(b['located'] and b['total'] > 200 and len(b['items']) == 50 and d == sorted(d) and d[-1] <= 5000,
          'центр Ташкента: по расстоянию, не дальше 5 км, 50 штук', (b['total'], d[:3]))
    keys = {'id', 'name', 'rating', 'address', 'area', 'lat', 'lng', 'distance', 'phone', 'delivery', 'status', 'all_day', 'hours',
            'opens', 'opens_in'}
    check(all(set(i) == keys for i in b['items']) and b['has_delivery'] is True, 'поля ответа на месте, аптеки с доставкой есть')
    check(all(i['phone'] is None or (i['phone'].startswith('+998') and len(i['phone']) == 13) for i in b['items']), 'телефоны: +998 и 9 цифр')
    b = near(locale='ru')
    check(not b['located'] and b['total'] > 100 and all(i['distance'] is None for i in b['items']), 'без координат: центр Ташкента, расстояния нет')
    for bad in ({'lat': 'abc', 'lng': '69'}, {'lat': '52.5', 'lng': '13.4'}, {'lat': 'NaN', 'lng': 'Infinity'}, {'lat': "1'; drop", 'lng': ''}):
        b = near(**bad)
        check(not b['located'] and b['total'] > 100, 'координаты %s: не ошибка, а центр Ташкента' % bad)
    check(len(near(lat='41.3', lng='69.2', limit='3')['items']) == 3 and len(near(limit='999')['items']) == 100
          and len(near(limit='-5')['items']) == 50 and len(near(limit='x')['items']) == 50, 'limit: 3, не больше 100, мусор — 50')
    b = near(lat='41.3111', lng='69.2797', filters='near')
    check(0 < b['total'] < 60 and max(i['distance'] for i in b['items']) <= 1000, 'near: до километра', b['total'])
    b = near(lat='41.3111', lng='69.2797', filters='all_day', limit='100')
    check(b['total'] > 10 and all(i['all_day'] and i['status'] == 'open' for i in b['items']), 'all_day: только круглосуточные', b['total'])
    b = near(lat='41.3111', lng='69.2797', filters='delivery', limit='100')
    check(b['total'] > 30 and all(i['delivery'] and i['phone'] for i in b['items']), 'delivery: только с доставкой, у всех есть телефон', b['total'])
    b = near(lat='41.3111', lng='69.2797', filters='open,near,чепуха')
    check(all(i['status'] == 'open' and i['distance'] <= 1000 for i in b['items']), 'фильтры складываются, лишний не мешает')
    langs = {l: near(lat='41.3111', lng='69.2797', q='Dori-Darmon №20', locale=l)['items'][0]['address'] for l in ('uz', 'la', 'ru', 'en', 'de', 'qq')}
    check(langs == {'uz': 'Алай кўчаси', 'la': 'Alay koʻchasi', 'ru': 'улица Алайская', 'en': 'Alay Street', 'de': 'Alay Street',
                    'qq': 'Alay koʻchasi'}, 'адрес на языке страницы', langs)

    print('== поиск аптеки')
    for q in ('Oksimed', 'оксимед', 'OXY', 'Окси мед', 'oxymed'):
        check(near(lat='41.3111', lng='69.2797', q=q)['total'] >= 93, 'сеть OXY med по запросу «%s»' % q)
    a, b = near(q='Grand Pharm', limit='100'), near(q='grandpharm', limit='100')
    check(b['total'] > 15 and {i['id'] for i in b['items']} <= {i['id'] for i in a['items']}, 'Grand Pharm находит всё, что Grandpharm', (a['total'], b['total']))
    a = near(lat='41.3111', lng='69.2797', q='Самарканд', limit='30')
    check(a['total'] > 300 and all(i['area'] in ('Samarkand city', 'Samarkand district') for i in a['items']), 'город: сначала сам Самарканд')
    check(near(q='Samarqand')['total'] == a['total'] == near(q='samarkand')['total'], 'Самарканд, Samarqand и samarkand — одно и то же')
    check(near(lat='41.3111', lng='69.2797', q='Навои Самарканд')['items'][0]['area'] == 'Samarkand city', 'два слова: улица и город')
    check(near(lat='41.3111', lng='69.2797', q='аптека 999')['total'] == 25, 'слово «аптека» не мешает найти «999»')
    for q in ('zzzz', 'фывфыв', "';--", '%%', '()'):
        b = near(lat='41.3111', lng='69.2797', q=q)
        check(b['total'] == (0 if q in ('zzzz', 'фывфыв') else near(lat='41.3111', lng='69.2797')['total']), 'запрос «%s» не ломает поиск' % q, b['total'])

    print('== часы работы')
    ms("""insert into project.ti_pharmacies (source, ext_id, name, lat, lng, is_24_7, has_delivery, rating, phone)
values ('test', 'day', 'День', 44.001, 61, false, false, 4.8, '+998901234567'), ('test', 'night', 'Ночь', 44.002, 61, false, true, null, null),
       ('test', 'lunch', 'Обед', 44.003, 61, false, false, null, null), ('test', 'week', 'Будни', 44.004, 61, false, false, null, null),
       ('test', 'all', 'Всегда', 44.005, 61, true, false, null, null), ('test', 'none', 'Без часов', 44.006, 61, false, false, null, null);
insert into project.ti_pharmacy_hours (pharmacy_id, day_of_week, open_time, close_time)
select p.id, d, h.a::time, h.b::time
from (values ('day', '8:00', '22:00', 1, 7), ('night', '20:00', '10:00', 1, 7), ('lunch', '9:00', '13:00', 1, 7), ('lunch', '14:00', '18:00', 1, 7),
             ('week', '9:00', '24:00', 1, 5)) as h(e, a, b, f, t)
         join project.ti_pharmacies p on p.source = 'test' and p.ext_id = h.e
         cross join generate_series(h.f, h.t) d;""")

    def st(when, **kw):
        return {i['name']: (i['status'], i['hours'], i['opens'], i['opens_in']) for i in at(when, **kw)['items']}

    s = st('2026-12-23 12:00')                                                    # среда
    check(s['День'] == ('open', '08:00–22:00', None, None) and s['Всегда'] == ('open', None, None, None)
          and s['Без часов'] == ('unknown', None, None, None), 'полдень: открыто до 22:00, круглосуточно, неизвестно', s)
    check(s['Ночь'] == ('closed', None, '20:00', 0) and s['Обед'][:2] == ('open', '09:00–13:00'), 'полдень: ночная откроется сегодня в 20:00', s)
    s = st('2026-12-23 13:30')
    check(s['Обед'] == ('closed', None, '14:00', 0), 'обед: откроется в 14:00', s['Обед'])
    s = st('2026-12-23 23:30')
    check(s['День'] == ('closed', None, '08:00', 1) and s['Ночь'][:2] == ('open', '20:00–10:00') and s['Будни'][:2] == ('open', '09:00–24:00'),
          '23:30: дневная — завтра в 8:00, ночная открыта, до полуночи — ещё открыта', s)
    s = st('2026-12-24 00:00')
    check(s['Ночь'][0] == 'open' and s['Будни'] == ('closed', None, '09:00', 0), 'полночь: ночная открыта, вторая закрылась', s)
    check(st('2026-12-24 09:59')['Ночь'][0] == 'open' and st('2026-12-24 10:00')['Ночь'][0] == 'closed', 'ночная закрывается ровно в 10:00')
    check(st('2026-12-23 08:00')['День'][0] == 'open' and st('2026-12-23 07:59')['День'] == ('closed', None, '08:00', 0)
          and st('2026-12-23 22:00')['День'][0] == 'closed', 'границы: в 8:00 открыта, в 22:00 уже нет')
    s = st('2026-12-26 12:00')                                                    # суббота
    check(s['Будни'] == ('closed', None, '09:00', 2), 'суббота: откроется через 2 дня, в понедельник', s['Будни'])
    b = at('2026-12-23 23:30', filters='open')
    check(names(b) == ['Ночь', 'Будни', 'Всегда'] and b['total'] == 3 and b['unknown_hours'] == 1 and b['has_delivery'] is True,
          'open: три открытых, одна без часов — в счётчике', (names(b), b['unknown_hours']))
    check(names(at('2026-12-23 12:00', filters='delivery'))[0] == 'Ночь', 'delivery: ближайшая с доставкой')
    b = at('2026-12-23 12:00', lng='61.0', lat='44.0', limit='1')['items'][0]
    check(b['rating'] == 4.8 and b['phone'] == '+998901234567' and b['distance'] == 111, 'оценка, телефон, расстояние 111 м', b)
    ms("delete from project.ti_pharmacies where source = 'test' and ext_id in ('lunch', 'week');")
    b = at('2026-12-23 12:00')
    check(b['total'] >= 5 and b['items'][-1]['distance'] > 20000, 'рядом меньше пяти — круг расширяется', (b['total'], b['items'][-1]['distance']))
    ms("""delete from project.ti_pharmacies where source = 'test';
insert into project.ti_pharmacies (source, ext_id, name, lat, lng, is_24_7)
select 'test', 'd' || n, 'День ' || n, 45.0 + n * 0.001, 62, false from generate_series(1, 6) n
union all select 'test', 'duty', 'Дежурная', 45.11, 62, true;
insert into project.ti_pharmacy_hours (pharmacy_id, day_of_week, open_time, close_time)
select p.id, d, '08:00', '22:00' from project.ti_pharmacies p cross join generate_series(1, 7) d where p.source = 'test' and not p.is_24_7;""")
    b = at('2026-12-23 23:30', lat='45.0', lng='62.0', filters='open')
    check(names(b) == ['Дежурная'] and 12000 < b['items'][0]['distance'] < 12500, 'ночью рядом всё закрыто — находит дежурную в 12 км', names(b))
    b = at('2026-12-23 12:00', lat='45.0', lng='62.0', filters='open')
    check(b['total'] == 6 and 'Дежурная' not in names(b), 'днём хватает тех, что рядом', names(b))
    ms("delete from project.ti_pharmacies where source = 'test';")
    check(ms("select count(*) from project.ti_pharmacy_hours h left join project.ti_pharmacies p on p.id = h.pharmacy_id where p.id is null;") == '0',
          'часы удаляются вместе с аптекой')

    print('== лекарства')
    for q in ('Paratsetamol', 'Парацетамол', 'paracetamol', 'ПАРАЦЕТАМОЛ', 'Tylenol', 'acetaminophen'):
        i = med(q, locale='la')['items'][0]
        check(i['name'] == 'Paratsetamol' and i['dispensing'] == 'otc' and i['substance'] == 'paracetamol', '«%s» — парацетамол без рецепта' % q, i['name'])
    i = med('Paratsetamol', locale='ru')['items'][0]
    check(i['name'] == 'Парацетамол' and i['substance'] == 'парацетамол' and i['shop']['chain'] == 'dori-darmon' and i['shop']['from'] == 5500
          and i['shop']['to'] >= i['shop']['from'] and i['shop']['count'] == len(i['shop']['packs']) and i['shop']['date'] == '2026-08-25',
          'по-русски, с ценами «Дори-Дармон» на 25.08.2026', i['shop'])
    for q in ('Nurofen', 'Smekta', 'Loratadin', 'Validol', 'Нурофен', 'Smecta', 'Loratadine'):
        b = med(q, locale='en')
        check(b['total'] > 0 and not b['similar'] and b['items'][0]['dispensing'] == 'otc', 'из макета: «%s» находится' % q, names(b)[:3])
    b = med('paratsitamol', locale='la')
    check(b['similar'] and b['items'][0]['name'] == 'Paratsetamol', 'опечатка — похожее', names(b))
    b = med('амоксициллин', locale='ru', limit='5')
    check(len(b['items']) == 5 and b['total'] > 5 and all(i['dispensing'] == 'rx' for i in b['items']) and b['items'][0]['limit']['from'] > 0,
          'антибиотик: по рецепту, есть предельная цена', b['items'][0]['limit'] and b['items'][0]['limit']['from'])
    b = med('амоксициллин', filters='otc')
    check(b['total'] == 0 and b['items'] == [], 'otc: антибиотиков без рецепта нет')
    b = med('ibuprofen', filters='otc', limit='50')
    check(b['total'] > 20 and all(i['dispensing'] in ('otc', 'both') for i in b['items']), 'otc: ибупрофен — только безрецептурный', b['total'])
    b = med('vitamin C', locale='en')
    check(all('ascorbic' in (i['substance'] or '') for i in b['items']), '«vitamin C» — аскорбиновая кислота, а не всё на «к»', names(b))
    for q in ('', 'a', ' ', "' or 1=1 --", '%', 'я' * 500):
        b = med(q)
        check(b['items'] == [] and b['total'] == 0, 'запрос «%s» — пусто, без ошибки' % q[:12], b['total'])
    b, err = call('medicines')
    check(err is None and b['total'] == 0, 'без параметров — пусто, без ошибки', err)
    check(set(med('nurofen')['items'][0]) == {'id', 'name', 'dispensing', 'substance', 'forms', 'shop', 'limit'}, 'поля ответа на месте')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    setup(*sys.argv[1:5])
    scenario()
    print('== итог:', 'ВСЁ ПРОШЛО' if ns['fails'] == 0 else 'ОШИБОК: %d' % ns['fails'])
    sys.exit(1 if ns['fails'] else 0)
