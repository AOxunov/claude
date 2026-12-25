"""Аптеки: из файлов OpenStreetMap и «Дори-Дармон» в строки для 02-Аптеки.sql."""
import collections
import math
import re

from sources import read_json
from text import apostrophes, cyr2lat, has_cyr, has_lat, lat2cyr, norm

# Не аптеки или не для покупателя: ветеринарные, склады и опт, медтехника, лаборатории, клиники, закрытые, ошибки карты
SKIP = re.compile(r'вет\W*аптек|ветерин|veter[ie]n|зоо|медтехник|склад|оптов|оптом|агромагазин|agro|hostel|кебаб|sanitariya'
                  r'|научный центр|закры|медсестра|organic bar|роадсайд|узтаминот|mickey|sinevo|поликлиник|med klinika'
                  r'|диет магазин|фитобар', re.I)
GENERIC = {norm(x) for x in ('Аптека', 'Апт', 'Аптек', 'Dorixona', 'Дорихона', 'Apteka', 'Dárixana', "Da'rixana", 'Daʻrixana',
                             "Do'rixona", 'Dorihona', 'Pharmacy', 'Аптечный пункт', 'Dorihona, Аптека', 'Фврматека',
                             'Dorixona Pharmacy Аптека', "Orayliq da'rixana", 'Аптека +', 'Аптека+', 'ека', 'проспект')}
# Сети. Общий телефон — справочная сети: он ставится, только если своего номера у аптеки нет
CHAINS = (('oxymed', re.compile(r'ox[iy]\W*med|окси\W*мед|nika farm servis', re.I), '+998712000303'),
          ('999', re.compile(r'(?<!\d)999(?!\d)'), '+998712020999'),
          ('dori-darmon', re.compile(r'dori\W*darmon|дори\W*дармон', re.I), None))
# OXYmed возит по Ташкенту лекарства без рецепта (oxymed.uz/terms, п. 6.1; oxymed.uz/payment)
DELIVERY = {'oxymed'}
TASHKENT = (41.16, 69.10, 41.44, 69.48)          # «Дори-Дармон» (АО) работает в Ташкенте; в областях — другие фирмы
DAYS = {'mo': 1, 'tu': 2, 'we': 3, 'th': 4, 'fr': 5, 'sa': 6, 'su': 7}


def meters(lat1, lng1, lat2, lng2):
    k = math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot((lat2 - lat1) * 110574, (lng2 - lng1) * 111320 * k)


# ---------- часы ----------
def clock(h, m):
    h, m = int(h), int(m or 0)
    return None if h > 24 or m > 59 or (h == 24 and m) else '%02d:%02d' % (h, m)


def parse_hours(s):
    """opening_hours -> ('24/7', []) | (None, [(день 1..7, с, до)]) | None, если не разобрать."""
    s = s.strip().lower().replace('—', '-').replace('–', '-').rstrip('+')
    if re.fullmatch(r'24/7|(mo-su )?00:00-(24|00):00', s):
        return '24/7', []
    days, last = {}, None
    for rule in re.split(r'\s*;\s*', s):
        m = re.fullmatch(r'(?:([a-z][a-z,\- ]*?)\s+)?((?:\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}\s*,?\s*)+|off)', rule)
        if not m:
            return None
        sel = m.group(1)
        if sel:
            want = []
            for part in sel.replace(' ', '').split(','):
                if part == 'ph':
                    continue
                r = re.fullmatch(r'([a-z]{2})(?:-([a-z]{2}))?', part)
                if not r or r.group(1) not in DAYS or (r.group(2) and r.group(2) not in DAYS):
                    return None
                a, b = DAYS[r.group(1)], DAYS[r.group(2) or r.group(1)]
                want += list(range(a, b + 1)) if a <= b else list(range(a, 8)) + list(range(1, b + 1))
        else:
            want = last if last and days else list(range(1, 8))        # «Mo-Su 9-13; 14-20» — продолжение дня
        spans = []
        if m.group(2) != 'off':
            for h1, m1, h2, m2 in re.findall(r'(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})', m.group(2)):
                a, b = clock(h1, m1), clock(h2, m2)
                if not a or not b or a == b:
                    return None
                spans.append((a, '24:00' if b == '00:00' else b))
        for d in want:
            days[d] = (days.get(d, []) if not sel and last else []) + spans
        last = want
    rows = [(d, a, b) for d in sorted(days) for a, b in days[d]]
    # Меньше трёх часов в день — в карте перепутали: туриста такое «закрыто» обманет
    if not rows or any((int(b[:2]) * 60 + int(b[3:]) - int(a[:2]) * 60 - int(a[3:])) % 1440 < 120 for _, a, b in rows):
        return None
    if len(days) == 7 and all(v == [('00:00', '24:00')] for v in days.values()):
        return '24/7', []
    return None, rows


