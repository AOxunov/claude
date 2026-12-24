# -*- coding: utf-8 -*-
"""Проверка правил склейки строк из scripts.py: python -I check_scripts.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scripts import _continues, _heal, _join  # noqa: E402

# дефис на переносе строки
assert _join('asta-', 'sekin') == 'asta-sekin'
assert _join('1912–', '1918') == '1912–1918'
assert _join('Trink-', 'und Badewasser') == 'Trink- und Badewasser'
assert _join('слово —', 'слово') == 'слово — слово'

# арабский абзац: оборванный переносом продолжается, законченный — нет
assert _continues('كل منها يختلف قليلاً عن', 'جارتها.')
assert not _continues('مرات عديدة.', 'أُضيفت غرف جديدة.')

# потерянная буква берётся из строки pypdf, а его нечитаемые знаки — нет
assert _heal('قد ترى سقالت أو', {'قد', 'ترى', 'أو'}, ['قد ترى سقالات أو']) == 'قد ترى سقالات أو'
broken = 'السجناء يُدل' + chr(0) + 'ون إليها'
assert _heal('السجناء يُدلَّون إليها', {'السجناء', 'إليها'}, [broken]) == 'السجناء يُدلَّون إليها'
print('ok')
