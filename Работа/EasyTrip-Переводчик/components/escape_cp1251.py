# -*- coding: utf-8 -*-
r"""Заменяет в js.txt компонентов символы вне Windows-1251 на \uXXXX.

Зачем: код компонента попадает в конструктор через копирование, и всё, чего
нет в Windows-1251, по дороге может молча стать «?» (п.7.6 справочника
«Как писать компонент в конструкторе»). В JS \u-код работает и в строках,
и в регулярках; в комментариях просто читается как текст.

content.txt и css.txt не трогаем — только проверяем: в шаблоне \u-код вне
выражений не работает, такие символы надо выносить в js.

Запуск:  python escape_cp1251.py [папка components]     (без папки — своя, переводчика)
"""
import os
import sys

HERE = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))


def ok(ch):
    try:
        ch.encode('cp1251')
        return True
    except UnicodeEncodeError:
        return False


def esc(ch):
    cp = ord(ch)
    if cp <= 0xFFFF:
        return '\\u%04x' % cp
    cp -= 0x10000
    return '\\u%04x\\u%04x' % (0xD800 + (cp >> 10), 0xDC00 + (cp & 0x3FF))


def main():
    bad = 0
    for comp in sorted(os.listdir(HERE)):
        d = os.path.join(HERE, comp)
        if not os.path.isfile(os.path.join(d, 'js.txt')):
            continue
        p = os.path.join(d, 'js.txt')
        s = open(p, encoding='utf-8').read()
        out = ''.join(c if ok(c) else esc(c) for c in s)
        if out != s:
            with open(p, 'w', encoding='utf-8', newline='\n') as fh:
                fh.write(out)
            print('%s/js.txt: заменено символов: %d' % (comp, sum(1 for c in s if not ok(c))))
        for name in ('content.txt', 'css.txt'):
            q = os.path.join(d, name)
            for n, line in enumerate(open(q, encoding='utf-8'), 1):
                chars = sorted(set(c for c in line if not ok(c)))
                if chars:
                    bad += 1
                    print('%s/%s:%d: вне Windows-1251: %s' % (comp, name, n, ' '.join('U+%04X' % ord(c) for c in chars)))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
