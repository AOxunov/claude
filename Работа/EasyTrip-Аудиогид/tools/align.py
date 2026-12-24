# -*- coding: utf-8 -*-
r"""Выравнивание текста сценария по словам распознавания (faster-whisper).

Текст на экране — из сценария (он правильнее распознанного), время каждого
слова — из распознавания. Сопоставляем нормализованные слова (для китайского
и японского — иероглифы/знаки) через difflib; несовпавшие куски получают время
пропорционально длине, а куски, которых нет в аудио или в тексте, попадают
в отчёт.

    align(paragraphs, transcript, lang) -> dict(paragraphs=[...], stats={...})

Каждое слово — [текст с хвостовым пробелом, начало, конец].
"""
import difflib
import re
import unicodedata

CJK_LANGS = ('zh', 'ja')
CJK_CHAR = re.compile(r'[぀-ヿ㐀-鿿豈-﫿々ー]')
ATTACH_NEXT = set('「『（(“‘《〈【«')
AR_MARKS = re.compile('[ؐ-ًؚ-ٰٟۖ-ۭـ]')
AR_MAP = str.maketrans({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ٱ': 'ا', 'ى': 'ي', 'ة': 'ه',
                        'ؤ': 'و', 'ئ': 'ي'})
APOS = re.compile("[‘’ʻʼ'`´]")
# Узбекское распознавание иногда пишет кусок записи кириллицей (обычно начало:
# «Бухоро, Ўзбекистон…»), а сценарий — латиницей: такие слова переводим в
# латиницу, иначе им не с чем совпасть. Буквы соседних языков, которые
# распознавание тоже пишет (ы, і, ұ, ң), — туда же.
UZ_CYR = str.maketrans({
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'ғ': 'g', 'д': 'd', 'е': 'e', 'ё': 'yo', 'ж': 'j',
    'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'қ': 'q', 'л': 'l', 'м': 'm', 'н': 'n', 'ң': 'ng',
    'о': 'o', 'ў': 'o', 'ө': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ү': 'u',
    'ұ': 'u', 'ф': 'f', 'х': 'x', 'ҳ': 'h', 'һ': 'h', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'sh',
    'ъ': '', 'ь': '', 'ы': 'i', 'і': 'i', 'э': 'e', 'ә': 'a', 'ю': 'yu', 'я': 'ya'})


def norm(tok, lang):
    t = unicodedata.normalize('NFKC', tok).casefold()
    if lang == 'ar':
        t = AR_MARKS.sub('', t).translate(AR_MAP)
    elif lang not in CJK_LANGS:
        if lang == 'uz':
            t = t.translate(UZ_CYR)
        t = APOS.sub('', t).replace('ё', 'е')
        t = ''.join(ch for ch in unicodedata.normalize('NFD', t) if unicodedata.category(ch) != 'Mn')
    return ''.join(ch for ch in t if unicodedata.category(ch)[0] in 'LN')


# ------------------------------------------------------------- токенизация --

def script_tokens(paragraphs, lang):
    """-> [(номер абзаца, текст для показа)]; текст несёт свой хвостовой пробел."""
    out = []
    for k, p in enumerate(paragraphs):
        if lang in CJK_LANGS:
            toks = []
            pend = ''
            for m in re.finditer(r'[A-Za-z0-9]+(?:[.,:][0-9]+)*|\s+|.', p):
                s = m.group(0)
                if s.isspace():
                    if toks:
                        toks[-1] += ' '
                    continue
                if s in ATTACH_NEXT:
                    pend += s
                    continue
                if (CJK_CHAR.search(s) or re.match(r'[A-Za-z0-9]', s)) or not toks:
                    toks.append(pend + s)
                    pend = ''
                else:
                    toks[-1] += s          # знак препинания — к предыдущему
            if pend:
                if toks:
                    toks[-1] += pend
                else:
                    toks.append(pend)
        else:
            toks = re.findall(r'\S+\s*', p)
            if toks:
                toks[-1] = toks[-1].rstrip()
                toks = [t if i == len(toks) - 1 else t.rstrip() + ' ' for i, t in enumerate(toks)]
        out.extend((k, t) for t in toks)
    return out


