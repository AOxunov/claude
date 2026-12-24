# -*- coding: utf-8 -*-
r"""Сборка аудиогида v2 для загрузки на easy-trip.com.

Повторяемо: пришли новые материалы — положить их в папку исходников и
запустить ещё раз; готовое (распознавание, MP3, WebP) не пересчитывается.
В папке могут лежать только новые материалы: точки, чьих исходников там нет,
собираются из прошлой сборки (.build: разбор PDF, расшифровка, MP3, WebP) —
поэтому .build не удалять, пока нет второй копии исходников.

  1. находит WAV и PDF точек из manifest.json (guide_sources.classify);
  2. текст: texts/<точка>.<язык>.txt, иначе PDF (scripts.py); правки — patches.json;
  3. распознавание .build/transcripts/<точка>.<язык>.json — недостающее
     запускает transcribe.py (с видеокартой — около полуминуты на запись);
     куски, которые Whisper пропустил (manifest: retranscribe), распознаёт заново;
  4. выравнивает текст по распознаванию (align.py), абзацы, которых нет в записи,
     не показывает;
  5. фото: фраза английского сценария -> место в тексте -> то же место в языке
     (начало предложения);
  6. WAV -> MP3 моно 64 кбит/с, фото -> WebP 900 px, обложки -> WebP 480 px;
  7. data/places.json, data/<точка>-<язык>.json, отчёт Отчёт-сборки.md, zip.

Загрузка: содержимое .build/upload/audio-gid-v2/ — в файл-менеджере в папку
audio-gid-v2 в корне, рядом со старой audio-gid (подпапки data, audio, images, thumbs).

Запуск:  python build.py [--src <папка исходников>] [--device cuda|cpu] [--no-audio]
"""
import argparse
import datetime
import fractions
import hashlib
import json
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from align import CJK_LANGS, align, norm  # noqa: E402
from guide_sources import LANG_ORDER, classify  # noqa: E402

ROOT = os.path.dirname(HERE)
BUILD = os.path.join(ROOT, '.build')
DEFAULT_SRC = os.path.join(os.path.dirname(ROOT), 'audio-guide_new_data')
RTL = {'ar'}
VIEW, Q_VIEW = 900, 75
THUMB, Q_THUMB = 480, 75
BITRATE = 64000
SENT_BREAK = re.compile(r'[.!?…]["”»)\]]*\s+')
SENT_END = re.compile(r'[.!?…。！？؟]["”»」』)]*\s*$')


def log(*a):
    print(*a, flush=True)


def file_hash(path):
    return hashlib.md5(open(path, 'rb').read()).hexdigest()[:10]


def dump(obj, path, pretty=False):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        if pretty:
            json.dump(obj, fh, ensure_ascii=False, indent=1)
        else:
            json.dump(obj, fh, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, path)


# ------------------------------------------------------------------ исходники --

def find_sources(src):
    found, skipped, dups = {}, [], []
    names = sorted(os.listdir(src), key=lambda n: (bool(re.search(r'\(\d+\)', n)), n.lower()))
    for name in names:
        ext = os.path.splitext(name)[1].lower()
        if ext not in ('.wav', '.pdf'):
            continue
        place, lang = classify(name)
        if not place or not lang:
            skipped.append(name)
            continue
        d = found.setdefault((place, lang), {})
        if ext[1:] in d:
            dups.append(name)
            continue
        d[ext[1:]] = os.path.join(src, name)
    return found, skipped, dups


