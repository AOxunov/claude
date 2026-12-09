# -*- coding: utf-8 -*-
r"""
Компоненты аудиогида на easy-trip.com: чтение и сохранение через API формы конструктора.

  python -I platon_api.py pull                  прочитать оба компонента, сравнить с файлами
  python -I platon_api.py pull AudioGuideList   только один
  python -I platon_api.py push AudioGuidePlace         показать, что изменится (ничего не сохраняет)
  python -I platon_api.py push AudioGuidePlace --yes   сохранить на сайт, перечитать и сверить

Тот же запрос, что делает форма: GET/PUT /form/api/v1/platon_page_components/<id>?_target=modal.
PUT перезаписывает запись целиком, поэтому тело = formData с сервера, в котором заменены только
content, js и css из файлов; name, note, is_global остаются как на сайте.

Перед каждым сохранением копия с сервера кладётся в ../.build/server/ (для отката: push старой копии —
вставить её поля в файлы или конструктор). Запросы по одному, без параллели: сервер банит поток
запросов (09.12.2026 сайт ~10 мин не отвечал этому ПК после двух проходов по 250 запросов).

Токен (роль Platon Admins, живёт ~сутки) — из переменной EASYTRIP_TOKEN или файла
%USERPROFILE%\.easytrip-token. Никогда не класть в vault: он уходит в GitHub. Свежий токен — из
DevTools: Network -> любой запрос к /form/api -> заголовок Authorization.
"""
import base64
import datetime
import difflib
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BACKUP = os.path.join(os.path.dirname(HERE), '.build', 'server')
API = 'https://easy-trip.com/form/api/v1/platon_page_components/%d?_target=modal'
COMPONENTS = {'AudioGuideList': 34, 'AudioGuidePlace': 35}   # id строки в platon_page_components
FIELDS = ('content', 'js', 'css')


def token():
    t = os.environ.get('EASYTRIP_TOKEN', '').strip()
    if not t:
        p = os.path.join(os.path.expanduser('~'), '.easytrip-token')
        if not os.path.exists(p):
            sys.exit('нет токена: EASYTRIP_TOKEN или %s' % p)
        t = open(p, encoding='ascii').read().strip()
    if t.lower().startswith('bearer '):
        t = t[7:]
    try:
        part = t.split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(part + '=' * (-len(part) % 4)))
        left = claims['exp'] - datetime.datetime.now().timestamp()
        if left <= 0:
            sys.exit('токен истёк %s — нужен свежий' %
                     datetime.datetime.fromtimestamp(claims['exp']).strftime('%d.%m %H:%M'))
        if left < 600:
            print('внимание: токен истекает через %d мин' % (left // 60))
    except (IndexError, KeyError, ValueError):
        pass
    return t


def call(method, cid, body=None):
    data = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
    req = urllib.request.Request(API % cid, data=data, method=method, headers={
        'Authorization': 'Bearer ' + token(),
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'uz',
        'Content-Type': 'application/json',
        'Origin': 'https://easy-trip.com',
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        sys.exit('%s %s: HTTP %d %s' % (method, API % cid, e.code, e.read()[:300].decode('utf-8', 'replace')))


def read_server(name):
    d = call('GET', COMPONENTS[name])
    fd = d.get('formData')
    if not isinstance(fd, dict) or fd.get('name') != name:
        sys.exit('id %d: ждали компонент %s, пришло %r' % (COMPONENTS[name], name, fd and fd.get('name')))
    return fd


def read_local(name):
    out = {}
    for f in FIELDS:
        with open(os.path.join(HERE, name, f + '.txt'), encoding='utf-8', newline='') as fh:
            out[f] = fh.read().replace('\r\n', '\n')
    return out


def backup(name, fd):
    os.makedirs(BACKUP, exist_ok=True)
    p = os.path.join(BACKUP, '%s-%s.json' % (name, datetime.datetime.now().strftime('%Y%m%d-%H%M%S')))
    with open(p, 'w', encoding='utf-8') as fh:
        json.dump(fd, fh, ensure_ascii=False, indent=1)
    return p


def compare(name, server, local, quiet=False):
    """Печатает разницу сайт -> файл, возвращает список отличающихся полей."""
    changed = []
    for f in FIELDS:
        a = (server.get(f) or '').replace('\r\n', '\n')
        b = local[f]
        if a == b:
            continue
        changed.append(f)
        if quiet:
            continue
        diff = list(difflib.unified_diff(a.split('\n'), b.split('\n'), 'сайт', 'файл', n=1, lineterm=''))
        plus = sum(1 for x in diff if x.startswith('+') and not x.startswith('+++'))
        minus = sum(1 for x in diff if x.startswith('-') and not x.startswith('---'))
        print('  %s: -%d +%d строк' % (f, minus, plus))
        for line in diff[2:42]:
            print('    ' + line[:150])
        if len(diff) > 42:
            print('    … ещё %d строк разницы' % (len(diff) - 42))
    return changed


def cp1251_problems(local):
    bad = []
    for f, text in local.items():
        for i, ch in enumerate(text):
            try:
                ch.encode('cp1251')
            except UnicodeEncodeError:
                bad.append('%s.txt: %r в позиции %d' % (f, ch, i))
                break
    return bad


def pull(names):
    for name in names:
        fd = read_server(name)
        p = backup(name, fd)
        ch = compare(name, fd, read_local(name))
        print('%s (id %d): %s; копия -> %s' % (name, COMPONENTS[name],
              'совпадает с файлами' if not ch else 'отличается: ' + ', '.join(ch), os.path.relpath(p, HERE)))


def push(name, yes):
    local = read_local(name)
    bad = cp1251_problems(local)
    if bad:
        sys.exit('буквы вне Windows-1251 (п.7.6) — сначала python -I escape_cp1251.py:\n  ' + '\n  '.join(bad))
    fd = read_server(name)
    p = backup(name, fd)
    print('%s (id %d), копия с сайта -> %s' % (name, COMPONENTS[name], os.path.relpath(p, HERE)))
    ch = compare(name, fd, local)
    if not ch:
        print('на сайте уже то же самое — сохранять нечего')
        return
    if not yes:
        print('\nничего не сохранено. Сохранить: python -I platon_api.py push %s --yes' % name)
        return
    body = dict(fd)
    body.update(local)
    call('PUT', COMPONENTS[name], body)
    after = read_server(name)
    left = compare(name, after, local, quiet=True)
    others = [k for k in fd if k not in FIELDS and fd[k] != after.get(k)]
    if left or others:
        sys.exit('сохранено, но на сайте не то: %s — смотрите копию %s' % (', '.join(left + others), p))
    print('сохранено и сверено: %s на сайте совпадают с файлами' % ', '.join(ch))


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if not args or args[0] not in ('pull', 'push'):
        sys.exit(__doc__)
    names = args[1:] or (list(COMPONENTS) if args[0] == 'pull' else [])
    for n in names:
        if n not in COMPONENTS:
            sys.exit('неизвестный компонент %s; есть: %s' % (n, ', '.join(COMPONENTS)))
    if args[0] == 'pull':
        pull(names)
    else:
        if len(names) != 1:
            sys.exit('push — по одному компоненту за раз')
        push(names[0], '--yes' in sys.argv)


if __name__ == '__main__':
    main()
