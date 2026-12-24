# -*- coding: utf-8 -*-
"""Какой исходный файл к какой точке и какому языку относится.

Имена файлов от контент-команды не единообразны: «Bukhara Ark EN.pdf»,
«Bukhara_Ark_English.wav», «Bukhara CHor MInor Chinese.wav»,
«Ulugbek Madrasa Uzbek.wav». Поэтому классифицируем по словам, без учёта
регистра. Новую точку — добавить строку в PLACES, новый язык — в LANGS.
"""
import re

# (id точки, ключевые слова в имени файла — все должны встретиться)
PLACES = [
    ('ark',               ['ark']),
    ('kalyan-minaret',    ['minaret']),
    ('samanid-mausoleum', ['samanid']),
    ('lyabi-hauz',        ['labi', 'hauz']),
    ('chor-minor',        ['chor', 'minor']),
    ('ulugbek-abdulaziz', ['ulugbek']),
    # записи пишутся то «Magoki Attari», то «Magoki Attori» — хватает первого слова
    ('magoki-attari',     ['magoki']),
    ('trading-domes',     ['trading', 'domes']),
    # «Naqshband Comple German.wav» — опечатка в имени, поэтому только «naqshband»
    ('bahauddin-naqshband', ['naqshband']),
    ('bolo-hauz',         ['bolo', 'hauz']),
    ('sitorai-mohi-hosa', ['sitorai']),
    ('chashma-ayub',      ['chashma']),
    # «Kosh Madraseh Arabic.wav» — опечатка в имени, поэтому только «kosh»
    ('kosh-madrasah',     ['kosh']),
    ('zindan',            ['zindan']),
]

# код языка -> слова, которыми язык встречается в именах файлов
LANGS = [
    ('uz', ['uzbek', 'uz']),
    ('ru', ['russian', 'ru']),
    ('en', ['english', 'en']),
    ('ar', ['arabic']),
    ('zh', ['chinese']),
    ('ja', ['japanese']),
    ('de', ['german']),
    ('fr', ['french']),
    ('it', ['italian']),
    ('es', ['spanish']),
]
LANG_ORDER = [code for code, _ in LANGS]


def words(name):
    base = re.sub(r'\.[A-Za-z0-9]+$', '', name)
    return [w for w in re.split(r'[\s_()\-]+', base.lower()) if w]


def classify(name):
    """-> (place_id, lang) или (None, None), если имя не распознано."""
    ws = words(name)
    place = None
    for pid, keys in PLACES:
        if all(k in ws for k in keys):
            place = pid
            break
    lang = None
    for code, keys in LANGS:
        if any(k in ws for k in keys):
            lang = code
            break
    return place, lang
