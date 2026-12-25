# -*- coding: utf-8 -*-
r"""
Стенд переводчика: компонент и те же эндпоинты P01, P03 и P04 — через эмулятор стадий (tools/emu_tr.py) на
локальных копиях баз (pl_tr с P01–P04, ms_tr с 01, 02, 04–07). Проверяет связку «компонент ↔ API»
целиком: имена полей, коды отказа, лайки, страницы истории, загрузку записи.

  /api/v1/ti/translator/<имя>                    -> стадии P01; ответ как у платформы: {"data": тело}
  /file/api/v1/upload/category/<категория>       -> «файловое хранилище» (translator_voice, translator_image):
                                                    файл — в папку стенда, строка — в project.files копии,
                                                    ответ {"id": ...}
  /auth/login?next=...                           -> вход тестовым пользователем
  /                                              -> stand.html; остальное — файлы этой папки

Токен стенда — uuid пользователя (Authorization: Bearer <uuid>); bearer-эндпоинт без него — 401.
Любой другой токен — закончившийся вход: 401 на всех эндпоинтах, как на сервере.
MyMemory — вживую (curl) или подделка, rs-voice (перевод, распознавание, озвучка) и OCR.space (текст
с фото: всегда одно и то же меню) — подделки из emu_tr.py. Чем отвечать, говорит заголовок X-Stand, его ставит панель стенда. Вместо речи озвучка
стенда — короткий звуковой сигнал. tts = 404 — эндпоинта озвучки нет, как на сервере до P03.

Пишет только в копию ms_tr: история, счётчики, сбои, файлы, настройки rsvoice_api_key (подделка
test-key), ocr_api_key (подделка), mymemory_email (пусто), stt_enabled, tts_enabled.

Запуск:  python -I serve.py [--port 8767] [--pl pl_tr] [--ms ms_tr] [--work <папка>]
Затем:   http://127.0.0.1:8767/
"""
import argparse
import base64
import email.parser
import email.policy
import io
import json
import math
import os
import re
import secrets
import struct
import sys
import threading
import time
import urllib.parse
import wave
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), 'tools')
EMU = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'EasyTrip-Бонусные-карты', 'tools', 'emu.py')
sys.path.insert(0, TOOLS)
import emu_tr  # noqa: E402

UUID = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
CTYPE = re.compile(r'^[a-z0-9.+-]+/[a-z0-9.+-]+$')
API = '/api/v1/ti/translator/'
UPLOAD = '/file/api/v1/upload/category/'
MEDIA_DIR = '/srv/platon/backend/resource/media/images/'
# расширения — как у категорий в P01 и P04
ALLOWED = {'translator_voice': ('webm', 'ogg', 'oga', 'opus', 'm4a', 'mp4', 'aac', 'wav', 'mp3'),
           'translator_image': ('jpg', 'jpeg', 'png')}
OCR_KEY = 'K-test'
MAX_BYTES = 1024 * 1024                                                         # max_size 1024 КБ
LOCK = threading.Lock()          # эмулятор не потокобезопасен: один вызов эндпоинта за раз
STATE = {'tts': True, 'files': '', 'beep': ''}
USERS = (('00000000-0000-4000-8000-0000000051a1', 'Пользователь 1'),
         ('00000000-0000-4000-8000-0000000051a2', 'Пользователь 2'))

LOGIN_HTML = '''<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Вход (стенд)</title>
<style>body{font:15px/1.5 "Segoe UI",Roboto,Arial,sans-serif;display:flex;min-height:100vh;margin:0;
align-items:center;justify-content:center;background:#F1F4F9}div{background:#fff;padding:32px;border-radius:16px;
box-shadow:0 8px 32px rgba(16,23,42,.08);min-width:300px}h1{font-size:20px;margin:0 0 6px}p{color:#64748B;margin:0 0 18px}
button{display:block;width:100%;margin-top:10px;padding:12px;border:0;border-radius:200px;background:#1859ED;color:#fff;
font:inherit;cursor:pointer}</style></head><body><div><h1>Вход (стенд)</h1>
<p>Вместо страницы входа платформы. Вернёт на: <code id="n"></code></p>__BUTTONS__</div>
<script>var next = __NEXT__; document.getElementById("n").textContent = next;
function login(u) { localStorage.setItem("auth_token", u); location.replace(next); }</script></body></html>'''