def load_script(place, lang, pdf, cache_dir):
    txt = os.path.join(HERE, 'texts', '%s.%s.txt' % (place, lang))
    if os.path.exists(txt):
        paras = [l.strip() for l in open(txt, encoding='utf-8') if l.strip() and not l.startswith('#')]
        return dict(paragraphs=paras, sections=[0] * len(paras), source='texts/' + os.path.basename(txt),
                    restored=True)
    os.makedirs(cache_dir, exist_ok=True)
    cache = os.path.join(cache_dir, '%s.%s.json' % (place, lang))
    if not pdf:
        # PDF в папке нет (её очистили после прошлой сборки) — берём прошлый разбор
        if os.path.exists(cache):
            return dict(json.load(open(cache, encoding='utf-8')), cached=True)
        return None
    stamp = [os.path.getsize(pdf), int(os.path.getmtime(pdf)), file_hash(os.path.join(HERE, 'scripts.py'))]
    if os.path.exists(cache):
        d = json.load(open(cache, encoding='utf-8'))
        if d.get('stamp') == stamp:
            return d
    import scripts
    d = scripts.parse(pdf, lang)
    d.update(stamp=stamp, source=os.path.basename(pdf), restored=False)
    dump(d, cache, pretty=True)
    return d


# Следы извлечения из PDF. Чиним после разбора, а не в scripts.py: так правка
# доходит и до разборов из кэша (у старых точек PDF уже нет).
_ALEF, _LAM = chr(0x627), chr(0x644)
PDF_TRACES = [
    # Skia отдаёт «لا» с танвином или шаддой на конце слова задом наперёд:
    # «قليلًا» -> «قلياًل», «ألّا» -> «أاّل»
    (re.compile(_ALEF + '([' + chr(0x64B) + chr(0x651) + ']+)' + _LAM + r'(?=[\s.,!?:;"\')\]' + chr(0x60C)
                + chr(0x61B) + chr(0x61F) + '»”]|$)'), _LAM + r'\1' + _ALEF,
     'исправлено арабских «لا» с огласовкой (ошибка извлечения из PDF)'),
    # строка кончилась на дефисе внутри слова: «Пои-» + «Калян»; у «Trink- und …» пробел свой
    (re.compile(r'(\w[-–]) (?!(?:und|oder|and|or|и|или)\b)(?=\w)'), r'\1',
     'склеено дефисов на переносе строки'),
]


def fix_pdf_traces(paras):
    """-> (абзацы, заметки для отчёта)."""
    notes = []
    for rx, repl, what in PDF_TRACES:
        n = sum(len(rx.findall(p)) for p in paras)
        if n:
            paras = [rx.sub(repl, p) for p in paras]
            notes.append('%s: %d' % (what, n))
    return paras, notes


def apply_patches(paras, sections, ops, lang):
    paras, sections = list(paras), list(sections)
    done, failed = [], []
    sep = '' if lang in CJK_LANGS else ' '
    have = lambda t: norm(t, lang) and norm(t, lang) in norm(''.join(paras), lang)  # noqa: E731

    def one(sub):
        hits = [i for i, p in enumerate(paras) if sub in p]
        return hits[0] if len(hits) == 1 else None

    for op in ops:
        why = op.get('reason', '')
        i = None
        if 'para' in op:
            hits = [k for k, p in enumerate(paras) if p.strip() == op['para'].strip()]
            if len(hits) == 1:
                paras[hits[0]] = op['text']
                i = hits[0]
        elif 'find' in op:
            i = one(op['find'])
            if i is not None:
                paras[i] = paras[i].replace(op['find'], op['replace'], 1)
        elif 'after' in op:
            i = one(op['after'])
            new = [t for t in op['insert'] if not have(t)]
            if i is not None and new:
                paras[i + 1:i + 1] = new
                sections[i + 1:i + 1] = [sections[i]] * len(new)
            elif i is not None:
                i = None
        elif 'join' in op:
            i = one(op['join'])
            if i is not None and i + 1 < len(paras):
                paras[i] = paras[i].rstrip() + sep + paras[i + 1].lstrip()
                del paras[i + 1]
                del sections[i + 1]
        elif 'drop' in op:
            i = one(op['drop'])
            if i is not None:
                del paras[i]
                del sections[i]
        elif 'drop_from' in op:
            i = one(op['drop_from'])
            if i is not None:
                del paras[i:]
                del sections[i:]
        elif 'append' in op:
            new = [t for t in op['append'] if not have(t)]
            if new:
                paras += new
                sections += [sections[-1] if sections else 0] * len(new)
                i = len(paras) - 1
        (done if i is not None else failed).append(why or json.dumps(op, ensure_ascii=False)[:80])
    return paras, sections, done, failed