# ---------- телефон ----------
def parse_phone(s, city):
    for part in re.split(r'[;,/]| {2,}|(?<=\d) (?=\+)', s or ''):
        d = re.sub(r'\D', '', part)
        if len(d) == 12 and d.startswith('998'):
            return '+' + d
        if len(d) == 9 and d[0] in '3456789':
            return '+998' + d
        if len(d) == 7 and city:
            return '+99871' + d
    return None


# ---------- имя ----------
def tidy_name(s):
    s = apostrophes(re.sub(r'["«»“”]', ' ', s or ''))
    s = re.sub(r'^\s*(апт|апи|apt)\b\.?\s*(?!ек)', '', s, flags=re.I)
    s = re.sub(r'\b1401\d\d\b', '', s)                                 # почтовый индекс в имени
    s = re.sub(r'\s+', ' ', s).strip(' .,-')
    s = re.sub(r'[^\W\d_]{4,}', lambda m: m.group(0).capitalize() if m.group(0).isupper() else m.group(0), s)
    if not s or norm(s) in GENERIC or re.search('таомлари|taomlari', s, re.I):      # подписана по соседнему ресторану
        return None
    return s[0].upper() + s[1:]


# ---------- улицы ----------
KIND = r'(улица|проспект|переулок|проезд|тупик|шоссе|бульвар|площадь|тракт)'


def ru_order(s):
    """«Фараби улица» -> «улица Фараби»."""
    return re.sub(r'^(.+?)\s+' + KIND + r'$', r'\2 \1', s, flags=re.I)


def tidy_street(s):
    s = apostrophes(re.sub(r'\s*\((dublyor|дубл[её]р|dubler)\)', '', s or '', flags=re.I))
    s = s.title() if s.isupper() and len(s) > 5 else s
    return re.sub(r'\s+', ' ', s).strip()


UZ_KIND = ((r'^(.+?) shoh koʻchasi$', 'проспект', 'Avenue'), (r'^(.+?) (?:koʻchasi|kochasi|kó?ʻ?shesi)$', 'улица', 'Street'),
           (r'^(.+?) yoʻli$', 'дорога', 'Road'))


def from_uz(la, want):
    """Русского или английского названия на карте нет: «Quruvchilar koʻchasi» -> «улица Курувчилар», «Quruvchilar Street»."""
    for rx, ru, en in UZ_KIND:
        m = re.match(rx, la, re.I)
        if m:
            if want == 'en':
                return m.group(1) + ' ' + en
            return ru + ' ' + lat2cyr(m.group(1)).translate(str.maketrans('қғҳўҚҒҲЎ', 'кгхуКГХУ'))
    return la


def street_names(t):
    """Теги улицы -> (uz, la, ru, en)."""
    name = tidy_street(t.get('name'))
    la = next((x for x in (tidy_street(t.get('name:uz')), name) if x and not has_cyr(x)), '')
    if not la and t.get('name:en'):                                   # Alay Street -> Alay koʻchasi
        la = re.sub(r' (street|avenue|road)$', lambda m: {'street': ' koʻchasi', 'avenue': ' shoh koʻchasi', 'road': ' yoʻli'}[m.group(1).lower()],
                    tidy_street(t['name:en']), flags=re.I)
    la = la or cyr2lat(name)
    ru = tidy_street(t.get('name:ru')) or (name if has_cyr(name) else from_uz(la, 'ru'))
    en = tidy_street(t.get('name:en')) or from_uz(la, 'en')
    return lat2cyr(la), la, ru_order(ru), en


def plain_street(s):
    """Улица, вписанная в саму аптеку и не найденная среди улиц карты."""
    s = tidy_street(s)
    if has_cyr(s):
        ru = ru_order(s)
        return s, cyr2lat(s), ru, cyr2lat(s)
    return lat2cyr(s), s, from_uz(s, 'ru'), from_uz(s, 'en')


def dist_to_way(lat, lng, geom):
    k = math.cos(math.radians(lat))
    pts = [((p['lon'] - lng) * 111320 * k, (p['lat'] - lat) * 110574) for p in geom]
    best = 1e9
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        dx, dy = x2 - x1, y2 - y1
        l2 = dx * dx + dy * dy
        u = 0 if not l2 else max(0, min(1, -(x1 * dx + y1 * dy) / l2))
        best = min(best, math.hypot(x1 + u * dx, y1 + u * dy))
    return best


