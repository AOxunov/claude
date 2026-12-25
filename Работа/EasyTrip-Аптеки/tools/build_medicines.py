"""Лекарства: реестр Минздрава, предельные цены mpa.uz и цены «Дори-Дармон» -> строки 03-Лекарства.sql.

Одна карточка — торговое название и отпуск (без рецепта / по рецепту): «Парацетамол» в таблетках
продают свободно, а раствор для капельниц — по рецепту, и это две карточки.
"""
import collections
import re

from sources import read_json, read_xlsx
from text import cyr2lat, has_cyr, norm

DISP = {'retseptsiz': 'otc', 'retsept_boyicha': 'rx', 'ikkalasi': 'both'}
FORMS = {'tabletka': 'tablet', 'kapsula': 'capsule', 'sirop': 'syrup', 'suyuq_ichish_yoki_tashqi': 'liquid',
         'surtma_krem_gel': 'cream', 'tomchi': 'drops', 'shamcha': 'supp', 'sprey_ingalyatsiya': 'spray',
         'kukun_granula': 'powder', 'plastir': 'patch', 'inyeksiya': 'injection', 'infuziya': 'infusion',
         'osimlik_xomashyosi': 'herb', 'boshqa': 'other'}
ORDER = list(FORMS.values())
# Сокращения в прайсе «Дори-Дармон» -> форма: по ней цена попадает в нужную карточку
SHOP_FORMS = (('infusion', r'инф'), ('injection', r'д/ин|в/в|в/м|для инъ|амп'), ('supp', r'супп|свеч'), ('tablet', r'таб|драже'),
              ('capsule', r'капс'), ('syrup', r'сироп'), ('drops', r'капли'), ('spray', r'спрей|аэр|ингал'),
              ('cream', r'мазь|крем|гель|линимент'), ('powder', r'пор|саше|гран'), ('liquid', r'р-р|сусп|настойка|эмульс'))
# Страны из прайса «Дори-Дармон»
COUNTRIES = {
    'УЗБЕКИСТОН': 'UZ', 'РОССИЯ': 'RU', 'УКРАИНА': 'UA', 'ГЕРМАНИЯ': 'DE', 'ИНДИЯ': 'IN', 'ВЕНГРИЯ': 'HU', 'СЛОВЕНИЯ': 'SI',
    'БЕЛАРУСЬ': 'BY', 'КИТАЙ': 'CN', 'ФРАНЦИЯ': 'FR', 'ПОЛЬША': 'PL', 'МОЛДОВА': 'MD', 'ТУРЦИЯ': 'TR', 'ИСПАНИЯ': 'ES',
    'ИТАЛИЯ': 'IT', 'АВСТРИЯ': 'AT', 'ШВЕЙЦАРИЯ': 'CH', 'ГРУЗИЯ': 'GE', 'ЛАТВИЯ': 'LV', 'БОЛГАРИЯ': 'BG', 'РУМЫНИЯ': 'RO',
    'ВЕЛИКОБРИТАНИЯ': 'GB', 'КОРЕЯ': 'KR', 'ВЬЕТНАМ': 'VN', 'ПАКИСТАН': 'PK', 'ГРЕЦИЯ': 'GR', 'БЕЛЬГИЯ': 'BE', 'СЕРБИЯ': 'RS',
    'ДАНИЯ': 'DK', 'ЧЕХИЯ': 'CZ', 'НИДЕРЛАНДЫ': 'NL', 'ИРЛАНДИЯ': 'IE', 'ЯПОНИЯ': 'JP', 'КАЗАХСТАН': 'KZ', 'АРМЕНИЯ': 'AM',
    'ЕГИПЕТ': 'EG', 'ИОРДАНИЯ': 'JO', 'ХОРВАТИЯ': 'HR', 'МАКЕДОНИЯ': 'MK', 'США': 'US', 'ЛИТВА': 'LT', 'ФИНЛЯНДИЯ': 'FI',
    'ПОРТУГАЛИЯ': 'PT', 'БАНГЛАДЕШ': 'BD', 'КИПР': 'CY', 'ИРАН': 'IR', 'АРГЕНТИНА': 'AR', 'ЭСТОНИЯ': 'EE', 'АНГЛИЯ': 'GB'}
