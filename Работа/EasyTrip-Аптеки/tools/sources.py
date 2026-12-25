"""Источники данных раздела «Аптеки»: скачать и прочитать. Всё открыто, ключей нет.

  osm_pharmacies  OpenStreetMap (Overpass): аптеки Узбекистана. Лицензия ODbL, на странице нужна подпись
  osm_streets     OpenStreetMap: улицы в 70 м от аптек — адрес там, где его не вписали
  osm_areas       OpenStreetMap: границы районов и городов
  registry        data.egov.uz, набор 1-007-0085: реестр лекарств Минздрава (рецепт нужен или нет)
  limits          mpa.uz: предельные цены, xlsx (кнопка «Excel» на странице «Референт нархлар»)
  catalog         mpa.uz: каталог лекарств, xlsx — сверить отпуск по рецепту
  dd_points       data.egov.uz, набор 4-025-0008: аптеки «Дори-Дармон», часы и телефоны
  dd_prices       data.egov.uz, набор 4-025-0007: цены сети «Дори-Дармон»
  dd_meta         data.egov.uz: карточка этого набора, из неё — дата цен
  substances      Wikidata (зеркало QLever): вещества по коду АТХ, английские и русские названия, CC0

Файлы лежат в папке raw и второй раз не качаются; обновить — удалить файл или запустить с --fetch.
"""
import datetime
import json
import os
import re
import time
import urllib.parse
import urllib.request
import zipfile
from xml.etree import ElementTree as ET

AGENT = 'pharmacy-list-import/1.0'
OVERPASS = ('https://overpass-api.de/api/interpreter', 'https://maps.mail.ru/osm/tools/overpass/api/interpreter')
UZ = '[out:json][timeout:90];area["ISO3166-1"="UZ"][admin_level=2]->.a;'
EGOV = 'https://data.egov.uz/apiData/MainData/GetByFile?fileType=1&tableType=2&lang=3&id='
SPARQL = ('PREFIX wdt: <http://www.wikidata.org/prop/direct/> PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#> '
          'PREFIX skos: <http://www.w3.org/2004/02/skos/core#> '
          'SELECT ?atc ?l WHERE { ?d wdt:P267 ?atc . ?d %s ?l . FILTER(LANG(?l)="%s") }')

OSM = {
    'osm_pharmacies': UZ + 'nwr["amenity"="pharmacy"](area.a);out tags center;',
    'osm_streets': UZ + 'nwr["amenity"="pharmacy"](area.a)->.p;way(around.p:70)["highway"]["name"];out tags geom;',
    'osm_areas': UZ + 'rel(area.a)["boundary"="administrative"]["admin_level"~"^(5|6)$"];out geom;',
}
EGOV_IDS = {
    'registry': '6b1bd6dc24304bd66c6d38ea',
    'dd_points': '611f2f1b6b77f33d51a10a6a',
    'dd_prices': '611f2d8f6b77f33d51a10a66',
}


def http(url, data=None, accept='application/json', timeout=100):
    req = urllib.request.Request(url, data=data, headers={'User-Agent': AGENT, 'Accept': accept})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def overpass(query):
    err = None
    for host in OVERPASS:
        try:
            raw = http(host, urllib.parse.urlencode({'data': query}).encode())
            if json.loads(raw.decode('utf-8')).get('elements'):
                return raw
            err = 'пустой ответ'
        except Exception as e:                                       # noqa: BLE001 — идём к зеркалу
            err = e
        time.sleep(2)
    raise SystemExit('Overpass не ответил: %s' % err)


def substances():
    out = {}
    for key, prop, lang in (('en', 'rdfs:label', 'en'), ('ru', 'rdfs:label', 'ru'), ('alt', 'skos:altLabel', 'en')):
        raw = http('https://qlever.dev/api/wikidata', urllib.parse.urlencode({'query': SPARQL % (prop, lang)}).encode(),
                   'application/sparql-results+json')
        out[key] = [[x['atc']['value'], x['l']['value']] for x in json.loads(raw.decode('utf-8'))['results']['bindings']]
    return json.dumps(out, ensure_ascii=False).encode('utf-8')


def fetch(raw_dir, force=False):
    """Скачать недостающее. Возвращает {имя: (путь, дата файла)}."""
    os.makedirs(raw_dir, exist_ok=True)
    today = datetime.date.today().strftime('%d.%m.%Y')
    jobs = {n: (n + '.json', lambda q=q: overpass(q)) for n, q in OSM.items()}
    jobs.update({n: (n + '.json', lambda i=i: http(EGOV + i)) for n, i in EGOV_IDS.items()})
    jobs['limits'] = ('limits.xlsx', lambda: http(
        'https://api.mpa.uz/drug-catalog-api/v2/referent-price/excel?date=' + today, accept='*/*'))
    jobs['catalog'] = ('catalog.xlsx', lambda: http(
        'https://api.mpa.uz/drug-catalog-api/v1/drugs/download-excel?lang=uz', accept='*/*'))
    jobs['dd_meta'] = ('dd_meta.json', lambda: http(
        'https://data.egov.uz/apiClient/main/gettable?limit=1&offset=0&text=' + urllib.parse.quote('4-025-0007')))
    jobs['substances'] = ('substances.json', substances)
    out = {}
    for name, (fname, load) in jobs.items():
        path = os.path.join(raw_dir, fname)
        if force or not os.path.isfile(path):
            data = load()
            with open(path, 'wb') as f:
                f.write(data)
            print('  скачано %-15s %8d КБ' % (name, len(data) // 1024), flush=True)
        out[name] = (path, datetime.date.fromtimestamp(os.path.getmtime(path)))
    return out


def read_json(path):
    with open(path, encoding='utf-8-sig') as f:
        return json.load(f)


NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def read_xlsx(path):
    """Первый лист xlsx построчно: общие строки и ячейки, без сторонних библиотек."""
    def col(ref):
        n = 0
        for ch in re.match(r'[A-Z]+', ref).group(0):
            n = n * 26 + ord(ch) - 64
        return n - 1

    with zipfile.ZipFile(path) as z:
        names, shared = z.namelist(), []
        if 'xl/sharedStrings.xml' in names:
            for _, el in ET.iterparse(z.open('xl/sharedStrings.xml')):
                if el.tag == NS + 'si':
                    shared.append(''.join(t.text or '' for t in el.iter(NS + 't')))
                    el.clear()
        sheet = next(n for n in names if n.startswith('xl/worksheets/sheet'))
        for _, el in ET.iterparse(z.open(sheet)):
            if el.tag != NS + 'row':
                continue
            row = {}
            for c in el.iter(NS + 'c'):
                v = c.find(NS + 'v')
                if c.get('t') == 's':
                    val = shared[int(v.text)] if v is not None else ''
                elif c.get('t') == 'inlineStr':
                    val = ''.join(x.text or '' for x in c.iter(NS + 't'))
                else:
                    val = v.text if v is not None else ''
                row[col(c.get('r'))] = val or ''
            el.clear()
            yield [row.get(i, '') for i in range(max(row) + 1)] if row else []
