# -*- coding: utf-8 -*-
r"""Удалить на сервере старые версии изменившихся файлов: файл-менеджер не заменяет файл с тем же
именем, поэтому до загрузки новой версии старую надо убрать.

Список — .build/upload-<дата>/удалить-на-сервере.txt (его пишет upload_diff.py). Файл удаляется,
только если на сайте лежит именно старая версия из .build/server-state.zip; уже удалённые и уже
новые пропускаются, незнакомые не трогаются.

Запуск:  python -I delete_changed.py [<список>]          показать, что будет удалено
         python -I delete_changed.py [<список>] --yes    удалить
Тот же запрос, что делает файл-менеджер: DELETE /store/api/v1/info/<путь>. Токен — как у
components/platon_api.py. Запросы по одному: сервер банит поток запросов.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILD = os.path.join(ROOT, '.build')
sys.path.insert(0, os.path.join(ROOT, 'components'))
from platon_api import token  # noqa: E402

SITE = 'https://easy-trip.com/store/api/v1/'
PAUSE = 0.8
FILE = re.compile(r'(audio|images|thumbs|data)/[\w.-]+\.\w+')   # только файл: путь к папке удалил бы папку


def request(method, url, auth=False):
    h = {'Accept': 'application/json, text/plain, */*', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
    if auth:
        h.update({'Authorization': 'Bearer ' + token(), 'Origin': 'https://easy-trip.com',
                  'Referer': 'https://easy-trip.com/system/file-manager'})
    time.sleep(PAUSE)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h, method=method), timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, TimeoutError) as e:
        # запрос не дошёл: состояние не изменилось, повторный запуск продолжит с того же места
        sys.exit('%s %s: нет связи с сайтом (%s) — запустите ещё раз' % (method, url, e))


def children(folder):
    st, body = request('GET', SITE + 'info/' + folder, auth=True)
    if st != 200:
        sys.exit('GET info/%s: HTTP %d %s' % (folder, st, body[:200].decode('utf-8', 'replace')))
    return json.loads(body)['children']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('list', nargs='?', help='список (по умолчанию — из последней папки догрузки)')
    ap.add_argument('--yes', action='store_true', help='удалить; без него — только показать')
    args = ap.parse_args()
    path = args.list or max(glob.glob(os.path.join(BUILD, 'upload-*', 'удалить-на-сервере.txt')))
    folder = json.load(open(os.path.join(HERE, 'manifest.json'), encoding='utf-8'))['folder']
    rels = [l.strip() for l in open(path, encoding='utf-8') if l.strip()]
    bad = [r for r in rels if not FILE.fullmatch(r)]
    if bad:
        sys.exit('в списке не файлы: %s' % bad)
    sha = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
    with zipfile.ZipFile(os.path.join(BUILD, 'server-state.zip')) as z:
        old = {r: sha(z.read(folder + '/' + r)) for r in rels}
    new = {r: sha(open(os.path.join(BUILD, 'upload', folder, *r.split('/')), 'rb').read()) for r in rels}

    dirs = sorted({r.split('/')[0] for r in rels})
    before = {d: children(folder + '/' + d) for d in dirs}
    print('%s: %d файлов в списке; на сервере сейчас %s' % (path, len(rels), before))
    deleted = []
    for r in rels:
        st, body = request('GET', SITE + 'file/' + folder + '/' + r)
        if st in (400, 404):
            print('  уже нет на сервере:', r)
            continue
        if st != 200:
            sys.exit('GET %s: HTTP %d — остановлено, удалено: %d' % (r, st, len(deleted)))
        if sha(body) == new[r]:
            print('  уже новая версия:', r)
            continue
        if sha(body) != old[r]:
            print('  НЕ ТРОГАЮ — на сервере не та версия, что в server-state.zip:', r)
            continue
        if not args.yes:
            print('  удалить:', r)
            continue
        st, body = request('DELETE', SITE + 'info/' + folder + '/' + r, auth=True)
        if st >= 300:
            sys.exit('DELETE %s: HTTP %d %s — остановлено, удалено: %d' % (
                r, st, body[:200].decode('utf-8', 'replace'), len(deleted)))
        deleted.append(r)
        print('  удалён:', r)
    if args.yes:
        after = {d: children(folder + '/' + d) for d in dirs}
        want = {d: before[d] - sum(r.startswith(d + '/') for r in deleted) for d in dirs}
        print('удалено %d; на сервере теперь %s, ожидалось %s — %s' % (
            len(deleted), after, want, 'сходится' if after == want else 'НЕ СХОДИТСЯ'))
        if after != want:
            sys.exit(1)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
    main()