# Чем пользуются приезжие у себя: марка -> вещество. Ищут «Tylenol», находят парацетамол
BRANDS = {
    'N02BE01': 'Tylenol, Panadol, Calpol, Doliprane, Efferalgan, Dafalgan, Ben-u-ron', 'M01AE01': 'Advil, Motrin, Brufen',
    'N02BA01': 'Bayer, Ecotrin', 'M01AE02': 'Aleve, Naprosyn', 'M01AB05': 'Voltaren, Cataflam', 'M02AA15': 'Voltaren',
    'A07DA03': 'Imodium', 'R06AE07': 'Zyrtec, Reactine', 'R06AX13': 'Claritin, Clarityn', 'R06AA02': 'Benadryl',
    'R06AX26': 'Allegra, Telfast', 'A02BC01': 'Prilosec, Losec', 'A02BC02': 'Protonix', 'A07CA': 'ORS, rehydration salts, Pedialyte',
    'A03FA01': 'Reglan, Cerucal', 'A04AA01': 'Zofran', 'A06AB02': 'Dulcolax', 'A06AD11': 'Duphalac', 'R01AA07': 'Otrivin',
    'R01AA05': 'Afrin', 'R05CB01': 'Fluimucil', 'R05CB06': 'Mucosolvan', 'R03AC02': 'Ventolin, albuterol', 'D08AG02': 'Betadine',
    'D01AC01': 'Canesten', 'J01CR02': 'Augmentin', 'J01FA10': 'Zithromax', 'J01MA02': 'Cipro', 'A03AX13': 'Gas-X',
    'A03AD02': 'No-Spa', 'A03BB01': 'Buscopan', 'N02CC01': 'Imitrex, Imigran', 'R06AD02': 'Phenergan', 'A11GA01': 'vitamin C',
    'A11CC05': 'vitamin D3', 'G03AD01': 'Plan B, morning-after pill', 'A10BA02': 'Glucophage', 'H03AA01': 'Synthroid, Euthyrox',
    'C10AA05': 'Lipitor', 'C10AA07': 'Crestor', 'C08CA01': 'Norvasc', 'C09CA01': 'Cozaar', 'C09AA03': 'Zestril'}
