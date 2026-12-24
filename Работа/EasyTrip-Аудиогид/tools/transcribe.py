# -*- coding: utf-8 -*-
r"""Распознавание озвучки новых точек (faster-whisper large-v3, GPU).

Нужно не ради текста — текст берём из сценариев PDF, — а ради времени:
когда звучит каждое слово. По этим меткам потом выравниваем абзацы
сценария (align.py).

На выходе по файлу на запись: <out>/<place>.<lang>.json
  {"file", "place", "lang", "seconds", "segments": [{start, end, text,
   words: [{w, s, e, p}]}]}
Готовые пропускает — можно прерывать и запускать заново.

Запуск:  python transcribe.py <папка с WAV> <папка для json> [cuda|cpu]
"""
import io
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from guide_sources import classify  # noqa: E402


def enable_cuda_dlls():
    """nvidia-* колёса кладут DLL в site-packages/nvidia/*/bin, а ctranslate2
    ищет cublas/cudnn только по PATH. Дописываем туда до импорта faster_whisper."""
    import site
    roots = list(site.getsitepackages()) + [os.path.join(sys.prefix, 'Lib', 'site-packages')]
    found = []
    for root in roots:
        base = os.path.join(root, 'nvidia')
        if not os.path.isdir(base):
            continue
        for sub in sorted(os.listdir(base)):
            p = os.path.join(base, sub, 'bin')
            if os.path.isdir(p) and p not in found:
                found.append(p)
    for p in found:
        if hasattr(os, 'add_dll_directory'):
            try:
                os.add_dll_directory(p)
            except OSError:
                pass
    if found:
        os.environ['PATH'] = os.pathsep.join(found) + os.pathsep + os.environ.get('PATH', '')


def main(src, out, device='cuda'):
    sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
    os.makedirs(out, exist_ok=True)
    todo = []
    for f in sorted(os.listdir(src), key=str.lower):
        if not f.lower().endswith('.wav'):
            continue
        place, lang = classify(f)
        if not place or not lang:
            print('ПРОПУСК (не распознано имя):', f)
            continue
        dst = os.path.join(out, '%s.%s.json' % (place, lang))
        if os.path.exists(dst):
            continue
        todo.append((f, place, lang, dst))
    print('к распознаванию: %d файлов' % len(todo))
    if not todo:
        return

    model = load_model(device)
    for k, (f, place, lang, dst) in enumerate(todo, 1):
        t0 = time.time()
        segs, info = model.transcribe(os.path.join(src, f), language=lang, **OPTS)
        res = []
        for s in segs:
            res.append(dict(
                start=round(s.start, 2), end=round(s.end, 2), text=s.text.strip(),
                words=[dict(w=w.word, s=round(w.start, 2), e=round(w.end, 2),
                            p=round(w.probability, 3)) for w in (s.words or [])]))
        doc = dict(file=f, place=place, lang=lang, seconds=round(info.duration, 2),
                   model='large-v3', segments=res)
        save_doc(doc, dst)
        nw = sum(len(s['words']) for s in res)
        print('[%2d/%d] %-18s %s  %5.0f с аудио, %4d слов, %4.0f с работы' % (
            k, len(todo), place, lang, info.duration, nw, time.time() - t0))


# без связки с прошлым текстом Whisper реже зацикливается
OPTS = dict(beam_size=5, word_timestamps=True, vad_filter=False, condition_on_previous_text=False)
REPAIR_TAIL = 2.0   # секунд записи после куска retranscribe, которые распознаём, но не подставляем


def load_model(device):
    if device == 'cuda':
        enable_cuda_dlls()
    from faster_whisper import WhisperModel
    # модель (3 ГБ) держим рядом со сборкой: кэш на C: чистят, и она качалась заново
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.build', 'models')
    return WhisperModel('large-v3', device=device, download_root=root,
                        compute_type='float16' if device == 'cuda' else 'int8')


def save_doc(doc, dst):
    tmp = dst + '.tmp'
    with io.open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(doc, fh, ensure_ascii=False)
    os.replace(tmp, dst)


def _seg(words):
    return dict(start=words[0]['s'], end=words[-1]['e'],
                text=''.join(w['w'] for w in words).strip(), words=words)


def repair(jobs, device='cuda'):
    """Распознать заново отрезки, которые Whisper пропустил, и подставить их слова.

    Бывает: полминуты речи без единого слова, потом пара слов со сжатым
    временем — и абзацы этого места выходят «нет в записи». Отдельно такой
    отрезок распознаётся нормально. jobs: [(wav, json расшифровки, [[от, до], ...])]
    (отрезки — manifest.json, retranscribe). Распознаём с запасом REPAIR_TAIL
    после «до» (последнюю фразу куска Whisper обрывает и пишет хуже), а
    подставляем только слова, которые начинаются внутри [от, до). Сделанные
    отрезки записываются в "repairs" расшифровки и второй раз не распознаются.
    """
    model = None
    for wav, dst, windows in jobs:
        with io.open(dst, encoding='utf-8') as fh:
            doc = json.load(fh)
        done = doc.setdefault('repairs', [])
        for a, b in [[float(x) for x in w] for w in windows]:
            if [a, b] in done:
                continue
            if model is None:
                model = load_model(device)
            segs, _ = model.transcribe(wav, language=doc['lang'], **OPTS,
                                       clip_timestamps=[a, min(b + REPAIR_TAIL, doc['seconds'])])
            new = []
            for s in segs:
                ws = [dict(w=w.word, s=round(w.start, 2), e=round(w.end, 2), p=round(w.probability, 3))
                      for w in (s.words or []) if a <= w.start < b]
                if ws:
                    new.append(_seg(ws))
            old = []
            for s in doc['segments']:
                ws = [w for w in s['words'] if not a <= w['s'] < b]
                if len(ws) == len(s['words']):
                    old.append(s)
                elif ws:
                    old.append(_seg(ws))
            doc['segments'] = sorted(old + new, key=lambda s: s['start'])
            done.append([a, b])
            save_doc(doc, dst)
            print('распознано заново: %s.%s %.1f–%.1f с, слов: %d' % (
                doc['place'], doc['lang'], a, b, sum(len(s['words']) for s in new)))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else 'cuda')
