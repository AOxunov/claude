# -*- coding: utf-8 -*-
r"""Что догрузить на сервер после сборки: только новые и изменившиеся файлы.

Сравнивает сборку (.build/upload/audio-gid-v2) с тем, что уже лежит на
сервере, — архивом прошлой выкладки .build/server-state.zip, и раскладывает
отличающиеся файлы по тем же подпапкам, что и на сервере:

  .build/upload-<дата>/audio-gid-v2/{audio,images,thumbs,data}/...
  .build/upload-<дата>/удалить-на-сервере.txt   (изменившиеся: файл-менеджер
                                      не заменяет файл с тем же именем)
  .build/audio-gid-v2-<дата>.zip      (то же одним архивом)

Файлы, которые есть на сервере, но выпали из сборки, только перечисляет —
удалять их или нет, решает тот, кто загружает.

Когда файлы загружены:  python upload_diff.py --uploaded
— полный архив текущей сборки становится новым server-state.zip.

Запуск:  python upload_diff.py [--base <архив того, что на сервере>] [--uploaded]
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILD = os.path.join(ROOT, '.build')
STATE = os.path.join(BUILD, 'server-state.zip')
SUBDIRS = ('audio', 'images', 'thumbs', 'data')


def md5_file(path):
    h = hashlib.md5()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default=STATE, help='архив того, что сейчас на сервере')
    ap.add_argument('--uploaded', action='store_true', help='файлы загружены: запомнить текущую сборку')
    args = ap.parse_args()

    man = json.load(open(os.path.join(HERE, 'manifest.json'), encoding='utf-8'))
    folder = man['folder']
    full_zip = os.path.join(BUILD, folder.replace('/', '-') + '.zip')

    if args.uploaded:
        shutil.copyfile(full_zip, args.base)
        print('запомнено: на сервере теперь то же, что в', os.path.basename(full_zip))
        return

    build_root = os.path.join(BUILD, 'upload', *folder.split('/'))
    old = {}
    with zipfile.ZipFile(args.base) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            rel = info.filename.split('/', 1)[1] if info.filename.startswith(folder + '/') else info.filename
            old[rel] = hashlib.md5(z.read(info)).hexdigest()
    cur = {}
    for sub in SUBDIRS:
        d = os.path.join(build_root, sub)
        for f in sorted(os.listdir(d)):
            cur[sub + '/' + f] = md5_file(os.path.join(d, f))

    new = sorted(r for r in cur if r not in old)
    changed = sorted(r for r in cur if r in old and cur[r] != old[r])
    gone = sorted(r for r in old if r not in cur)
    todo = new + changed
    whole_data = len(changed) > 5
    if whole_data:
        # искать столько файлов на сервере по одному долго — проще заменить там всю папку data
        todo += [r for r in cur if r.startswith('data/') and r not in todo]
    if not todo:
        # прошлые папки догрузки не трогаем: из них, может быть, ещё загружают
        print('сравнение с %s: всё %d файлов уже на сервере, загружать нечего' % (
            os.path.basename(args.base), len(cur)))
        for r in gone:
            print('  есть на сервере, но выпал из сборки:', r)
        return

    day = datetime.date.today().isoformat()
    out_root = os.path.join(BUILD, 'upload-' + day)
    if os.path.isdir(out_root):
        # сначала переименовать: если папка открыта (Проводник, загрузка), переименование
        # не пройдёт целиком, и мы ничего не удалим наполовину
        trash = out_root + '.old'
        try:
            os.replace(out_root, trash)
        except OSError as e:
            sys.exit('папка %s занята (%s) — закройте её и запустите ещё раз' % (out_root, e.strerror))
        shutil.rmtree(trash)
    zpath = os.path.join(BUILD, '%s-%s.zip' % (folder.replace('/', '-'), day))
    size = 0
    with zipfile.ZipFile(zpath + '.tmp', 'w', zipfile.ZIP_STORED) as z:
        for rel in todo:
            src = os.path.join(build_root, *rel.split('/'))
            dst = os.path.join(out_root, *folder.split('/'), *rel.split('/'))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            z.write(src, folder + '/' + rel)
            size += os.path.getsize(src)
    os.replace(zpath + '.tmp', zpath)
    with open(os.path.join(out_root, 'удалить-на-сервере.txt'), 'w', encoding='utf-8') as fh:
        fh.write(''.join(r + '\n' for r in changed))

    print('сравнение с %s: новых %d, изменилось %d, без изменений %d' % (
        os.path.basename(args.base), len(new), len(changed), len(cur) - len(new) - len(changed)))
    if whole_data:
        print('  папка data положена целиком: на сервере её можно удалить и загрузить заново')
    for sub in SUBDIRS:
        part = [r for r in todo if r.startswith(sub + '/')]
        if part:
            print('  %-7s %3d файлов' % (sub, len(part)))
    for r in changed:
        print('  изменился:', r)
    if gone:
        print('есть на сервере, но выпали из сборки (%d):' % len(gone))
        for r in gone:
            print('  ', r)
    print('к загрузке: %d файлов, %.1f МБ -> %s' % (len(todo), size / 1e6, out_root))
    print('архивом: %s' % zpath)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