def audio_tokens(transcript, lang):
    """-> [(норма, начало, конец, вероятность, исходное слово)]"""
    out = []
    for seg in transcript['segments']:
        for w in seg['words']:
            text = w['w'].strip()
            if not text:
                continue
            if lang in CJK_LANGS:
                parts = [m.group(0) for m in re.finditer(r'[A-Za-z0-9]+|.', text)]
                parts = [x for x in parts if norm(x, lang)]
                if not parts:
                    continue
                dur = (w['e'] - w['s']) / len(parts)
                for i, x in enumerate(parts):
                    out.append((norm(x, lang), w['s'] + i * dur, w['s'] + (i + 1) * dur, w['p'], x))
            else:
                n = norm(text, lang)
                if n:
                    out.append((n, w['s'], w['e'], w['p'], text))
    return out


# ---------------------------------------------------------------- выравнивание --

def _refine(A, at, idx, times, i1, i2, j1, j2, lang):
    """Побуквенное сопоставление внутри несовпавшего куска. -> число совпавших букв."""
    words = A[i1:i2]
    SA = ''.join(words)
    owner = [k for k, w in enumerate(words) for _ in w]
    SB = ''
    tb = []
    for b in range(j1, j2):
        n, s, e = at[b][0], at[b][1], at[b][2]
        SB += n
        tb.extend(s + (e - s) * (q + 0.5) / len(n) for q in range(len(n)))
    if not SA or not SB:
        return 0
    hits = [[] for _ in words]
    min_block = 1 if lang in CJK_LANGS else 2
    sm = difflib.SequenceMatcher(None, SA, SB, autojunk=False)
    for blk in sm.get_matching_blocks():
        if blk.size < min_block:
            continue
        for q in range(blk.size):
            hits[owner[blk.a + q]].append(tb[blk.b + q])
    got = 0
    for k, (w, h) in enumerate(zip(words, hits)):
        if len(h) >= max(1, 0.5 * len(w)):
            pad = 0.02
            times[idx[i1 + k]] = (min(h) - pad, max(h) + pad, 0.5)
            got += len(h)
    return got