def trim_transcript(tr, t0):
    if not t0:
        return tr
    segs = []
    for s in tr['segments']:
        words = [dict(w, s=w['s'] - t0, e=w['e'] - t0) for w in s['words'] if w['s'] >= t0 - 0.05]
        if words:
            segs.append(dict(s, start=max(0.0, s['start'] - t0), end=s['end'] - t0, words=words))
    return dict(tr, segments=segs, seconds=tr['seconds'] - t0)


# --------------------------------------------------------------------- слайды --

def _letters_before(text, idx, lang):
    return len(norm(text[:idx], lang))


def anchor_positions(en_paras, en_sections, images):
    """Доля текста (общая и внутри раздела) для каждой фразы-привязки."""
    def n(s):
        return s.replace('’', "'").replace('‘', "'").lower()
    joined = ' \n'.join(en_paras)
    starts, c = [], 0
    for p in en_paras:
        starts.append(c)
        c += len(p) + 2
    low = n(joined)
    total = len(norm(joined, 'en')) or 1
    sec_letters = {}
    for p, s in zip(en_paras, en_sections):
        sec_letters[s] = sec_letters.get(s, 0) + len(norm(p, 'en'))
    out, pos = [], 0
    for img in images:
        i = low.find(n(re.sub(r'\s+', ' ', img['at'])), pos)
        if i < 0:
            out.append(None)
            continue
        pos = i + 1
        k = max(j for j, st in enumerate(starts) if st <= i)
        sec = en_sections[k]
        before_sec = sum(len(norm(p, 'en')) for p, s in zip(en_paras[:k], en_sections[:k]) if s == sec)
        inside = _letters_before(en_paras[k], i - starts[k], 'en')
        # номер предложения внутри абзаца: где абзацы совпадают с английскими,
        # фото встанет точно на то же предложение
        j = len(SENT_BREAK.findall(en_paras[k][:i - starts[k]]))
        out.append(dict(f=_letters_before(joined, i, 'en') / float(total), sec=sec,
                        fs=(before_sec + inside) / float(sec_letters[sec] or 1), k=k, j=j))
    return out


def lang_anchors(images, en_ref, paras, sections, lang):
    """Привязки фото для языка: (позиции, разделов, абзацев). Обычно — английские; если перевод не один
    к одному, у фото могут быть свои фразы на этом языке (manifest: at_<язык>) — тогда по ним."""
    key = 'at_' + lang
    if not all(key in im for im in images):
        return en_ref
    return anchor_positions(paras, sections, [dict(at=im[key]) for im in images]), max(sections) + 1, len(paras)


def place_slides(images, anchors, aligned, sections, n_sec_en, n_en, lang, names):
    """aligned — все абзацы языка (с флагом spoken), sections — их разделы.

    Если абзацев столько же, сколько в английском сценарии, фото встаёт на то
    же предложение того же абзаца. Иначе — по доле текста (внутри раздела,
    если разделы совпадают) с привязкой к ближайшему началу предложения."""
    words = []          # (абзац, слово, буквы до слова, начало предложения?)
    cum = 0
    for k, p in enumerate(aligned):
        prev_end = True
        for j, (t, s, e) in enumerate(p['words']):
            words.append((k, j, cum, prev_end, s))
            cum += len(norm(t, lang))
            prev_end = bool(SENT_END.search(t))
    total = float(cum or 1)
    n_sec = (max(sections) + 1) if sections else 1
    sec_span = {}
    c = 0
    for k, p in enumerate(aligned):
        L = sum(len(norm(t, lang)) for t, s, e in p['words'])
        a, b = sec_span.get(sections[k], (c, c))
        sec_span[sections[k]] = (min(a, c), c + L)
        c += L

    slides = []
    for img, anc in zip(images, anchors):
        if anc is None:
            continue
        exact = None
        if len(aligned) == n_en and aligned[anc['k']]['spoken'] and aligned[anc['k']]['words']:
            pw = aligned[anc['k']]['words']
            st = [0] + [x + 1 for x in range(len(pw) - 1) if SENT_END.search(pw[x][0])]
            exact = pw[st[min(anc['j'], len(st) - 1)]][1]
        if n_sec > 1 and n_sec == n_sec_en and anc['sec'] in sec_span:
            a, b = sec_span[anc['sec']]
            target = a + anc['fs'] * (b - a)
        else:
            target = anc['f'] * total
        # ближайшее начало предложения
        best = None
        for (k, j, cpos, st, s) in words:
            if st and aligned[k]['spoken']:
                d = abs(cpos - target)
                if best is None or d < best[0]:
                    best = (d, s)
        t = exact if exact is not None else (best[1] if best else 0.0)
        name, w, h = names[img['file']]
        slides.append(dict(at=round(t, 2), img=name, w=w, h=h))
    if slides:
        slides[0]['at'] = 0.0
    for a, b in zip(slides, slides[1:]):
        if b['at'] < a['at'] + 1.0:
            b['at'] = round(a['at'] + 1.0, 2)
    return slides


