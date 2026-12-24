# -*- coding: utf-8 -*-
r"""Сценарии гида из PDF -> абзацы.

PDF делают в двух местах, и текст из них достаётся по-разному:
  * Canva (Арк, Ляби-Хауз, Саманиды, минарет): у арабского каждое слово —
    отдельный кусок текста, куски идут в визуальном порядке (слева направо),
    кавычки отрисованы зеркально, огласовки иногда отдельным куском.
    Буквы правильные у pypdf (формы представления + NFKC), у PyMuPDF
    лигатура «лям-алиф» переставлена;
  * Chrome/Skia (Чор-Минор, Улугбек): у арабского куски строки (прогоны)
    лежат вразнобой, внутри прогона порядок логический. Позиции знаков
    точные у PyMuPDF, но лигатуру «лям-алиф» он отдаёт задом наперёд
    («ال» вместо «لا») — чиним по словарю слов, извлечённых pypdf.
  * Остальные языки достаются PyMuPDF без особенностей (японский Арк
    содержит разметку markdown «**» — убираем).

Абзац — строки, идущие с обычным шагом; увеличенный шаг начинает новый абзац.

Запуск для проверки:  python scripts.py <PDF> [<out.json>]
"""
import itertools
import json
import re
import sys
import unicodedata

import pymupdf

CJK = re.compile(r'[぀-ヿ㐀-鿿豈-﫿＀-￯]')
ARABIC = re.compile(r'[؀-ۿﭐ-﷿ﹰ-﻿]')
HEADER = re.compile(r'(TOUR GUIDE SCRIPT|Last updated|Estimated listening|^minutes$|Sequence:|'
                    r'نص الدليل|آخر تحديث|مدة الاستماع|مدة الستماع|دقائق)', re.I)
# «Bukhara, Uzbekistan -- English Audio Guide» и то же на других языках
GUIDE_LINE = re.compile(r'(audio ?guide|audiogid|аудиогид|audioguía|audioguida|audioführer|'
                        r'audioguide|guide audio|语音导览|語音導覽|音声ガイド|オーディオガイド|'
                        r'الدليل الصوتي|دليل صوتي|الجولة الصوتية)', re.I)
SECTION = re.compile(r'^\s*\d{1,2}(\s+\d{1,2})?\s*$')
MOVABLE = '.!?:'
OPENERS = '«(“'                      # открывающие (в логическом виде)
MIRROR = {0xAB: 0xBB, 0xBB: 0xAB, ord('('): ord(')'), ord(')'): ord('(')}
LAMALEF_REV = re.compile('([اأإآ])ل')   # «ال» на месте «لا»


def _is_punct(t):
    return bool(t) and all(unicodedata.category(ch)[0] in 'PS' for ch in t)


def _space_punct(s):
    """Пробелы вокруг знаков препинания после склейки кусков через пробел."""
    s = re.sub(r'\s+([.,!?:;،؛؟…»)”])', r'\1', s)
    s = re.sub(r'([«(“])\s+', r'\1', s)
    return s


# ---------------------------------------------------------------- Canva, ar --

def _fix_rtl_line(text):
    """Строка арабского из Canva (визуальный порядок) -> логический порядок.

    * знаки у правого края строки — нейтральные символы, выведенные по
      направлению абзаца (слева направо): логически они в конце строки,
      в том же порядке и без зеркалирования;
    * остальное — справа налево: разворачиваем порядок кусков, кавычки и
      скобки зеркалим;
    * кусок, начинающийся с огласовки, — хвост логически следующего слова;
    * отдельный знак: открывающая кавычка — к следующему слову, остальное —
      к предыдущему.
    """
    toks = text.split()
    tail = []
    while toks and _is_punct(toks[-1]):
        tail.insert(0, toks.pop())
    toks = [t.translate(MIRROR) for t in reversed(toks)]
    for i in range(len(toks) - 1):
        if toks[i] and unicodedata.category(toks[i][0]) == 'Mn':
            toks[i + 1] = toks[i + 1] + toks[i]
            toks[i] = ''
    out = []
    pre = ''
    for t in toks:
        if not t:
            continue
        if _is_punct(t):
            if all(ch in OPENERS for ch in t):
                pre += t
            elif out:
                out[-1] += t
            else:
                tail.insert(0, t)
            continue
        lead = ''
        while t and t[0] in MOVABLE:
            lead += t[0]
            t = t[1:]
        out.append(pre + t + lead)
        pre = ''
    if pre:
        out.append(pre)
    return _space_punct(' '.join(out) + ''.join(tail))