# Международные названия веществ, которых нет в Wikidata под русским именем
INN_EN = dict(x.split('=') for x in (
    'аргинин=arginine|сульбактам=sulbactam|аспарагиновая кислота=aspartic acid|валин=valine|изолейцин=isoleucine|'
    'лейцин=leucine|аскорбиновая кислота=ascorbic acid|треонин=threonine|гистидин=histidine|метионин=methionine|'
    'фенилаланин=phenylalanine|аланин=alanine|цефоперазон=cefoperazone|тирозин=tyrosine|пролин=proline|серин=serine|'
    'глутаминовая кислота=glutamic acid|цистеин=cysteine|клавулановая кислота=clavulanic acid|меглюмин=meglumine|'
    'орнидазол=ornidazole|фенирамин=pheniramine|миконазол=miconazole|цистин=cystine|тиазотовая кислота=thiazotic acid|'
    'орнитин=ornithine|валсартан=valsartan|тиоколхикозид=thiocolchicoside|питофенон=pitofenone|'
    'фенпивериния бромид=fenpiverinium bromide|сульфаметоксазол=sulfamethoxazole|таурин=taurine|'
    'кальция пантотенат=calcium pantothenate|колекальциферол=cholecalciferol|симетикон=simethicone|артикаин=articaine|'
    'эпинефрин=epinephrine|дапоксетин=dapoxetine|салметерол=salmeterol|цетилпиридиния хлорид=cetylpyridinium chloride|'
    'дутастерид=dutasteride|левоментол=levomenthol|тиоктилат=thioctic acid|инсулин человеческий=human insulin|'
    'гопантеновая кислота=hopantenic acid|пантенол=panthenol|беклометазон=beclometasone|албендазол=albendazole|'
    'гидрокортизон=hydrocortisone|грамицидин c=gramicidin s|велпатасвир=velpatasvir|сакубитрил=sacubitril|'
    'карбидопа=carbidopa|дицикловерин=dicycloverine|адапален=adapalene|хлорзоксазон=chlorzoxazone|'
    'этилметилгидроксипиридина сукцинат=ethylmethylhydroxypyridine succinate|сульфатиазол=sulfathiazole|'
    'ледипасвир=ledipasvir|дезогестрел=desogestrel|диметинден=dimetindene|кокарбоксилаза=cocarboxylase|'
    'эноксолон=enoxolone|дименгидринат=dimenhydrinate|левосальбутамол=levosalbutamol|'
    'олмесартан медоксомил=olmesartan medoxomil|бензобарбитал=benzobarbital|деквалиния хлорид=dequalinium chloride|'
    'бензалкония хлорид=benzalkonium chloride|тиротрицин=tyrothricin|азилсартан медоксомил=azilsartan medoxomil|'
    'эконазол=econazole|серрапептаза=serrapeptase|гепарин натрия=heparin sodium|глицерол=glycerol|'
    'оксибупрокаин=oxybuprocaine|имипенем=imipenem|циластатин=cilastatin|фитоменадион=phytomenadione|'
    'пиперациллин=piperacillin|гиалуронидаза=hyaluronidase|носкапин=noscapine|азоксимера бромид=azoximer bromide|'
    'неостигмина бромид=neostigmine bromide|амилметакрезол=amylmetacresol|карнитин=carnitine|вонопразан=vonoprazan|'
    'гексэтидин=hexetidine|натрия пикосульфат=sodium picosulfate|эритромицин=erythromycin|изоконазол=isoconazole|'
    'ирбесартан=irbesartan|лерканидипин=lercanidipine|локсопрофен=loxoprofen|этакридин=ethacridine|'
    'диоксидин=hydroxymethylquinoxalindioxide|декстран=dextran|дексхлорфенирамин=dexchlorpheniramine|'
    'гипромеллоза=hypromellose|кармеллоза=carmellose|оксоламин=oxolamine|мепирамин=mepyramine').split('|'))
SMALL = {'ДЛЯ', 'ПРИ', 'БЕЗ', 'ОТ', 'ПО', 'С', 'СО', 'И', 'В', 'НА', 'ЗА', 'ИЗ'}


def country(s):
    s = re.sub(r'\s+', ' ', (s or '').upper()).strip()
    return COUNTRIES.get(s) or next((c for n, c in COUNTRIES.items() if re.search(r'\b' + n + r'\b', s)), None)


def clean(s):
    return re.sub(r'\s+', ' ', re.sub(r'[®™©"«»“”]', ' ', s or '')).strip(' ,.')


def title(s):
    """ПАРАЦЕТАМОЛ -> Парацетамол, НУРОФЕН ДЛЯ ДЕТЕЙ -> Нурофен для детей. Смешанный регистр — как в реестре."""
    if not s.isupper():
        return s[0].upper() + s[1:]
    out = []
    words = s.split(' ')
    for i, w in enumerate(words):
        letters = re.sub(r'[\W\d_]', '', w)
        if w in SMALL and 0 < i < len(words) - 1:                     # последняя «С» — витамин, а не предлог
            w = w.lower()
        elif re.search(r'\d', w) or len(letters) <= 2 or (len(letters) <= 3 and not has_cyr(w)):
            pass
        else:
            w = re.sub(r'[^\W\d_]+', lambda m: m.group(0) if len(m.group(0)) <= 3 and not has_cyr(m.group(0))
                       else m.group(0).capitalize() if not i or not has_cyr(m.group(0)) else m.group(0).lower(), w)
        out.append(w)
    return ' '.join(out)