def align(paragraphs, transcript, lang):
    st = script_tokens(paragraphs, lang)
    at = audio_tokens(transcript, lang)
    total = transcript.get('seconds') or (at[-1][2] if at else 0.0)

    idx = [i for i, (_, t) in enumerate(st) if norm(t, lang)]   # слова, которые сравниваем
    A = [norm(st[i][1], lang) for i in idx]
    B = [a[0] for a in at]
    sm = difflib.SequenceMatcher(None, A, B, autojunk=False)

    times = [None] * len(st)           # (s, e, p): p>=0.5 — слово найдено в аудио
    inserts, deletes = [], []
    matched_chars = 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == 'equal':
            for a, b in zip(range(i1, i2), range(j1, j2)):
                times[idx[a]] = (at[b][1], at[b][2], max(0.6, at[b][3]))
                matched_chars += len(A[a])
        elif op == 'replace':
            # Внутри куска сравниваем по буквам: распознавание часто пишет
            # слово чуть иначе (узбекский, французские апострофы), но большая
            # часть букв совпадает. Слово получает время совпавших букв;
            # слова без совпадений потом встанут между соседями.
            matched_chars += _refine(A, at, idx, times, i1, i2, j1, j2, lang)
            if (i2 - i1) >= 6 or (j2 - j1) >= 6:
                deletes.append((idx[i1], idx[i2 - 1], 'replace', at[j1][1], at[j2 - 1][2],
                                ' '.join(at[b][4] for b in range(j1, j2))))
        elif op == 'delete':
            if i2 - i1 >= 3:
                deletes.append((idx[i1], idx[i2 - 1], 'delete', None, None, ''))
        elif op == 'insert':
            if j2 - j1 >= 3 or at[j2 - 1][2] - at[j1][1] >= 1.5:
                inserts.append((st[idx[i1 - 1]][0] if i1 > 0 else -1, at[j1][1], at[j2 - 1][2],
                                ' '.join(at[b][4] for b in range(j1, j2))))

    # дыры (не найденные в аудио слова и знаки) — между соседями
    n = len(st)
    k = 0
    while k < n:
        if times[k] is not None:
            k += 1
            continue
        j = k
        while j < n and times[j] is None:
            j += 1
        left = times[k - 1][1] if k > 0 else 0.0
        right = times[j][0] if j < n else (left if k > 0 else 0.0)
        if j == n and k > 0:
            right = left
        span = max(0.0, right - left)
        cnt = j - k
        for q in range(cnt):
            s = left + span * q / cnt
            times[k + q] = (s, left + span * (q + 1) / cnt, 0.0)
        k = j

    # монотонность
    last = 0.0
    for i in range(n):
        s, e, p = times[i]
        s = max(s, last)
        e = max(e, s)
        times[i] = (s, e, p)
        last = s

    paras = []
    for k in range(len(paragraphs)):
        ws = [(t, times[i]) for i, (pk, t) in enumerate(st) if pk == k]
        if not ws:
            continue
        scored = [(t, p) for t, (s, e, p) in ws if norm(t, lang)]
        heard = sum(len(norm(t, lang)) for t, p in scored if p >= 0.5)
        total_c = sum(len(norm(t, lang)) for t, p in scored) or 1
        paras.append(dict(index=k, start=round(ws[0][1][0], 2), end=round(ws[-1][1][1], 2),
                          words=[[t, round(s, 2), round(e, 2)] for t, (s, e, p) in ws],
                          heard=round(heard / float(total_c), 3), chars=total_c))
    # Абзац, который распознавание не услышало: либо его пропустило
    # распознавание (тогда на его месте в записи пауза нужной длины), либо его
    # нет в записи (тогда места нет — такой абзац не показываем).
    span_t = (at[-1][2] - at[0][1]) if at else total
    rate = span_t / float(sum(len(x) for x in A) or 1)
    for q in paras:
        dur = q['end'] - q['start']
        if not any(w[1] < q['end'] - 0.05 and w[2] > q['start'] + 0.05 for w in at):
            dur -= 0.5      # здесь тишина: обычная пауза между фразами — ещё не место для короткой фразы
        q['spoken'] = q['heard'] >= 0.25 or dur >= 0.5 * q['chars'] * rate
    # конец абзаца = начало следующего, чтобы не было «пустых» пауз
    for a, b in zip(paras, paras[1:]):
        a['end'] = max(a['end'], min(b['start'], a['end'] + 3.0))
    if paras:
        paras[-1]['end'] = round(max(paras[-1]['end'], min(total, paras[-1]['end'] + 3.0)), 2)

    total_chars = float(sum(len(x) for x in A)) or 1.0
    stats = dict(match=round(matched_chars / total_chars, 3), script_words=len(A), audio_words=len(B),
                 inserts=[dict(after_para=p, s=round(s, 1), e=round(e, 1), text=t) for p, s, e, t in inserts],
                 problems=[dict(from_para=st[a][0], to_para=st[b][0], kind=kind,
                                s=None if s is None else round(s, 1), e=None if e is None else round(e, 1),
                                script=''.join(st[x][1] for x in range(a, b + 1))[:300], audio=t[:300])
                           for a, b, kind, s, e, t in deletes])
    return dict(paragraphs=paras, stats=stats)


if __name__ == '__main__':
    import json
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    script = json.load(open(sys.argv[1], encoding='utf-8'))
    tr = json.load(open(sys.argv[2], encoding='utf-8'))
    r = align(script['paragraphs'], tr, tr['lang'])
    print(json.dumps(r['stats'], ensure_ascii=False, indent=1))