def _rtl_junk(t):
    """Обрывки, которые Canva кладёт поверх текста: одинокие огласовки,
    строка из одно-двухбуквенных кусков («ف أ ااا كا آك أ ة لة»)."""
    toks = t.split()
    # цифры считаем за буквы: «ثم جاء عام 1920.» — настоящая строка
    letters = [len(re.findall('[ء-ي0-9٠-٩]', x)) for x in toks]
    if not toks or max(letters) <= 1:
        return True
    return len(toks) >= 3 and sum(letters) / float(len(toks)) < 2.2


def _canva_rtl_lines(reader, page_no):
    """Строки страницы по pypdf: куски в порядке потока, склеенные по x."""
    page = reader.pages[page_no]
    height = float(page.mediabox.height)
    lines = [dict(parts=[], ys=[], size=0.0)]

    # Порядок вызовов = порядок в потоке содержимого. Внутри строки куски
    # раскладываем по x (не по y: слово с танвином сидит выше строки).
    def visit(text, cm, tm, font, size):
        if text is None:
            return
        if '\n' in text:
            if lines[-1]['parts']:
                lines.append(dict(parts=[], ys=[], size=0.0))
            text = text.replace('\n', '')
            if not text:
                return
        y = height - (tm[5] * cm[3] + cm[5])
        x = tm[4] * cm[0] + cm[4]
        sz = abs(size * cm[3]) or size
        cur = lines[-1]
        cur['parts'].append((x, text))
        if text.strip():
            cur['ys'].append(y)
            cur['size'] = max(cur['size'], sz)

    page.extract_text(visitor_text=visit)
    out = []
    for ln in lines:
        if not ln['ys']:
            continue
        parts = sorted(((x, t.strip()) for x, t in ln['parts'] if t.strip()), key=lambda p: p[0])
        t = re.sub(r'\s+', ' ', ' '.join(p for _, p in parts)).strip()
        ys = sorted(ln['ys'])
        t = unicodedata.normalize('NFKC', t)
        if ARABIC.search(t):
            t = _fix_rtl_line(t)
        out.append(dict(t=t, y0=ys[len(ys) // 2], size=ln['size'] if ln['size'] > 4 else 12.0,
                        junk=bool(ARABIC.search(t)) and _rtl_junk(t)))
    return out


# ----------------------------------------------------------------- Skia, ar --

def _pypdf_lines(path):
    """Строки страниц по pypdf (буквы верные, порядок прогонов — нет)."""
    from pypdf import PdfReader
    return [unicodedata.normalize('NFKC', p.extract_text() or '').split('\n') for p in PdfReader(path).pages]


def _heal(t, vocab, twins):
    """PyMuPDF теряет букву под огласовкой и алиф в «لا» («سقالات» -> «سقالت»).
    Слово, которого pypdf не видел, берём из той же строки pypdf — если остальные слова в ней совпали."""
    a = t.split()
    bad = {i for i, w in enumerate(a) if set(re.findall(r'[؀-ۿ]+', w)) - vocab}
    for b in (x.split() for x in twins) if bad and len(bad) < len(a) else ():
        if len(b) == len(a) and all(i in bad or a[i] == b[i] for i in range(len(a))):
            # непечатный знак — огласовка, которую не разобрал уже pypdf: там верно наше слово
            return ' '.join(w if i in bad and w.isprintable() else a[i] for i, w in enumerate(b))
    return t


def _fix_lamalef(word, vocab):
    word = unicodedata.normalize('NFKC', word)
    core = re.sub(r'[^؀-ۿ]', '', word)
    if not core or core in vocab:
        return word
    spots = [m.start() for m in LAMALEF_REV.finditer(word)]
    for n in range(1, len(spots) + 1):
        for combo in itertools.combinations(spots, n):
            w = list(word)
            for k in combo:
                w[k], w[k + 1] = w[k + 1], w[k]
            w = ''.join(w)
            if re.sub(r'[^؀-ۿ]', '', w) in vocab:
                return w
    return word


def _skia_rtl_lines(page, vocab, twins):
    """Строки по знакам PyMuPDF: режем на куски по пробелам и разрывам в
    позициях, куски раскладываем справа налево (цифры внутри куска — как есть)."""
    # без синтетических пробелов: у букв с огласовкой PyMuPDF видит «разрыв»
    # и вставляет пробел внутрь слова; настоящие пробелы Skia выводит глифами
    d = page.get_text('rawdict', flags=pymupdf.TEXTFLAGS_RAWDICT | pymupdf.TEXT_INHIBIT_SPACES)
    rows = []      # [базовая линия, знаки]; буква с огласовкой сидит на 3-4 pt ниже строки
    for b in d['blocks']:
        if b.get('type') != 0:
            continue
        for l in b['lines']:
            for s in l['spans']:
                for c in s['chars']:
                    y = c['origin'][1]
                    row = next((r for r in rows if abs(r[0] - y) <= 0.45 * s['size']), None)
                    if row is None:
                        row = [y, []]
                        rows.append(row)
                    row[1].append(dict(c=c['c'], x0=c['bbox'][0], x1=c['bbox'][2], size=s['size']))
    rows.sort(key=lambda r: r[0])
    rows = {round(y, 1): chars for y, chars in rows}
    def is_mark(c):
        return unicodedata.category(c['c'][0]) == 'Mn'

    def is_punct(c):
        return unicodedata.category(c['c'][0])[0] in 'PS'

    out = []
    for key in sorted(rows):
        chars = rows[key]
        # Огласовки PyMuPDF ставит перед буквой, а то и отдельным куском:
        # приклеиваем каждую к букве, над/под которой она нарисована.
        for i, ch in enumerate(chars):
            if not is_mark(ch):
                continue
            cx = (ch['x0'] + ch['x1']) / 2
            near = [c for c in chars[max(0, i - 2):i + 3]
                    if not is_mark(c) and not c['c'].isspace()]
            if near:
                best = min(near, key=lambda c: 0 if c['x0'] - 0.5 <= cx <= c['x1'] + 0.5
                           else min(abs(cx - c['x0']), abs(cx - c['x1'])))
                best['c'] += ch['c']
        chars = [c for c in chars if not is_mark(c)]
        # Куски: однонаправленные прогоны. Пробел и знак препинания — каждый
        # сам по себе (знак между цифрами остаётся в числе), разрыв в позиции
        # тоже начинает новый кусок.
        toks = []
        cur = []
        for i, ch in enumerate(chars):
            solo = ch['c'].isspace() or (
                is_punct(ch) and not (0 < i < len(chars) - 1 and chars[i - 1]['c'][-1].isdigit()
                                      and chars[i + 1]['c'][0].isdigit()))
            if cur and not solo:
                p = cur[-1]
                gap = min(abs(ch['x1'] - p['x0']), abs(ch['x0'] - p['x1']), abs(ch['x0'] - p['x0']))
                # буква рядом с цифрой — смена направления: «1566 و1567», а не «و1566 1567»
                turn = bool(ARABIC.match(ch['c'])) != bool(ARABIC.match(p['c']))
                if turn or gap > 0.6 * ch['size']:
                    toks.append(cur)
                    cur = []
            if solo:
                if cur:
                    toks.append(cur)
                toks.append([ch])
                cur = []
            else:
                cur.append(ch)
        if cur:
            toks.append(cur)
        # справа налево; внутри куска — как лежит (буквы — логически, цифры — слева направо)
        toks.sort(key=lambda tk: -(min(c['x0'] for c in tk) + max(c['x1'] for c in tk)) / 2)
        t = ''.join(''.join(c['c'] for c in tk) for tk in toks)
        t = re.sub(r'[؀-ۿ]+', lambda m: _fix_lamalef(m.group(0), vocab), t)
        t = unicodedata.normalize('NFKC', _space_punct(re.sub(r'\s+', ' ', t).strip()))
        size = max(c['size'] for c in chars) if chars else 12.0
        t = _heal(t, vocab, twins)
        out.append(dict(t=t, y0=key, size=size, junk=_rtl_junk(t)))
    return out


# --------------------------------------------------------------- остальные --

def _lines(page):
    d = page.get_text('dict', sort=True)
    out = []
    for b in d['blocks']:
        if b.get('type') != 0:
            continue
        for l in b['lines']:
            spans = [s for s in l['spans'] if s['text'].strip()]
            if not spans:
                continue
            t = ''.join(s['text'] for s in l['spans'])
            out.append(dict(t=t, y0=l['bbox'][1], x0=l['bbox'][0],
                            size=max(s['size'] for s in spans)))
    # строки одной высоты (разорванные на куски) склеиваем
    out.sort(key=lambda r: (round(r['y0'], 0), r['x0']))
    merged = []
    for r in out:
        if merged and abs(merged[-1]['y0'] - r['y0']) < 2.5:
            merged[-1]['t'] += ' ' + r['t']
        else:
            merged.append(dict(r))
    return merged


TERMINAL = re.compile(r'[.!?…:;»"”“’)。！？」』）：؟]\s*$')


def _continues(prev, nxt):
    """Абзац, оборванный переносом страницы, продолжается на следующей?"""
    if TERMINAL.search(prev):
        return False
    # в арабском, как в китайском и японском, нет строчных букв — смотрим только на точку
    if re.search(r'[,、，،;—–-]\s*$', prev) or CJK.search(prev[-1:]) or ARABIC.search(prev[-1:]):
        return True
    c = nxt[:1]
    return c.isalpha() and c.islower()


def _join(a, b):
    if not a:
        return b
    if CJK.search(a[-1:]) or CJK.search(b[:1]):
        return a + b
    # строка кончилась на дефисе внутри слова: «asta-» + «sekin»; у «Trink- und …» пробел свой
    if re.search(r'\w[-–]$', a) and re.match(r'(?!(und|oder|and|or|и|или)\b)\w', b):
        return a + b
    return a + ' ' + b


def _clean(p):
    p = p.replace('**', '').replace('­', '')
    p = re.sub(r'\s+', ' ', p).strip()
    return p


def parse(path, lang):
    doc = pymupdf.open(path)
    producer = (doc.metadata or {}).get('producer', '') or ''
    mode = 'plain'
    if lang == 'ar':
        mode = 'canva' if 'canva' in producer.lower() else 'skia'
    title = updated = local_title = ''
    paras = []          # (номер раздела, текст)
    sec = 0
    damaged = []
    carry = None        # абзац с конца предыдущей страницы
    reader = vocab = None
    if mode == 'canva':
        from pypdf import PdfReader
        reader = PdfReader(path)
    elif mode == 'skia':
        twins = _pypdf_lines(path)
        vocab = {w for ls in twins for l in ls for w in re.findall(r'[؀-ۿ]+', l)}

    for pno, page in enumerate(doc):
        if mode == 'canva':
            lines = _canva_rtl_lines(reader, pno)
        elif mode == 'skia':
            lines = _skia_rtl_lines(page, vocab, twins[pno])
        else:
            lines = _lines(page)

        sizes = sorted(ln['size'] for ln in lines) or [12.0]
        body_size = sizes[len(sizes) // 2]
        para = ''
        prev = None
        for ln in lines:
            t = ln['t'].strip()
            if not t:
                continue
            m = re.search(r'Sequence:\s*(.+)$', t)
            if m and not title:
                title = m.group(1).strip(' "“”«»')
            m = re.search(r'Last updated\s+([A-Z][a-z]{2} \d{1,2}, \d{4})', t)
            if m:
                updated = m.group(1)
            if pno == 0 or HEADER.search(t):
                continue
            if ln.get('junk'):
                # обрывок: одинокая огласовка или строка, нарисованная почти
                # без текстового слоя — в отчёт, текст берём из записи
                if len(t) > 3:
                    damaged.append(t)
                continue
            if carry is not None and (SECTION.match(t) or ln['size'] > 1.25 * body_size):
                paras.append(carry)
                carry = None
            if SECTION.match(t):
                if para:
                    paras.append((sec, para))
                    para = ''
                sec += 1
                prev = None
                continue
            if ln['size'] > 1.25 * body_size and re.search(r'\w', t):
                # заголовок точки на языке сценария (крупный кегль) — не абзац
                if not local_title:
                    local_title = t
                if para:
                    paras.append((sec, para))
                    para = ''
                prev = None
                continue
            if GUIDE_LINE.search(t) and len(t) < 90:
                prev = None
                continue
            if carry is not None:
                if _continues(carry[1], t):
                    para = carry[1]
                else:
                    paras.append(carry)
                carry = None
            # шаг строки внутри абзаца ~1.3-1.4 кегля, между абзацами ~2.3; арабская строка с танвином
            # сидит выше, и возле неё оба шага ~1.9 — тогда решает конец предыдущей строки
            gap = (ln['y0'] - prev['y0']) / max(ln['size'], prev['size']) if prev is not None else 0
            if gap > 2.0 or (gap > 1.7 and not _continues(para, t)):
                if para:
                    paras.append((sec, para))
                para = ''
            para = _join(para, t)
            prev = ln
        if para:
            carry = (sec, para)
            para = ''
    if carry is not None:
        paras.append(carry)

    paras = [(k, _clean(p)) for k, p in paras]
    paras = [(k, p) for k, p in paras if p and not SECTION.match(p)]
    return dict(title=title, local_title=local_title, updated=updated, producer=producer,
                mode=mode, damaged=damaged, paragraphs=[p for _, p in paras],
                sections=[k for k, _ in paras])


if __name__ == '__main__':
    import os
    sys.stdout.reconfigure(encoding='utf-8')
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from guide_sources import classify
    p = sys.argv[1]
    place, lang = classify(os.path.basename(p))
    r = parse(p, lang)
    if len(sys.argv) > 2:
        with open(sys.argv[2], 'w', encoding='utf-8') as fh:
            json.dump(r, fh, ensure_ascii=False, indent=1)
    print(place, lang, r['mode'], len(r['paragraphs']), 'абзацев,',
          sum(len(x) for x in r['paragraphs']), 'знаков')
