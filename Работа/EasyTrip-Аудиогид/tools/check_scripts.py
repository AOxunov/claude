# -*- coding: utf-8 -*-
"""Самопроверка работы с текстом: python -I check_scripts.py
разбор PDF (scripts.py), следы извлечения (build.py), «есть ли фраза в записи» (align.py)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from align import align  # noqa: E402
from build import fix_pdf_traces  # noqa: E402
from scripts import _continues, _heal  # noqa: E402


def fix(t):
    return fix_pdf_traces([t])[0][0]


# дефис на переносе строки
assert fix('asta- sekin') == 'asta-sekin'
assert fix('1912– 1918') == '1912–1918'
assert fix('Trink- und Badewasser') == 'Trink- und Badewasser'
assert fix('слово — слово') == 'слово — слово'

# лам-алиф с огласовкой: перевёрнутый чиним, обычный танвин на алифе не трогаем
ALEF, LAM, SHADDA, TANWEEN = (chr(c) for c in (0x627, 0x644, 0x651, 0x64B))
assert fix('أ' + ALEF + SHADDA + LAM + ' تنبهر') == 'أ' + LAM + SHADDA + ALEF + ' تنبهر'
assert fix('ظ' + ALEF + TANWEEN + SHADDA + LAM + ' من') == 'ظ' + LAM + TANWEEN + SHADDA + ALEF + ' من'
assert fix('كتاب' + ALEF + TANWEEN + ' لك') == 'كتاب' + ALEF + TANWEEN + ' لك'

# арабский абзац: оборванный переносом продолжается, законченный — нет
assert _continues('كل منها يختلف قليلاً عن', 'جارتها.')
assert not _continues('مرات عديدة.', 'أُضيفت غرف جديدة.')

# потерянная буква берётся из строки pypdf, а его нечитаемые знаки — нет
assert _heal('قد ترى سقالت أو', {'قد', 'ترى', 'أو'}, ['قد ترى سقالات أو']) == 'قد ترى سقالات أو'
broken = 'السجناء يُدل' + chr(0) + 'ون إليها'
assert _heal('السجناء يُدلَّون إليها', {'السجناء', 'إليها'}, [broken]) == 'السجناء يُدلَّون إليها'


def spoken(gap):
    """Между двумя фразами записи — тишина gap секунд; в сценарии там ещё одна фраза."""
    words, t = [], 0.0
    for part in ('The prison stood beside the great fortress', 'Two men were almost forgotten by the empire'):
        for w in part.split():
            words.append(dict(w=' ' + w, s=t, e=t + 0.4, p=0.9))
            t += 0.4
        t += gap
    tr = dict(seconds=t, segments=[dict(start=0.0, end=t, text='', words=words)])
    text = ['The prison stood beside the great fortress.', 'Britain did not respond.',
            'Two men were almost forgotten by the empire.']
    return [q['spoken'] for q in align(text, tr, 'en')['paragraphs']]


assert spoken(0.8) == [True, False, True]   # обычная пауза: фразы в записи нет
assert spoken(3.0) == [True, True, True]    # места хватает: фразу пропустило распознавание
print('ok')
