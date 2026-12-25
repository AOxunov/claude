"""Общее для сборки данных: узбекская кириллица и латиница, ключ для поиска, SQL-литералы."""
import re

CYR = {'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'ё': 'yo', 'ж': 'j', 'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k',
       'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ф': 'f', 'х': 'x',
       'ч': 'ch', 'ш': 'sh', 'щ': 'sh', 'ъ': '', 'ы': 'i', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya', 'ў': 'oʻ',
       'қ': 'q', 'ғ': 'gʻ', 'ҳ': 'h', 'і': 'i', 'ї': 'i', 'є': 'e'}
CONS = 'бвгджзйклмнпрстфхцчшщқғҳ'
VOWEL = 'аеёиоуўэюяыі'


def cyr2lat(s):
    """Кириллица -> узбекская латиница. Латинские буквы не трогает."""
    out = []
    for i, c in enumerate(s):
        low, prev = c.lower(), s[i - 1].lower() if i else ''
        if low == 'е':
            t = 'e' if prev in CONS and prev else 'ye'
        elif low == 'ц':
            t = 'ts' if prev in VOWEL and prev else 's'
        elif low in CYR:
            t = CYR[low]
        else:
            out.append(c)
            continue
        if c != low and t:
            nxt = s[i + 1] if i + 1 < len(s) else ''
            whole = (nxt.isalpha() and nxt.isupper()) or (not nxt.isalpha() and i and s[i - 1].isalpha() and s[i - 1].isupper())
            t = t.upper() if whole else t[0].upper() + t[1:]
        out.append(t)
    return ''.join(out)


PAIRS = (('sh', 'ш'), ('ch', 'ч'), ('oʻ', 'ў'), ('gʻ', 'ғ'), ('yo', 'ё'), ('yu', 'ю'), ('ya', 'я'), ('ye', 'е'))
LAT = {'a': 'а', 'b': 'б', 'd': 'д', 'f': 'ф', 'g': 'г', 'h': 'ҳ', 'i': 'и', 'j': 'ж', 'k': 'к', 'l': 'л', 'm': 'м',
       'n': 'н', 'o': 'о', 'p': 'п', 'q': 'қ', 'r': 'р', 's': 'с', 't': 'т', 'u': 'у', 'v': 'в', 'x': 'х', 'y': 'й',
       'z': 'з', 'ʼ': 'ъ', 'c': 'к', 'w': 'в',
       'á': 'ә', 'ı': 'ы', 'ń': 'ң', 'ǵ': 'ғ', 'ó': 'ө', 'ú': 'ү'}                 # каракалпакские


def lat2cyr(s):
    """Узбекская латиница -> кириллица (названия улиц и районов)."""
    out, i = [], 0
    while i < len(s):
        two = s[i:i + 2]
        if s[i:i + 3].lower() == 'yoʻ':                               # yoʻl — йўл, а не ёл
            out.append('Й' if s[i].isupper() else 'й')
            i += 1
            continue
        hit = next((c for l, c in PAIRS if l == two.lower()), None)
        if hit:
            out.append(hit.upper() if two[0].isupper() else hit)
            i += 2
            continue
        c, low = s[i], s[i].lower()
        t = 'э' if low == 'e' and not (i and s[i - 1].isalpha()) else 'е' if low == 'e' else LAT.get(low, c)
        out.append(t.upper() if c != low else t)
        i += 1
    return ''.join(out)


def apostrophes(s):
    """oʻ и gʻ — одним знаком (ʻ), остальные апострофы внутри слов — ʼ."""
    s = re.sub(r"(?<=[oOgG])[ʻʼ'’‘`´ʹ]", 'ʻ', s)
    return re.sub(r"(?<=\w)[ʻʼ'’‘`´ʹ](?=\w)", lambda m: 'ʻ' if m.group(0) == 'ʻ' else 'ʼ', s)


def has_cyr(s):
    return bool(re.search('[а-яёўқғҳ]', s, re.I))


def has_lat(s):
    return bool(re.search('[a-z]', s, re.I))


# Ключ, по которому сборка узнаёт одно название в разных записях. В базе для поиска — свой,
# project.ti_pharmacy_norm (01-DDL.sql): правила те же, но друг от друга они не зависят.
SKEL = {'щ': 'sh', 'ш': 'sh', 'ч': 'ch', 'ц': 'ts', 'ю': 'yu', 'я': 'ya', 'ё': 'yo', 'ş': 'sh', 'ç': 'ch',
        'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ж': 'j', 'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k',
        'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ф': 'f', 'х': 'h',
        'ы': 'i', 'э': 'e', 'ў': 'o', 'қ': 'k', 'ғ': 'g', 'ҳ': 'h', 'і': 'i', 'ъ': '', 'ь': '',
        'á': 'a', 'ı': 'i', 'ń': 'n', 'ó': 'o', 'ú': 'u', 'ǵ': 'g', 'é': 'e', 'ö': 'o', 'ü': 'u', 'ğ': 'g'}


def norm(s, x='ks'):
    s = ''.join(SKEL.get(c, c) for c in (s or '').lower())
    s = re.sub("[ʻʼ'’‘`´ʹ®™©]", '', s)
    for a, b in ((r'kh', 'h'), (r'zh', 'j'), (r'ph', 'f'), (r'th', 't'), (r'c(?=[eiy])', 'ts'), (r'c(?!h)', 'k'),
                 (r'q', 'k'), (r'w', 'v'), (r'x', x), (r'y', 'i')):
        s = re.sub(a, b, s)
    s = re.sub(r'([a-z])\1+', r'\1', s)
    return re.sub(r'[^a-z0-9]+', ' ', s).strip()


def q(v):
    """Значение -> SQL-литерал."""
    if v is None or v == '':
        return 'null'
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def values(rows, indent='       '):
    return (',\n' + indent).join('(' + ', '.join(q(v) for v in r) + ')' for r in rows)