def beep_wav():
    """Два коротких тона, WAV 16 кГц моно — «озвучка» стенда."""
    rate, out = 16000, io.BytesIO()
    frames = bytearray()
    for freq, sec in ((660, .16), (0, .05), (880, .22)):
        for i in range(int(rate * sec)):
            fade = min(1.0, i / 160.0, (rate * sec - i) / 160.0)
            v = 0 if not freq else int(9000 * fade * math.sin(2 * math.pi * freq * i / rate))
            frames += struct.pack('<h', v)
    with wave.open(out, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return base64.b64encode(out.getvalue()).decode('ascii')


class Handler(SimpleHTTPRequestHandler):
    extensions_map = dict(SimpleHTTPRequestHandler.extensions_map,
                          **{'.txt': 'text/plain; charset=utf-8', '.html': 'text/html; charset=utf-8',
                             '.mjs': 'text/javascript'})

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=HERE, **kw)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()

    def log_message(self, fmt, *args):
        pass

    def send_body(self, code, raw, ctype):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def send_json(self, code, obj):
        self.send_body(code, json.dumps(obj, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8')

    def user(self):
        h = self.headers.get('Authorization', '')
        tok = h[7:].strip() if h.startswith('Bearer ') else ''
        return tok if UUID.match(tok) else None

    def fake(self):
        try:
            f = json.loads(self.headers.get('X-Stand') or '{}')
        except ValueError:
            f = {}
        f = f if isinstance(f, dict) else {}
        out = {}
        mm = f.get('mymemory', 'live')
        if mm == 'live':
            out['live_hosts'] = ['api.mymemory.translated.net']
        elif mm in ('ok', 'quota', 'null', 'throw', 'entities', 'string', 'fragment', 'exact', 'far'):
            out['mymemory'] = mm
        if f.get('rsvoice') in ('ok', 'null', 'error'):
            out['rsvoice'] = f['rsvoice']
        if f.get('stt') in ('ok', 'empty', 'null', 'processing', 'throw'):
            out['stt'] = f['stt']
        out['ocr_key'] = OCR_KEY
        out['tts_b64'] = STATE['beep']
        if f.get('tts') in ('utf8', 'silent', 'limit', 'throw', 'json', 'url', '404'):
            out['tts'] = f['tts']
        return out

    # ---------- маршруты ----------
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path.startswith(API):
            return self.api('GET', u.path[len(API):], dict(urllib.parse.parse_qsl(u.query)))
        if u.path == '/auth/login':
            return self.login(u.query)
        if u.path == '/stand/state':
            return self.send_json(200, {'tts': STATE['tts']})
        if u.path == '/':
            self.path = '/stand.html'
        return super().do_GET()

    def do_POST(self):
        u = urllib.parse.urlsplit(self.path)
        n = int(self.headers.get('Content-Length') or 0)
        if n > 4 * MAX_BYTES:
            return self.send_json(413, {'message': 'Payload too large'})
        body = self.rfile.read(n) if n else b''
        if u.path.startswith(API):
            try:
                params = json.loads(body.decode('utf-8') or '{}')
            except ValueError:
                return self.send_json(400, {'message': 'Bad JSON'})
            return self.api('POST', u.path[len(API):], params if isinstance(params, dict) else {})
        if u.path.startswith(UPLOAD) and u.path[len(UPLOAD):] in ALLOWED:
            return self.upload(u.path[len(UPLOAD):], body)
        if u.path == '/stand/tts':
            return self.stand_tts(body)
        return self.send_json(404, {'message': 'Not found'})

    # ---------- эндпоинты P01 ----------
    def api(self, method, name, params):
        path = 'v1/ti/translator/' + name
        ep = emu_tr.eps.get((method, path))
        fake = self.fake()
        if not ep or (name == 'tts' and fake.get('tts') == '404'):
            return self.send_json(404, {'message': 'Endpoint not found: %s %s' % (method, path)})
        user = self.user()
        # Как на сервере: негодный токен — 401 даже на открытом эндпоинте
        if self.headers.get('Authorization') and not user:
            return self.send_json(401, {'message': 'Недействительный токен'})
        if ep['auth'] == 'bearer' and not user:
            return self.send_json(401, {'message': 'Unauthorized'})
        with LOCK:
            body, err = emu_tr.call(method, path, params, user, **fake)
        if err:
            print('  500 %s %s: %s' % (method, path, err), flush=True)
            return self.send_json(500, {'message': err})
        print('  %s %s -> %s' % (method, path, json.dumps(body, ensure_ascii=False)[:160]), flush=True)
        return self.send_json(200, {'data': body})

    # ---------- файловое хранилище ----------
    def upload(self, category, body):
        user = self.user()
        if not user:
            return self.send_json(401, {'message': 'Unauthorized'})
        ctype = self.headers.get('Content-Type', '')
        if not ctype.startswith('multipart/form-data'):
            return self.send_json(400, {'message': 'multipart/form-data expected'})
        msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
            b'Content-Type: ' + ctype.encode('latin-1') + b'\r\n\r\n' + body)
        part = None
        for p in msg.iter_parts():
            if p.get_param('name', header='content-disposition') == 'file':
                part = p
                break
        if part is None:
            return self.send_json(400, {'message': 'No file field'})
        data = part.get_payload(decode=True) or b''
        fname = part.get_filename() or ''
        ext = fname.rsplit('.', 1)[-1].lower() if '.' in fname else ''
        if ext not in ALLOWED[category]:
            return self.send_json(400, {'message': 'Extension not allowed: ' + ext})
        if not data or len(data) > MAX_BYTES:
            return self.send_json(400, {'message': 'Bad file size: %d' % len(data)})
        ct = part.get_content_type().lower()
        ct = ct if CTYPE.match(ct) else 'application/octet-stream'
        fid = secrets.token_hex(12)
        with open(os.path.join(STATE['files'], fid + '.' + ext), 'wb') as f:
            f.write(data)
        # state = 0 — как у хранилища на сервере: свежая загрузка не прикреплена к записи
        with LOCK:
            emu_tr.ms("""insert into project.files (id, category_id, content_type, created_at, extension, name, path,
                                   size, state, version, save_mode, created_by)
values ('%s', 8, '%s', localtimestamp, '%s', 'file.%s', '%s%s/%s.%s', %d, 0, 1, 'SYSTEM_SERVER', '%s');"""
                      % (fid, ct, ext, ext, MEDIA_DIR, category, fid, ext, len(data), user))
        print('  upload %s.%s %d байт (%s)' % (fid, ext, len(data), ct), flush=True)
        # поля — как у хранилища на сервере (проверено 25.12.2026); обёртки data у него нет
        return self.send_json(200, {'id': fid, 'name': 'file', 'extension': ext, 'contentType': ct, 'size': len(data),
                                    'createdAt': time.strftime('%d.%m.%Y %H:%M:%S')})

    # ---------- вход и панель ----------
    def login(self, query):
        nxt = dict(urllib.parse.parse_qsl(query)).get('next') or '/'
        if not nxt.startswith('/') or nxt.startswith('//'):
            nxt = '/'
        buttons = ''.join('<button onclick="login(\'%s\')">%s</button>' % u for u in USERS)
        html = (LOGIN_HTML.replace('__BUTTONS__', buttons)
                .replace('__NEXT__', json.dumps(nxt).replace('<', '\\u003c')))
        return self.send_body(200, html.encode('utf-8'), 'text/html; charset=utf-8')

    def stand_tts(self, body):
        try:
            on = bool(json.loads(body.decode('utf-8') or '{}').get('on'))
        except (ValueError, AttributeError):
            return self.send_json(400, {'message': 'Bad JSON'})
        with LOCK:
            emu_tr.setting('tts_enabled', 'true' if on else 'false')
        STATE['tts'] = on
        return self.send_json(200, {'tts': on})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8767)
    ap.add_argument('--pl', default='pl_tr')
    ap.add_argument('--ms', default='ms_tr')
    ap.add_argument('--work', default=os.path.join(os.environ.get('TEMP') or HERE, 'ttr-stand'))
    a = ap.parse_args()
    STATE['files'] = os.path.join(a.work, 'files')
    os.makedirs(STATE['files'], exist_ok=True)
    STATE['beep'] = beep_wav()
    emu_tr.setup(EMU, a.work, a.pl, a.ms)
    if not emu_tr.eps:
        sys.exit('В %s нет эндпоинтов v1/ti/translator/* — сначала P01-Platon-API-переводчик.sql' % a.pl)
    emu_tr.setting('rsvoice_api_key', emu_tr.KEY)       # подделка: rs-voice на стенде поддельный
    emu_tr.setting('mymemory_email', None)
    if 'image' in emu_tr.call('GET', API[5:] + 'phrases')[0]:
        emu_tr.setting('ocr_api_key', OCR_KEY)          # подделка; без 07 такой настройки нет
    emu_tr.setting('stt_enabled', 'true')
    emu_tr.setting('tts_enabled', 'true')
    print('эндпоинтов P01: %d, базы %s / %s, файлы: %s' % (len(emu_tr.eps), a.pl, a.ms, STATE['files']))
    print('http://127.0.0.1:%d/' % a.port, flush=True)
    ThreadingHTTPServer(('127.0.0.1', a.port), Handler).serve_forever()


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