def latin(name):
    if not has_cyr(name):
        return None
    s = re.sub(r'\bдля детей\b|\bдетск\w+|\bдетям\b', 'bolalar uchun', name, flags=re.I)
    # Отдельная буква — это витамин или серия, а не звук: Витамин С — Vitamin C, В12 — B12
    s = re.sub(r'(?<!\w)[АВСЕКДНТМОХП](?=\d*(?!\w))', lambda m: 'ABCEKDHTMOXP'['АВСЕКДНТМОХП'.index(m.group(0))], s)
    return cyr2lat(s)


def short_pack(s):
    """«Таблетки 10 мг упаковки контурные ячейковые №10(1x10)» -> «Таблетки 10 мг №10(1x10)»."""
    s = re.sub(r'(контурн\w+ )?(безъ|без)?ячейков\w+( контурн\w+)?( упаковк\w+)?|упаковк\w+ контурн\w+( (безъ|без)?ячейков\w+)?', ' ', s, flags=re.I)
    s = re.sub(r'(?<=\d)\s*(миллилитров|миллилитра|миллилитр)\b', ' мл', re.sub(r'(?<=\d)\s*(миллиграммов|миллиграмма|миллиграмм)\b', ' мг', s))
    return re.sub(r'\s+', ' ', re.sub(r'\s+(?=[,;)])', '', s)).strip(' ,;')


def money(s):
    s = re.sub(r'[\s\xa0]', '', str(s or '')).replace(',', '.')
    return round(float(s), 2) if re.fullmatch(r'\d+(\.\d+)?', s) and float(s) > 0 else None