# --------------------------------------------------------------- медиафайлы --

def save_webp(src, dst, box, q, fresh):
    """Исходника нет (папку очистили после прошлой сборки) — оставляем готовый WebP. Точки нет в этой
    партии (fresh=False) — тоже: фото с тем же именем в папке («Inner courtyard.jpeg») — чужое."""
    from PIL import Image, ImageOps
    have_src = os.path.exists(src)
    if os.path.exists(dst) and (not have_src or not fresh or os.path.getmtime(dst) >= os.path.getmtime(src)):
        with Image.open(dst) as im:
            return im.size
    if not have_src:
        sys.exit('нет фото %s и нет готового %s' % (src, os.path.basename(dst)))
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert('RGB')
        w, h = im.size
        k = min(1.0, box / float(max(w, h)))
        if k < 1.0:
            im = im.resize((round(w * k), round(h * k)), Image.LANCZOS)
        tmp = dst + '.tmp'
        im.save(tmp, 'WEBP', quality=q, method=6)
        os.replace(tmp, dst)
        return im.size


def encode_mp3(wav, dst, trim=0.0):
    """WAV -> MP3 моно 64 кбит/с без пересэмплирования. -> длительность, с.
    У этих WAV в заголовке размер данных 0xFFFFFFFF — ffmpeg читает до конца файла."""
    import av
    import numpy as np
    inp = av.open(wav)
    rate = inp.streams.audio[0].rate
    res = av.AudioResampler(format='s16p', layout='mono', rate=rate)
    pcm = []
    for frame in inp.decode(audio=0):
        frame.pts = None
        for rf in res.resample(frame):
            pcm.append(rf.to_ndarray())
    for rf in (res.resample(None) or []):
        pcm.append(rf.to_ndarray())
    inp.close()
    data = np.concatenate(pcm, axis=1)[:, int(round(trim * rate)):]
    tmp = dst + '.tmp'
    out = av.open(tmp, 'w', format='mp3')
    st = out.add_stream('libmp3lame', rate=rate)
    st.bit_rate = BITRATE
    try:
        st.layout = 'mono'
    except Exception:
        st.codec_context.layout = 'mono'
    tb = fractions.Fraction(1, rate)
    for i in range(0, data.shape[1], 1152):
        f = av.AudioFrame.from_ndarray(np.ascontiguousarray(data[:, i:i + 1152]), format='s16p', layout='mono')
        f.sample_rate = rate
        f.pts = i
        f.time_base = tb
        for pkt in st.encode(f):
            out.mux(pkt)
    for pkt in st.encode(None):
        out.mux(pkt)
    out.close()
    os.replace(tmp, dst)
    return data.shape[1] / float(rate)


