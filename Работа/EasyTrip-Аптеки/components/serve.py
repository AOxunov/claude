# -*- coding: utf-8 -*-
r"""
Стенд раздела «Аптеки»: компонент и те же эндпоинты P01 — через эмулятор стадий (tools/emu_ph.py) на
локальных копиях баз pl_ph (P01) и ms_ph (01, 02, 03). Только чтение.

  /api/v1/ti/pharmacy/<имя>   -> стадии P01; ответ как у платформы: {"data": тело}
  /store/api/v1/file/...      -> иконки сайта из папки assets
  /                           -> stand.html; остальное — файлы этой папки

Где посетитель, язык сайта и сбои сервера выбираются на панели стенда. Заголовок X-Stand: fail — 500,
slow — ответ через 2 секунды, empty — пустое тело.

Запуск:  python -I serve.py [--port 8768] [--pl pl_ph] [--ms ms_ph] [--work <папка>]
Затем:   http://127.0.0.1:8768/
"""
import argparse
import json
import os
import sys
import threading
import time
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
EMU = os.path.join(os.path.dirname(ROOT), 'EasyTrip-Бонусные-карты', 'tools', 'emu.py')
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import emu_ph  # noqa: E402

API = '/api/v1/ti/pharmacy/'
LOCK = threading.Lock()          # эмулятор не потокобезопасен: один вызов эндпоинта за раз


class Handler(SimpleHTTPRequestHandler):
    extensions_map = dict(SimpleHTTPRequestHandler.extensions_map,
                          **{'.txt': 'text/plain; charset=utf-8', '.html': 'text/html; charset=utf-8'})

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=HERE, **kw)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()

    def log_message(self, fmt, *args):
        pass

    def send_json(self, code, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path.startswith(API):
            return self.api(u.path[len(API):], dict(urllib.parse.parse_qsl(u.query)))
        if u.path.startswith('/store/api/v1/file/'):
            self.path = '/assets/' + os.path.basename(u.path)
        elif u.path == '/':
            self.path = '/stand.html'
        return super().do_GET()

    def api(self, name, params):
        mode = self.headers.get('X-Stand') or ''
        if ('GET', emu_ph.P + name) not in emu_ph.eps:
            return self.send_json(404, {'message': 'Endpoint not found'})
        # Как на сервере: негодный токен — 401 даже на открытом эндпоинте
        if self.headers.get('Authorization'):
            return self.send_json(401, {'message': 'Недействительный токен'})
        if mode == 'fail':
            return self.send_json(500, {'message': 'stand: fail'})
        if mode == 'slow':
            time.sleep(2)
        with LOCK:
            body, err = emu_ph.call(name, **params)
        print('  %s %s -> %s' % (name, params, err or 'total %s, items %d' % (body['total'], len(body['items']))), flush=True)
        if err:
            return self.send_json(500, {'message': err})
        return self.send_json(200, {'data': None if mode == 'empty' else body})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8768)
    ap.add_argument('--pl', default='pl_ph')
    ap.add_argument('--ms', default='ms_ph')
    ap.add_argument('--work', default=os.path.join(os.environ.get('TEMP') or HERE, 'tph-stand'))
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    emu_ph.setup(EMU, a.work, a.pl, a.ms)
    if not emu_ph.eps:
        sys.exit('В %s нет эндпоинтов v1/ti/pharmacy/* — сначала P01-Platon-API-аптеки.sql' % a.pl)
    print('эндпоинтов P01: %d, базы %s / %s' % (len(emu_ph.eps), a.pl, a.ms))
    print('http://127.0.0.1:%d/' % a.port, flush=True)
    ThreadingHTTPServer(('127.0.0.1', a.port), Handler).serve_forever()


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