def build(src, report):
    # --- вещества: код АТХ -> английское название, русское -> английское, синонимы
    sub = read_json(src['substances'][0])
    en, ru2en, alt = {}, {}, collections.defaultdict(list)
    for atc, l in sorted(sub['en'], key=lambda x: len(x[1])):
        if len(atc) == 7 and re.fullmatch(r"[A-Za-z][A-Za-z0-9 ,\-/()']{2,60}", l):
            en.setdefault(atc, l[0].lower() + l[1:] if not l.isupper() else l)
    for atc, l in sub['ru']:
        if atc in en:
            ru2en.setdefault(l.lower(), en[atc])
    ru2en.update({k: v for k, v in INN_EN.items() if k not in ru2en})
    for atc, l in sub['alt']:
        if re.fullmatch(r'[A-Za-z]{4,}( [A-Za-z]{3,})?', l) and len(alt[atc]) < 8 and l.lower() not in map(str.lower, alt[atc]):
            alt[atc].append(l)

    # --- каталог портала: где он строже реестра, верим ему
    strict = collections.defaultdict(set)
    for r in read_xlsx(src['catalog'][0]):
        if len(r) > 9:
            strict[re.sub(r'\s', '', r[8].upper())].add(r[9])

    cards, by_cert, stat = {}, {}, collections.Counter()
    for r in read_json(src['registry'][0]):
        name, disp = clean(r['savdonomi']), DISP.get(r['berilishsharti'])
        cert = re.sub(r'\s', '', r['guvohnomaraqami'].upper())
        if not name or not disp:
            stat['без условия отпуска'] += 1
            continue
        if disp == 'otc' and strict.get(cert) == {'Retsipli'}:
            disp = 'rx'
            stat['реестр «без рецепта», портал «по рецепту» — взято «по рецепту»'] += 1
        key = (norm(name), disp)
        if not key[0]:
            continue
        c = cards.setdefault(key, {'names': collections.Counter(), 'sub': collections.Counter(), 'atc': collections.Counter(),
                                   'forms': collections.Counter(), 'limit': [], 'shop': []})
        c['names'][title(name)] += 1
        inn = re.sub(r'\s+', ' ', r['xpn']).strip(' -')
        if inn:
            c['sub'][inn] += 1
        atc = r['atxasosiy'].strip().upper()
        if re.fullmatch(r'[A-Z]\d{2}[A-Z]{1,2}(\d{2})?', atc):
            c['atc'][atc] += 1
        c['forms'][FORMS.get(r['dorishakliguruhi'], 'other')] += 1
        by_cert[cert] = key

    # --- предельные цены: упаковка принадлежит удостоверению
    rows = iter(read_xlsx(src['limits'][0]))
    next(rows)
    for r in rows:
        r += [''] * (11 - len(r))
        key, price = by_cert.get(re.sub(r'\s', '', r[5].upper())), money(r[9])
        if not key or not price:
            stat['предельная цена без действующего удостоверения'] += 1
            continue
        cards[key]['limit'].append((short_pack(clean(r[4]))[:400], None, price))

    # --- цены «Дори-Дармон»: свободный текст, название стоит в начале
    keys = collections.defaultdict(list)
    for k, d in cards:
        keys[k].append(d)
    lost = []
    for r in read_json(src['dd_prices'][0]):
        text, price = clean(r['Nomi']), money(r['Chakananarxsom'])
        words = norm(re.sub(r'к-т[аы]\b', 'кислота', text)).split()
        key = next((k for k in (' '.join(words[:n]) for n in range(min(6, len(words)), 0, -1)) if k in keys), None)
        if not key and words and len(words[0]) > 7 and words[0].endswith('a') and words[0][:-1] in keys:
            key = words[0][:-1]                                       # «Амоксициллина таб» — «Амоксициллин»
        if not key or not price:
            lost.append(text)
            continue
        form = next((f for f, rx in SHOP_FORMS if re.search(rx, text, re.I)), None)
        options = keys[key]
        disp = next((d for d in ('otc', 'both', 'rx') if d in options and form in cards[(key, d)]['forms']), None)
        disp = disp or (options[0] if len(options) == 1 else 'rx' if 'rx' in options else options[0])
        cards[(key, disp)]['shop'].append((text[:400], country(r['Ishlabchiqaruvchidavlat']), price))

    # --- строки
    meds, prices = [], []
    rank = {'otc': 0, 'both': 1, 'rx': 2}
    for i, ((key, disp), c) in enumerate(sorted(cards.items(), key=lambda x: (x[0][0], rank[x[0][1]])), 1):
        name = max(sorted(c['names']), key=lambda n: (c['names'][n], not n.isupper()))
        inn = c['sub'].most_common(1)[0][0] if c['sub'] else None
        atc = c['atc'].most_common(1)[0][0] if c['atc'] else None
        parts = [ru2en.get(p.strip().lower()) for p in inn.split('+')] if inn else []
        # Название вещества надёжнее брать по-русски; код АТХ — запасной путь, и только для одного вещества
        inn_en = ' + '.join(parts) if parts and all(parts) else en.get(atc) if atc and (not inn or '+' not in inn) else None
        inn_en = inn_en or (cyr2lat(inn) if inn else None)
        extra = alt.get(atc, []) + [BRANDS[k] for k in BRANDS if atc and atc.startswith(k)]
        if inn and '+' in inn:
            extra = []                                                # «Tylenol» — это парацетамол, а не смесь с ним
        meds.append((i, name[:300], latin(name[:300]), disp, inn[:500] if inn else None, inn_en,
                     ', '.join(extra) or None, [f for f in ORDER if f in c['forms']]))
        for kind, items in (('limit', c['limit']), ('shop', c['shop'])):
            for pack, cc, price in sorted(set(items), key=lambda x: (x[2], x[0])):
                prices.append((i, kind, 'dori-darmon' if kind == 'shop' else None, pack, cc, price))
    report('лекарств (карточек) %d: %s' % (len(meds), dict(collections.Counter(m[3] for m in meds))))
    report('  с английским веществом: %d, с синонимами: %d' % (sum(bool(m[5]) for m in meds), sum(bool(m[6]) for m in meds)))
    report('  цены: предельные %d, «Дори-Дармон» %d (не лекарства или нет в реестре: %d)' % (
        sum(p[1] == 'limit' for p in prices), sum(p[1] == 'shop' for p in prices), len(lost)))
    for k, v in stat.most_common():
        report('  %s: %d' % (k, v))
    return meds, prices, lost