# ----------------------------------------------------------------------- main --

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default=DEFAULT_SRC)
    ap.add_argument('--device', default='cuda')
    ap.add_argument('--no-audio', action='store_true', help='не кодировать MP3 (для быстрой проверки)')
    args = ap.parse_args()

    man = json.load(open(os.path.join(HERE, 'manifest.json'), encoding='utf-8'))
    patches = json.load(open(os.path.join(HERE, 'patches.json'), encoding='utf-8'))
    out_root = os.path.join(BUILD, 'upload', *man['folder'].split('/'))
    dirs = {k: os.path.join(out_root, k) for k in ('data', 'audio', 'images', 'thumbs')}
    for d in dirs.values():
        os.makedirs(d, exist_ok=True)
    tr_dir = os.path.join(BUILD, 'transcripts')
    cache_dir = os.path.join(BUILD, 'scripts')
    audio_cache_path = os.path.join(BUILD, 'audio-cache.json')
    audio_cache = json.load(open(audio_cache_path, encoding='utf-8')) if os.path.exists(audio_cache_path) else {}

    found, skipped, dups = find_sources(args.src)
    log('исходники: %d пар, не распознано имён: %d, дубликатов: %d' % (len(found), len(skipped), len(dups)))

    need = [(p, l) for (p, l), d in found.items() if p in man['places'] and 'wav' in d
            and not os.path.exists(os.path.join(tr_dir, '%s.%s.json' % (p, l)))]
    if need:
        log('распознаю записи без расшифровки: %d' % len(need))
        import transcribe
        transcribe.main(args.src, tr_dir, args.device)
    # куски записи, которые Whisper пропустил, — распознать заново (manifest: retranscribe)
    jobs = []
    for key, wins in man.get('retranscribe', {}).items():
        wav = found.get(tuple(key.split('.')), {}).get('wav')
        tr_path = os.path.join(tr_dir, key + '.json')
        if wav and os.path.exists(tr_path):
            jobs.append((wav, tr_path, wins))
    if jobs:
        import transcribe
        transcribe.repair(jobs, args.device)

    report = []
    places_out = []
    aliases = {}        # старые адреса (?place=the-ark-citadel) -> новая точка
    expected = set()
    for pid in man['route']:
        mp = man['places'][pid]
        # фото
        fresh = any(p == pid for p, _ in found)
        names = {}
        order = [mp['hero']] + [im['file'] for im in mp['images']]
        for f in order:
            if f in names:
                continue
            name = '%s-%02d.webp' % (pid, len(names) + 1)
            w, h = save_webp(os.path.join(args.src, f), os.path.join(dirs['images'], name), VIEW, Q_VIEW, fresh)
            names[f] = (name, w, h)
            expected.add('images/' + name)
        thumb = names[mp['hero']][0]
        save_webp(os.path.join(args.src, mp['hero']), os.path.join(dirs['thumbs'], thumb), THUMB, Q_THUMB, fresh)
        expected.add('thumbs/' + thumb)

        en_src = found.get((pid, 'en'), {})
        en = load_script(pid, 'en', en_src.get('pdf'), cache_dir)
        en_paras, en_secs, _, _ = apply_patches(en['paragraphs'], en['sections'], patches.get(pid + '.en', []), 'en')
        anchors = anchor_positions(en_paras, en_secs, mp['images'])
        n_sec_en = max(en_secs) + 1 if en_secs else 1

        langs_out = {}
        for lang in man['langs']:
            key = '%s.%s' % (pid, lang)
            src = found.get((pid, lang), {})
            row = dict(key=key, status='', notes=[])
            report.append(row)
            if lang in mp.get('hide_langs', []):
                row['status'] = 'скрыт'
                continue
            # имя через дефис, без второй точки: загрузчики иногда отвергают
            # «двойное расширение» вида ark.en.mp3
            name = '%s-%s' % (pid, lang)
            mp3 = name + '.mp3'
            dst = os.path.join(dirs['audio'], mp3)
            tr_path = os.path.join(tr_dir, key + '.json')
            trim = man.get('trim', {}).get(key, 0.0)
            # WAV в папке нет: запись собрана раньше — берём её расшифровку и MP3 оттуда
            cached = 'wav' not in src
            if cached:
                old = audio_cache.get(mp3)
                if not (old and os.path.exists(dst) and os.path.exists(tr_path)):
                    row['status'] = 'нет записи'
                    continue
                if old['stamp'][2] != trim:
                    row['status'] = 'нет записи'
                    row['notes'].append('trim изменён, а WAV в папке нет — MP3 не пересобрать')
                    continue
            sc = load_script(pid, lang, src.get('pdf'), cache_dir)
            if sc is None:
                row['status'] = 'нет текста'
                continue
            row['cached'] = cached or bool(sc.get('cached'))
            src_paras, fixed = fix_pdf_traces(sc['paragraphs'])
            row['notes'] += fixed
            paras, secs, done, failed = apply_patches(src_paras, sc['sections'], patches.get(key, []), lang)
            row['notes'] += ['правка: ' + d for d in done]
            row['notes'] += ['правка не применилась: ' + d for d in failed]
            for d in sc.get('damaged', []):
                row['notes'].append('в PDF строка без текстового слоя (выброшена): %s' % d[:60])
            if sc.get('restored'):
                row['notes'].append('текст восстановлен по записи (%s) — нужна вычитка' % sc['source'])
            tr = json.load(open(tr_path, encoding='utf-8'))
            for a, b in man.get('retranscribe', {}).get(key, []):
                if [float(a), float(b)] in tr.get('repairs', []):
                    row['notes'].append('распознано заново %.0f–%.0f с: Whisper пропустил этот кусок '
                                        '(manifest: retranscribe)' % (a, b))
                else:
                    row['notes'].append('НЕ распознано заново %.0f–%.0f с: нет WAV в папке исходников' % (a, b))
            tr = trim_transcript(tr, trim)
            if trim:
                row['notes'].append('срезано начало записи: %.1f с' % trim)
            r = align(paras, tr, lang)
            aligned = r['paragraphs']
            sec_of = [secs[q['index']] for q in aligned]
            anc, n_sec, n_par = lang_anchors(mp['images'], (anchors, n_sec_en, len(en_paras)), paras, secs, lang)
            slides = place_slides(mp['images'], anc, aligned, sec_of, n_sec, n_par, lang, names)
            if len(slides) < len(mp['images']):
                row['notes'].append('фото без места: фраза-привязка (at) не найдена у %d' % (
                    len(mp['images']) - len(slides)))
            kept = [q for q in aligned if q['spoken']]
            dropped = [q for q in aligned if not q['spoken']]
            if dropped:
                row['notes'].append('нет в записи, не показываем (%d абз.): %s' % (
                    len(dropped), ' | '.join(''.join(w[0] for w in q['words'])[:60] for q in dropped[:6])))
            for ins in r['stats']['inserts']:
                if ins['e'] - ins['s'] >= 3 and ins['after_para'] >= 0:
                    row['notes'].append('в записи есть, в тексте нет (%.0f–%.0f с): %s' % (
                        ins['s'], ins['e'], ins['text'][:100]))

            seconds = tr['seconds']
            if cached:
                seconds = audio_cache[mp3]['seconds']
            elif not args.no_audio:
                stamp = [os.path.getsize(src['wav']), int(os.path.getmtime(src['wav'])), trim, BITRATE]
                if audio_cache.get(mp3, {}).get('stamp') != stamp or not os.path.exists(dst):
                    log('  mp3', mp3)
                    seconds = encode_mp3(src['wav'], dst, trim)
                    audio_cache[mp3] = dict(stamp=stamp, seconds=seconds)
                    dump(audio_cache, audio_cache_path, pretty=True)
                seconds = audio_cache[mp3]['seconds']
            expected.add('audio/' + mp3)

            data = dict(format=2, id=pid, lang=lang, rtl=lang in RTL, title=mp['title'][lang],
                        audio=mp3, seconds=round(seconds, 2),
                        paragraphs=[dict(s=q['start'], e=q['end'], w=q['words']) for q in kept],
                        slides=slides,
                        source=dict(text=sc['source'], restored=bool(sc.get('restored')),
                                    updated=sc.get('updated', '')))
            dump(data, os.path.join(dirs['data'], name + '.json'))
            expected.add('data/%s.json' % name)
            langs_out[lang] = round(seconds, 1)
            row['status'] = 'ok'
            row['match'] = r['stats']['match']
            row['paras'] = '%d/%d' % (len(kept), len(aligned))
            row['slides'] = len(slides)
        old_ids = mp.get('replaces') or []
        for old in ([old_ids] if isinstance(old_ids, str) else old_ids):
            aliases[old] = pid
        places_out.append(dict(id=pid, title=mp['title'], thumb=thumb,
                               photos=len(set(im['file'] for im in mp['images'])), langs=langs_out))
        log('%-20s %s' % (pid, ' '.join(sorted(langs_out))))

    leg = man['legacy']
    ui = json.load(open(os.path.join(HERE, 'ui.json'), encoding='utf-8'))
    ui.pop('_about', None)
    places = dict(format=2, updated=datetime.date.today().isoformat(), langs=man['langs'],
                  places=places_out, aliases=aliases,
                  legacy=dict(lang=leg['lang'], places=leg['places']),
                  ui=ui)
    dump(places, os.path.join(dirs['data'], 'places.json'), pretty=True)
    expected.add('data/places.json')

    write_report(report, skipped, dups, man, out_root, expected)
    if args.no_audio:
        log('проверочный запуск без MP3: zip не собран')
        return

    # лишние файлы в папке сборки (от прошлых запусков) — убрать
    for k, d in dirs.items():
        for f in os.listdir(d):
            if f.endswith('.tmp') or (k + '/' + f) not in expected:
                os.remove(os.path.join(d, f))

    zpath = os.path.join(BUILD, 'audio-gid-v2.zip')
    with zipfile.ZipFile(zpath + '.tmp', 'w', zipfile.ZIP_STORED) as z:
        for rel in sorted(expected):
            z.write(os.path.join(out_root, *rel.split('/')), man['folder'] + '/' + rel)
    os.replace(zpath + '.tmp', zpath)
    size = sum(os.path.getsize(os.path.join(out_root, *r.split('/'))) for r in expected)
    log('готово: %d файлов, %.1f МБ -> %s' % (len(expected), size / 1e6, out_root))


