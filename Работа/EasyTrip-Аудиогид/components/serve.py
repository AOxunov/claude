# -*- coding: utf-8 -*-
r"""
Локальный сервер стенда: раздаёт файлы по тем же адресам, что и easy-trip.com,
поэтому компоненты проверяются с адресами по умолчанию, без подмены.

  /store/api/v1/file/audio-gid/v2/...  ->  ../.build/upload/audio-gid/v2/  (новая сборка)
  /store/api/v1/file/audio-gid/...     ->  папка старого гида 2010 года (--legacy)
  всё остальное                         ->  эта папка (stand.html, компоненты)

Range и Accept-Ranges обязательны: без них браузер считает mp3
неперематываемым и молча откатывает перемотку в начало. Cache-Control: no-store
— как на боевом хранилище.

Запуск:  python serve.py [--port 8766] [--legacy <папка upload-flat старого гида>]
Затем:   http://127.0.0.1:8766/stand.html
"""
import argparse
import os
import posixpath
import re
import sys
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD_V2 = os.path.join(os.path.dirname(HERE), '.build', 'upload', 'audio-gid', 'v2')
LEGACY_DEFAULT = r'C:\Users\pro10\Downloads\Bukhara_extracted\upload-flat'
RANGE_RE = re.compile(r'bytes=(\d*)-(\d*)')
ROUTES = []          # (префикс адреса, папка на диске), длинные префиксы первыми


class Handler(SimpleHTTPRequestHandler):
    extensions_map = dict(SimpleHTTPRequestHandler.extensions_map,
                          **{'.webp': 'image/webp', '.mp3': 'audio/mpeg', '.json': 'application/json',
                             '.txt': 'text/plain; charset=utf-8', '.mjs': 'text/javascript'})

    def translate_path(self, path):
        path = urllib.parse.unquote(path.split('?', 1)[0].split('#', 1)[0])
        path = posixpath.normpath(path)
        for prefix, folder in ROUTES:
            if path == prefix.rstrip('/') or path.startswith(prefix):
                rest = path[len(prefix):].lstrip('/')
                full = os.path.normpath(os.path.join(folder, *[p for p in rest.split('/') if p not in ('', '.', '..')]))
                if os.path.commonpath([full, os.path.normpath(folder)]) != os.path.normpath(folder):
                    return os.path.join(folder, '__denied__')
                return full
        return os.path.join(HERE, '__missing__')

    def end_headers(self):
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Cache-Control', 'no-store')
        SimpleHTTPRequestHandler.end_headers(self)

    def send_head(self):
        rng = self.headers.get('Range')
        path = self.translate_path(self.path)
        if not rng or os.path.isdir(path) or not os.path.exists(path):
            return SimpleHTTPRequestHandler.send_head(self)
        m = RANGE_RE.match(rng.strip())
        if not m:
            return SimpleHTTPRequestHandler.send_head(self)
        size = os.path.getsize(path)
        first, last = m.group(1), m.group(2)
        if first == '':                       # bytes=-N — последние N байт
            start, end = max(0, size - int(last or 0)), size - 1
        else:
            start, end = int(first), (int(last) if last else size - 1)
        end = min(end, size - 1)
        if start > end or start >= size:
            self.send_response(416)
            self.send_header('Content-Range', 'bytes */%d' % size)
            self.end_headers()
            return None
        self.send_response(206)
        self.send_header('Content-Type', self.guess_type(path))
        self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, size))
        self.send_header('Content-Length', str(end - start + 1))
        self.end_headers()
        # SimpleHTTPRequestHandler скопировал бы весь остаток файла —
        # отдаём нужный кусок сами и возвращаем None.
        with open(path, 'rb') as f:
            f.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                chunk = f.read(min(64 * 1024, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    break
                remaining -= len(chunk)
        return None

    def log_message(self, fmt, *args):
        pass                                  # не засоряем вывод


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8766)
    ap.add_argument('--legacy', default=LEGACY_DEFAULT)
    a = ap.parse_args()
    ROUTES[:] = [('/store/api/v1/file/audio-gid/v2/', BUILD_V2),
                 ('/store/api/v1/file/audio-gid/', a.legacy),
                 ('/', HERE)]
    for prefix, folder in ROUTES:
        print('%-36s -> %s%s' % (prefix, folder, '' if os.path.isdir(folder) else '   (НЕТ ТАКОЙ ПАПКИ)'))
    print('http://127.0.0.1:%d/stand.html' % a.port, flush=True)
    ThreadingHTTPServer(('127.0.0.1', a.port), Handler).serve_forever()


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
