"""Сборка 02-Аптеки.sql и 03-Лекарства.sql из открытых источников.

  python -I tools/build_data.py <папка для скачанного> [--fetch]

Без --fetch берёт то, что уже скачано. С --fetch качает заново (около минуты). Обновить данные на
сервере — запустить с --fetch и накатить оба файла: ручные правки (is_locked), доставка, оценки и
аптеки source = 'manual' сохранятся.
"""
import collections
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_medicines  # noqa: E402
import build_points  # noqa: E402
import sources  # noqa: E402
from text import q, values  # noqa: E402

ROOT = os.path.dirname(HERE)
LINE = '-- ' + '=' * 85


def write(name, text):
    path = os.path.join(ROOT, name)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    print('записан %s, %d КБ' % (name, os.path.getsize(path) // 1024))


def head(title, lines):
    return '\n'.join([LINE, '-- ' + title, '--'] + [('-- ' + x).rstrip() for x in lines] + [LINE, '', 'begin;',
                     "set local lock_timeout = '5s';", 'set local role project;', ''])


def points_sql(areas, points, date):
    spans = []
    for p in points:
        by = collections.OrderedDict()
        for d, a, b in p['hours']:
            by.setdefault((a, b), []).append(d)
        spans += [(p['ext'], '{%s}' % ','.join(map(str, ds)), a, b) for (a, b), ds in by.items()]
    rows = [(p['ext'], p['name'], p['name_la'], p['name_ru'], p['chain'], p['area'], *p['addr'], p['lat'], p['lng'], p['phone'],
             p['all_day'], p['delivery']) for p in points]
    return head('Аптеки easy-trip, данные 02 (%s): %d аптек из OpenStreetMap и %d районов.' % (date, len(points), len(areas)), [
        'База — microservice, после 01-DDL.sql. Файл собран tools/build_data.py, руками не править.',
        'Источник — © OpenStreetMap contributors, лицензия ODbL: подпись стоит внизу раздела.',
        'Часы и телефоны части аптек «Дори-Дармон» — data.egov.uz, набор 4-025-0008.',
        'Доставка отмечена у аптек OXYmed в Ташкенте — по условиям сети на oxymed.uz.',
        '',
        'Повторный запуск обновляет аптеки по (source, ext_id). Не трогает: строки с is_locked = true,',
        "доставку, оценки и аптеки source = 'manual'. Чего больше нет на карте — is_active = false.",
    ]) + """
-- 1. Районы и города
insert into project.ti_pharmacy_areas (id, name_uz, name_la, name_ru, name_en)
values %s
on conflict (id) do update set name_uz = excluded.name_uz,
                               name_la = excluded.name_la,
                               name_ru = excluded.name_ru,
                               name_en = excluded.name_en;

-- 2. Аптеки
insert into project.ti_pharmacies as t (source, ext_id, name, name_la, name_ru, chain, area_id, address_uz, address_la, address_ru,
                                        address_en, lat, lng, phone, is_24_7, has_delivery)
select 'osm', v.*
from (values %s)
         as v(ext_id, name, name_la, name_ru, chain, area_id, address_uz, address_la, address_ru, address_en, lat, lng, phone, is_24_7,
              has_delivery)
on conflict (source, ext_id) do update set name = excluded.name,
                                           name_la = excluded.name_la,
                                           name_ru = excluded.name_ru,
                                           chain = excluded.chain,
                                           area_id = excluded.area_id,
                                           address_uz = excluded.address_uz,
                                           address_la = excluded.address_la,
                                           address_ru = excluded.address_ru,
                                           address_en = excluded.address_en,
                                           lat = excluded.lat,
                                           lng = excluded.lng,
                                           phone = excluded.phone,
                                           is_24_7 = excluded.is_24_7,
                                           is_active = true,
                                           updated_at = now()
where not t.is_locked;

-- Чего в новой загрузке нет, скрываем: у обновлённых строк updated_at — время этой транзакции
update project.ti_pharmacies
set is_active = false, updated_at = now()
where source = 'osm' and is_active and not is_locked and updated_at < now();

-- 3. Часы работы: сначала убираем прежние, потом вписываем свежие
delete from project.ti_pharmacy_hours h
    using project.ti_pharmacies p
where p.id = h.pharmacy_id and p.source = 'osm' and not p.is_locked;

insert into project.ti_pharmacy_hours (pharmacy_id, day_of_week, open_time, close_time)
select p.id, d.day, v.open_time::time, v.close_time::time
from (values %s) as v(ext_id, days, open_time, close_time)
         join project.ti_pharmacies p on p.source = 'osm' and p.ext_id = v.ext_id and not p.is_locked
         cross join lateral unnest(v.days::smallint[]) as d(day);

-- 4. Область района — по точкам аптек внутри него (fn_region_id, как у places)
update project.ti_pharmacy_areas a
set region_id = x.region_id
from (select p.area_id, mode() within group (order by project.fn_region_id(p.lat::numeric, p.lng::numeric)) as region_id
      from project.ti_pharmacies p
      where p.area_id is not null
      group by p.area_id) x
where x.area_id = a.id;

commit;

-- Проверка: ждём %d аптек, %d районов, %d с часами (вместе с круглосуточными), у всех районов есть область
select (select count(*) from project.ti_pharmacies where source = 'osm' and is_active)            as pharmacies,
       (select count(*) from project.ti_pharmacy_areas)                                           as areas,
       (select count(*) from project.ti_pharmacies p where source = 'osm' and is_active
           and (is_24_7 or exists (select 1 from project.ti_pharmacy_hours h where h.pharmacy_id = p.id))) as with_hours,
       (select count(*) from project.ti_pharmacy_areas where region_id is null)                   as areas_without_region;
""" % (values(areas), values(rows, ' ' * 13), values(spans, ' ' * 13), len(points), len(areas),
       sum(p['all_day'] or bool(p['hours']) for p in points))


def medicines_sql(meds, prices, dates, date):
    def med(m):
        return '(%s)' % ', '.join([q(x) for x in m[:7]] + ["'{%s}'" % ','.join(m[7])])

    def money(v):
        return '%d' % v if v == int(v) else '%.2f' % v

    # Цены — кусками: один insert на 10 тысяч строк DataGrip разбирает долго
    blocks = []
    limits = [p for p in prices if p[1] == 'limit']
    for i in range(0, len(limits), 2500):
        blocks.append('insert into project.ti_medicine_prices (medicine_id, kind, pack, price, priced_at)\n'
                      "select v.id, 'limit', v.pack, v.price, date '%s'\nfrom (values " % dates['limit']
                      + ',\n             '.join('(%d, %s, %s)' % (p[0], q(p[3]), money(p[5])) for p in limits[i:i + 2500])
                      + ') as v(id, pack, price);')
    blocks.append('insert into project.ti_medicine_prices (medicine_id, kind, chain, pack, country, price, priced_at)\n'
                  "select v.id, 'shop', v.chain, v.pack, v.country, v.price, date '%s'\nfrom (values " % dates['shop']
                  + ',\n             '.join('(%d, %s, %s, %s, %s)' % (p[0], q(p[2]), q(p[3]), q(p[4]), money(p[5]))
                                            for p in prices if p[1] == 'shop') + ') as v(id, chain, pack, country, price);')
    body = '\n\n'.join(blocks)
    n = collections.Counter(p[1] for p in prices)
    return head('Аптеки easy-trip, данные 03 (%s): %d лекарств и %d цен.' % (date, len(meds), len(prices)), [
        'База — microservice, после 01-DDL.sql. Файл собран tools/build_data.py, руками не править.',
        'Источники:',
        '  - лекарства и отпуск по рецепту — реестр Минздрава, data.egov.uz, набор 1-007-0085;',
        '  - предельные розничные цены (limit, %d) — mpa.uz, список на %s;' % (n['limit'], dates['limit']),
        '  - цены «Дори-Дармон» (shop, %d) — data.egov.uz, набор 4-025-0007 от %s;' % (n['shop'], dates['shop']),
        '  - международные названия веществ — Wikidata.',
        '',
        'Повторный запуск заменяет лекарства и цены целиком: больше на них ничего не ссылается.',
    ]) + """
-- where true — чтобы DataGrip не останавливал запуск вопросом про delete без where
delete from project.ti_medicine_prices where true;
delete from project.ti_medicines where true;

insert into project.ti_medicines (id, name, name_la, dispensing, substance, substance_en, aliases, forms)
values %s;

%s

commit;

-- Проверка: ждём %d лекарств (без рецепта — %d), цен limit — %d, shop — %d
select (select count(*) from project.ti_medicines)                             as medicines,
       (select count(*) from project.ti_medicines where dispensing = 'otc')    as otc,
       (select count(*) from project.ti_medicine_prices where kind = 'limit')  as limit_prices,
       (select count(*) from project.ti_medicine_prices where kind = 'shop')   as shop_prices;
""" % (',\n       '.join(med(m) for m in meds), body, len(meds), sum(m[3] == 'otc' for m in meds), n['limit'], n['shop'])


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src = sources.fetch(sys.argv[1], '--fetch' in sys.argv)
    date = src['osm_pharmacies'][1].strftime('%d.%m.%Y')
    areas, points = build_points.build(src, print)
    write('02-Аптеки.sql', points_sql(areas, points, date))
    meds, prices, _ = build_medicines.build(src, print)
    dates = {'limit': src['limits'][1].isoformat(), 'shop': sources.read_json(src['dd_meta'][0])['result']['data'][0]['updateDate'][:10]}
    write('03-Лекарства.sql', medicines_sql(meds, prices, dates, date))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