def write_report(rows, skipped, dups, man, out_root, expected):
    L = ['---', 'tags: [работа, easy-trip, аудиогид]', '---', '', '# Сборка аудиогида v2 — отчёт', '',
         'Файл пишет `tools/build.py` при каждой сборке — руками не править. См. [[00-Обзор]].', '',
         'Собрано: %s. Папка для загрузки: `%s` -> в файл-менеджере `%s`.' % (
             datetime.datetime.now().strftime('%Y-%m-%d %H:%M'), out_root, man['folder']), '']
    cached = {}
    for r in rows:
        if r.get('cached'):
            p = r['key'].rsplit('.', 1)[0]
            cached[p] = cached.get(p, 0) + 1
    if cached:
        L += ['Из прошлой сборки, без исходников в папке (разбор PDF, расшифровка, MP3, фото — из `.build`): '
              + ', '.join('%s (%d)' % kv for kv in cached.items()) + '.', '']
    L += ['| запись | статус | совпадение текста с речью | абзацев показано | фото |', '|---|---|---|---|---|']
    for r in rows:
        L.append('| %s | %s | %s | %s | %s |' % (r['key'], r['status'],
                                                  ('%.0f%%' % (100 * r['match'])) if 'match' in r else '',
                                                  r.get('paras', ''), r.get('slides', '')))
    L += ['', '## Замечания по записям', '']
    for r in rows:
        for n in r['notes']:
            L.append('- **%s**: %s' % (r['key'], n))
    if skipped:
        L += ['', '## Файлы, которые не удалось отнести к точке/языку', ''] + ['- ' + s for s in skipped]
    if dups:
        L += ['', '## Дубликаты (не использованы)', ''] + ['- ' + s for s in dups]
    if man.get('unused_images'):
        L += ['', '## Фото без места в сценарии', ''] + ['- ' + s for s in man['unused_images']]
    # отчёт кладём рядом с заметками (не в .build): его читают и контент-команда, и git
    with open(os.path.join(ROOT, 'Отчёт-сборки.md'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(L) + '\n')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