# ---------- районы ----------
def rings(rel):
    segs = [[(p['lon'], p['lat']) for p in m['geometry']] for m in rel['members']
            if m['type'] == 'way' and m.get('geometry') and m['role'] in ('outer', '')]
    out = []
    while segs:
        r, grown = segs.pop(0), True
        while r[0] != r[-1] and grown:
            grown = False
            for i, s in enumerate(segs):
                joined = (r + s[1:] if s[0] == r[-1] else r + s[::-1][1:] if s[-1] == r[-1]
                          else s + r[1:] if s[-1] == r[0] else s[::-1] + r[1:] if s[0] == r[0] else None)
                if joined:
                    r, grown = joined, True
                    segs.pop(i)
                    break
        out.append(r)
    return out


def inside(x, y, rs):
    c = False
    for r in rs:
        j = len(r) - 1
        for i in range(len(r)):
            (xi, yi), (xj, yj) = r[i], r[j]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                c = not c
            j = i
    return c


FIX_AREA = {'Shayhontohur': 'Shayxontohur', 'Shayxontoxur': 'Shayxontohur'}


def area_names(t):
    la = next((x for x in (t.get('name:uz-Latn'), t.get('name:uz'), t.get('name')) if x and not has_cyr(x)), None)
    la = apostrophes(la or cyr2lat(t.get('name')))
    la = re.sub(r'\s+(tumani|shahri|rayon[iı]|qalas[iı])$', lambda m: ' ' + m.group(1).lower(), la, flags=re.I)
    for a, b in FIX_AREA.items():
        la = la.replace(a, b)
    ru = t.get('name:ru') or la
    en = t.get('name:en') or re.sub(r' tumani$', ' district', re.sub(r' shahri$', '', la))
    low = r'\s(тумани|шаҳри|district|city)$'
    uz, en = (re.sub(low, lambda m: m.group(0).lower(), x, flags=re.I) for x in (t.get('name:uz-Cyrl') or lat2cyr(la), en))
    return uz, la, ru, en


