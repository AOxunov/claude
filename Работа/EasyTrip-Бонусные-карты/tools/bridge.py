"""Мост HTTP → эмулятор: отвечает на адреса бонусных карт, как platon, выполняя стадии на локальных
копиях через emu.py. Нужен, чтобы прогнать коллекцию Postman без сервера — Newman-ом или самим Postman.

  python -I bridge.py <emu.py> <папка для временных файлов> <user_id> <порт> [база platon] [база microservice]
  node D:/tools/newman/node_modules/newman/bin/newman.js run <коллекция.json> ^
       --env-var base=http://127.0.0.1:<порт>/endpoint/api --env-var et_token=local-token

Базы по умолчанию — pl_check и ms_check: копии со вставленными P01, P02 и 07. Слушает только 127.0.0.1.
Пускает с токеном local-token, иначе отвечает 401, как платформа.
"""
import http.server
import json
import os
import sys
import urllib.parse

SDK_PATHS = ('v1/real-pay/auth/sdk', 'v1/ti/real-pay/auth/sdk')

emu_path, work, user_id, port = sys.argv[1:5]
db_pl = sys.argv[5] if len(sys.argv) > 5 else 'pl_check'
db_ms = sys.argv[6] if len(sys.argv) > 6 else 'ms_check'
TOKEN = 'Bearer local-token'
PREFIX = '/endpoint/api/'

# emu.py без вызова main(): нужны только его функции psql и call
src = open(emu_path, encoding='utf-8').read()
src = src[:src.rindex('\nmain()')]
saved = sys.argv
sys.argv = ['emu', work]
ns = {'__name__': 'emu'}
exec(compile(src, 'emu.py', 'exec'), ns)
sys.argv = saved
orig = ns['psql']
ns['psql'] = lambda db, sql: orig({'platon': db_pl, 'microservice': db_ms}[db], sql)

rows = ns['psql']('platon', """
select json_agg(json_build_object(
        'method', e.method, 'path', e.path, 'auth', e.auth_handler, 'tx', e.has_transaction,
        'stages', (select json_agg(json_build_object('sort', s.sort_order, 'alias', s.alias, 'handler', s.handler,
                                                     'attributes', s.attributes, 'cond', s.access_condition,
                                                     'state', s.state, 'ser', s.serialize_result)
                                   order by s.sort_order)
                   from api_stages s where s.endpoint_id = e.id)))
from api_endpoints e
where e.path like 'v1/ti/bonus/%';
""").strip()
eps = {(x['method'], x['path']): x for x in json.loads(rows)}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, message, data=None):
        body = json.dumps({'error': None if code == 200 else str(code), 'message': message, 'data': data},
                          ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def any(self):
        u = urllib.parse.urlsplit(self.path)
        path = u.path[len(PREFIX):]
        auth = self.headers.get('Authorization')
        raw = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        print(self.command, path, u.query, 'auth ok' if auth == TOKEN else 'auth ' + repr(auth), flush=True)
        if self.command == 'POST' and path in SDK_PATHS:
            # вход в RealPay мост не делает: подставной токен или, с BRIDGE_NO_RS_TOKEN=1, отказ, как без входа Realsoft
            if auth != TOKEN:
                return self.reply(401, 'нет токена')
            if path == 'v1/ti/real-pay/auth/sdk' and os.environ.get('BRIDGE_NO_RS_TOKEN') == '1':
                return self.reply(400, 'Realsoft kassasi uchun RealPay tokeni olinmadi')
            return self.reply(200, None, 'eyJhbGciOiJIUzI1NiJ9.eyJleHAiOjE5MDAwMDAwMDB9.local-signature')
        if (self.command, path) not in eps:
            return self.reply(404, 'нет такого адреса')
        if auth != TOKEN:
            return self.reply(401, 'нет токена')
        params = dict(urllib.parse.parse_qsl(u.query)) if self.command == 'GET' else json.loads(raw.decode('utf-8'))
        body, log, err = ns['call'](eps, self.command, path, params, {'id': user_id, 'username': 'local'})
        return self.reply(200, None, body) if err is None else self.reply(500, err)

    do_GET = do_POST = any


print('endpoints:', len(eps), flush=True)
http.server.HTTPServer(('127.0.0.1', int(port)), Handler).serve_forever()