def build(src, report):
    osm = read_json(src['osm_pharmacies'][0])['elements']
    areas = []
    for a in read_json(src['osm_areas'][0])['elements']:
        rs = rings(a)
        if not rs:                                                    # граница нарисована не до конца
            continue
        xs, ys = [p[0] for r in rs for p in r], [p[1] for r in rs for p in r]
        areas.append((a['id'], a['tags'], rs, (min(xs), min(ys), max(xs), max(ys))))
    areas.sort(key=lambda a: (a[3][2] - a[3][0]) * (a[3][3] - a[3][1]))        # город внутри района — первым
    ways = []
    for w in read_json(src['osm_streets'][0])['elements']:
        g = w['geometry']
        ways.append((w['tags'], g, min(p['lat'] for p in g), max(p['lat'] for p in g),
                     min(p['lon'] for p in g), max(p['lon'] for p in g)))
    by_name = {}
    for w in ways:
        for k in ('name', 'name:uz', 'name:ru', 'name:en'):
            if w[0].get(k):
                by_name.setdefault(norm(re.sub(KIND, '', w[0][k], flags=re.I)), w[0])

    # Часы и телефоны «Дори-Дармон»: официальный список сходится с картой по номеру телефона
    official = {}
    for d in read_json(src['dd_points'][0]):
        hm = [re.fullmatch(r'\s*(\d{1,2})00-(\d{1,2})00\s*', d.get(k) or '') for k in ('Ishtartibi', 'Bayramvadamolishkunlari')]
        if not hm[0] or hm[0].group(1) == hm[0].group(2):
            continue
        week = tuple(clock(x, 0) for x in hm[0].groups())
        rest = tuple(clock(x, 0) for x in hm[1].groups()) if hm[1] else None
        rows = [(i, *week) for i in range(1, 6)] + ([(i, *rest) for i in (6, 7)] if rest else [])
        for p in re.split('[,;]', d.get('Telefonraqami') or ''):
            digits = re.sub(r'\D', '', p)[-7:]
            if len(digits) == 7:
                official[digits] = rows

    points, stat, bad_hours = [], collections.Counter(), []
    for e in osm:
        t = e['tags']
        lat, lng = (e['lat'], e['lon']) if 'lat' in e else (e['center']['lat'], e['center']['lon'])
        label = ' '.join(t.get(k, '') for k in ('name', 'name:ru', 'name:en', 'brand', 'operator'))
        if t.get('disused') or SKIP.search(label):
            stat['пропущено: не аптека, опт, закрыта'] += 1
            continue
        city = TASHKENT[0] < lat < TASHKENT[2] and TASHKENT[1] < lng < TASHKENT[3]
        chain = next((c for c in CHAINS if c[1].search(label) and (c[0] != 'dori-darmon' or city)), None)

        name = next((n for n in (tidy_name(t.get(k)) for k in ('name', 'name:ru', 'name:en', 'brand')) if n), None)
        if not name and chain:
            name = {'oxymed': 'OXY med', '999': '999', 'dori-darmon': 'Dori-Darmon'}[chain[0]]
        name_ru, name_la = tidy_name(t.get('name:ru')), None
        if name:
            en = tidy_name(t.get('name:en'))
            name_la = en if en and not has_cyr(en) else cyr2lat(name) if has_cyr(name) else None
            name_la = name_la if name_la != name else None
            name_ru = name_ru if name_ru and name_ru != name and has_cyr(name_ru) else None

        raw_phones = ';'.join(t.get(k, '') for k in ('phone', 'contact:phone') if t.get(k))
        phone = parse_phone(raw_phones, city)
        hours, note = None, t.get('opening_hours')
        if note:
            hours = parse_hours(note)
            if hours is None:
                bad_hours.append(note)
        if chain and chain[0] == 'dori-darmon':
            hit = next((official[d] for d in (re.sub(r'\D', '', x)[-7:] for x in re.split('[;,]', raw_phones)) if d in official), None)
            if hit:
                hours = (None, hit)
                stat['часы из списка «Дори-Дармон»'] += 1
        if not phone and chain and chain[2]:
            phone = chain[2]
            stat['телефон справочной сети'] += 1

        own = tidy_street(t.get('addr:street'))
        if own and len(own) > 3 and not re.search(r'mavze|кварт|блок|микрорайон|daha', own, re.I):
            hit = by_name.get(norm(re.sub(KIND, '', own, flags=re.I)))
            street = street_names(hit) if hit else plain_street(own)
        else:
            own, near = None, None
            for w in ways:
                if w[2] - .0007 <= lat <= w[3] + .0007 and w[4] - .001 <= lng <= w[5] + .001:
                    d = dist_to_way(lat, lng, w[1])
                    if d <= 70 and (near is None or d < near[0]):
                        near = (d, w[0])
            street = street_names(near[1]) if near else None
            stat['улица — ближайшая на карте' if near else 'без улицы'] += 1
        house = (t.get('addr:housenumber') or '').strip()
        house = house if own and re.fullmatch(r'\d{1,4}(\s?[A-Za-zА-Яа-я])?(/\d{1,3})?', house) else ''
        addr = [('%s %s' % (s, house)).strip()[:300] for s in street] if street else [None] * 4
        area = next((a for a in areas if a[3][0] <= lng <= a[3][2] and a[3][1] <= lat <= a[3][3] and inside(lng, lat, a[2])), None)
        points.append({'ext': '%s/%d' % (e['type'], e['id']), 'name': name, 'name_la': name_la, 'name_ru': name_ru,
                       'chain': chain[0] if chain else None, 'area': area[0] if area else None, 'addr': addr,
                       'lat': round(lat, 6), 'lng': round(lng, 6), 'phone': phone,
                       'delivery': bool(city and chain and chain[0] in DELIVERY),
                       'all_day': bool(hours and hours[0]), 'hours': hours[1] if hours else []})

    # Одна аптека дважды: точка и здание на одном месте. Остаётся та, о которой известно больше
    points.sort(key=lambda p: (-bool(p['name']), -(p['all_day'] or bool(p['hours'])), -bool(p['phone']), p['ext']))
    kept, grid = [], collections.defaultdict(list)
    for p in points:
        cell = (int(p['lat'] * 1000), int(p['lng'] * 1000))
        near = [k for i in (-1, 0, 1) for j in (-1, 0, 1) for k in grid[(cell[0] + i, cell[1] + j)]]
        same = next((k for k in near if meters(p['lat'], p['lng'], k['lat'], k['lng']) < (45 if p['name'] and k['name'] and (
            norm(p['name']) == norm(k['name']) or (p['chain'] and p['chain'] == k['chain'])) else 12 if not p['name'] else 0)), None)
        if same:
            stat['дубли на карте'] += 1
            continue
        kept.append(p)
        grid[cell].append(p)
    kept.sort(key=lambda p: (p['area'] or 0, p['ext']))
    used = {p['area'] for p in kept}
    area_rows = [(a[0], *area_names(a[1])) for a in sorted(areas, key=lambda a: a[0]) if a[0] in used]

    report('аптек на карте %d, взято %d' % (len(osm), len(kept)))
    for k, v in stat.most_common():
        report('  %s: %d' % (k, v))
    report('  с именем: %d, с телефоном: %d, с часами: %d (из них 24/7: %d), с улицей: %d' % (
        sum(bool(p['name']) for p in kept), sum(bool(p['phone']) for p in kept),
        sum(p['all_day'] or bool(p['hours']) for p in kept), sum(p['all_day'] for p in kept), sum(bool(p['addr'][0]) for p in kept)))
    report('  с доставкой: %d' % sum(p['delivery'] for p in kept))
    report('  сети: %s' % dict(collections.Counter(p['chain'] for p in kept if p['chain'])))
    report('  часы не разобраны: %s' % bad_hours)
    return area_rows, kept
