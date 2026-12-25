"""Сценарий 07 и P04 на локальных копиях: всё, что добавлено для мобильного приложения. Стадии идут через
эмулятор, вместо MyMemory, rs-voice и OCR.space — подделки из emu_tr.py.

  python -I tools/emu_mob.py <emu.py бонусных карт> <папка для временных файлов> [база platon] [база microservice] [старая база platon]

Базы по умолчанию — pl_tr и ms_tr. Старая база platon — без P04 (pl_tr_old): проверяет, что между накаткой
07 и P04 сайт продолжает работать.
Копии одноразовые: сценарий пишет в microservice историю, счётчики, сбои, фото и записи.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import emu_tr as e  # noqa: E402

A = e.A
OCR_KEY = 'K-test'
IMG_DIR = '/srv/platon/backend/resource/media/images/translator_image/'
U = {n: '00000000-0000-4000-8000-0000000f%04d' % n for n in range(1, 13)}


def main():
    emu, work = sys.argv[1], sys.argv[2]
    db_pl, db_ms = sys.argv[3:5] if len(sys.argv) > 4 else ('pl_tr', 'ms_tr')
    old_pl = sys.argv[5] if len(sys.argv) > 5 else None
    e.setup(emu, work, db_pl, db_ms)
    check, ms, setting, CALLS = e.check, e.ms, e.setting, e.CALLS

    def call(method, name, params, user, **fake):
        return e.call(method, A + name, params, user, ocr_key=OCR_KEY, **fake)

    def tr(text, source='auto', target='en', user=U[1], **kw):
        extra = kw.pop('extra', {})
        return call('POST', 'translate', dict({'text': text, 'source': source, 'target': target}, **extra), user, **kw)

    def rows(user, where='true'):
        return int(ms("select count(*) from project.ti_translator_history h where user_id = '%s' and %s;" % (user, where)))

    def photo(fid, user, ext='jpg', size=300000, path=None):
        ms("""insert into project.files (id, category_id, content_type, created_at, extension, name, path, size, state, version, save_mode, created_by)
values ('%s', 9, 'image/jpeg', localtimestamp, '%s', 'p.%s', '%s', %d, 0, 1, 'SYSTEM_SERVER', '%s');"""
           % (fid, ext, ext, path or (IMG_DIR + fid + '.' + ext), size, user))
        return fid

    def hist(user, **params):
        return call('GET', 'history', params, user)[0]

    e.clean('8a81819bmob', '00000000-0000-4000-8000-0000000f')
    setting('mymemory_query', 'raw')
    setting('providers', 'mymemory,rsvoice')
    setting('rsvoice_api_key', e.KEY)
    setting('mymemory_email', None)
    setting('ocr_api_key', None)
    for code in ('translate_per_minute', 'image_per_minute', 'image_per_day', 'stt_per_minute', 'tts_per_minute'):
        setting(code, '1000')

    print('== автоопределение языка')
    b, err = tr('Dov’è la stazione?', target='uz', detect='it')
    check(err is None and b['reason'] is None and b['source'] == 'it' and b['target'] == 'uz' and b['provider'] == 'mymemory_raw'
          and b['translated_text'] == '[it|uz] Dov’è la stazione?' and '&langpair=Autodetect|uz' in CALLS[0]['url'],
          'auto: язык определил MyMemory, в ответе и истории — it', (b, err, CALLS))
    b2, err = tr('Dov’è la stazione?', target='uz')
    check(err is None and b2['id'] == b['id'] and b2['source'] == 'it' and not CALLS, 'тот же текст ещё раз — из истории, язык тот же', (b2, CALLS))
    for raw, want in (('uzn', 'uz'), ('prs', 'fa'), ('zh-CN', 'zh'), ('zh-TW', 'zh-tw'), ('fil', 'tl'), ('pt-BR', 'pt'), ('gom', 'gom')):
        b, err = tr('Zzz ' + raw, detect=raw)
        check(err is None and b['source'] == want, 'код %s от MyMemory — это %s' % (raw, want), (b, err))
    b, err = tr('Регистон майдонига қандай борсам бўлади?', detect='tg')
    check(err is None and b['source'] == 'uz' and b['translated_text'] == '[uz|en] Registon maydoniga qanday borsam bo‘ladi?'
          and 'Autodetect' not in CALLS[0]['url'], 'узбекскую кириллицу узнаём сами: ушла латиница и uz', (b, CALLS))
    b, err = tr('Плов по-бухарски', target='uz', detect='bg')
    check(err is None and b['source'] == 'ru' and 'Autodetect' in CALLS[0]['url'], 'русское название MyMemory принял за болгарский — в ответе ru', b)
    b, err = tr('Где находится музей?', target='uz')
    check(err is None and b['source'] == 'ru' and '&langpair=ru|uz' in CALLS[0]['url'], 'русский вопрос узнаём сами', (b, CALLS))
    n = rows(U[1])
    b, err = tr('Where is the museum?', target='en', detect='en')
    check(err is None and b == {'reason': 'SAME_LANG', 'source': 'en'} and rows(U[1]) == n, 'текст уже на языке перевода — SAME_LANG и язык', b)
    b, err = tr('Bozor qayerda?', target='uz')
    check(err is None and b == {'reason': 'SAME_LANG', 'source': 'uz'} and not CALLS, 'то же, если язык узнали сами: наружу не ходили', (b, CALLS))
    b, err = tr('Hallo', 'de', 'de')
    check(err is None and b == {'reason': 'SAME_LANG'}, 'один язык с обеих сторон, как раньше — SAME_LANG без языка', b)
    b, err = tr('Dove sei?', target='auto')
    check(err is None and b == {'reason': 'BAD_LANG'}, 'target = auto нельзя — BAD_LANG', b)
    b, err = tr('Dove sei adesso?', target='uz', mymemory='quota')
    check(err is None and b == {'reason': 'FAILED'} and len(CALLS) == 1, 'лимит MyMemory, язык неизвестен — rs-voice не зовём, FAILED', (b, CALLS))
    b, err = tr('Где находится касса?', target='uz', mymemory='quota')
    check(err is None and b['provider'] == 'rsvoice' and b['source'] == 'ru', 'лимит MyMemory, но язык узнали сами — выручил rs-voice', b)
    a1, _ = tr('Reg', user=U[2], detect='de')
    a2, _ = tr('Registon maydoniga', user=U[2], detect='uzn')
    a3, _ = tr('Registon maydoniga qanday', user=U[2])
    check(a1['source'] == 'de' and a1['id'] == a2['id'] == a3['id'] and a3['source'] == 'uz' and rows(U[2]) == 1,
          'набор по буквам: язык уточнился, строка в истории одна', (a1, a3))
    b, err = tr('Exit\nNo smoking\n\nThank you', 'en', 'uz', U[2])
    check(err is None and b['translated_text'] == '[en|uz] Exit\n [en|uz] No smoking\n [en|uz] \n [en|uz] Thank you', 'абзацы в переводе целы', b)
    b, err = tr('Exit\nNo smoking here', 'en', 'uz', U[2], mymemory='quota')
    check(err is None and b['translated_text'] == '<rs en>uz> Exit\n<rs en>uz> No smoking here' and 'texts' in CALLS[-1]['body'],
          'rs-voice получает строки списком — перенос цел', (b, CALLS))

    print('== готовые фразы')
    b, err = tr('rahmat', 'uz', 'ko', U[3])
    check(err is None and b['provider'] == 'phrase' and b['translated_text'] == '감사합니다!' and b['id'] and not CALLS,
          'фраза из разговорника: перевод оттуда, наружу не ходили, есть id', (b, err, CALLS))
    lk, err = call('POST', 'like', {'id': b['id'], 'liked': True}, U[3])
    check(err is None and lk['is_liked'] is True, 'фразу можно сохранить')
    b, err = tr('¡Hola!', target='ru', user=U[3])
    check(err is None and b['source'] == 'es' and b['provider'] == 'phrase', 'автоопределение по разговорнику: ¡Hola! — испанский', b)

    print('== перевод без истории')
    b, err = tr('Mi chiamo Anna', target='uz', user=U[4], detect='it', extra={'save': False})
    check(err is None and b['reason'] is None and b['id'] is None and b['is_liked'] is False and b['source'] == 'it'
          and b['translated_text'] == '[it|uz] Mi chiamo Anna' and rows(U[4]) == 0, 'save = false: перевод есть, id пуст, в истории пусто', (b, err))
    b, err = tr('Mi chiamo Anna', target='uz', user=U[4], detect='it', extra={'save': 'true'})
    old = ms("select updated_at from project.ti_translator_history where id = '%s';" % b['id'])
    c, err = tr('Mi chiamo Anna', target='uz', user=U[4], extra={'save': 'false'})
    check(err is None and rows(U[4]) == 1 and c['id'] == b['id'] and not CALLS
          and ms("select updated_at from project.ti_translator_history where id = '%s';" % b['id']) == old,
          'save = false, а перевод уже был в истории: id старый, строка не поднимается', c)

    print('== фото')
    setting('ocr_api_key', None)
    for i in range(1, 20):
        photo('8a81819bmob%013d' % i, U[5])
    fid = lambda i: '8a81819bmob%013d' % i  # noqa: E731

    def image(f, source='ru', target='uz', user=U[5], extra=None, **fake):
        return call('POST', 'image', dict({'file_id': f, 'source': source, 'target': target}, **(extra or {})), user, **fake)

    b, err = image(fid(1))
    p, _ = call('GET', 'phrases', {}, None)
    check(err is None and b == {'reason': 'IMAGE_OFF'} and p['image'] is False and p['image_max_bytes'] == 1048576,
          'без ключа OCR.space — IMAGE_OFF, в phrases image: false', (b, p and p.get('image')))
    setting('ocr_api_key', OCR_KEY)
    p, _ = call('GET', 'phrases', {}, None)
    check(p['image'] is True, 'ключ вписан — image: true')
    photo('8a81819bmobstranger01', U[6])
    photo('8a81819bmobwebp000001', U[5], ext='webp')
    photo('8a81819bmobplaces0001', U[5], path='/srv/platon/backend/resource/media/images/places/x.jpg')
    photo('8a81819bmobbig0000001', U[5], size=1048577)
    for f, s, t, user, reason, label in (
            (fid(1), 'ru', 'uz', None, 'NO_USER', 'без входа'), (fid(1), 'xx', 'uz', U[5], 'BAD_LANG', 'такого языка нет'),
            (fid(1), 'uz', 'uz', U[5], 'SAME_LANG', 'один язык'), ('8a81819bmobstranger01', 'ru', 'uz', U[5], 'IMAGE_FILE', 'чужое фото'),
            ('8a81819bmobwebp000001', 'ru', 'uz', U[5], 'IMAGE_FILE', 'webp'), ('8a81819bmobplaces0001', 'ru', 'uz', U[5], 'IMAGE_FILE', 'фото места, не из папки переводчика'),
            (None, 'ru', 'uz', U[5], 'IMAGE_FILE', 'без file_id'), ('8a81819bmobbig0000001', 'ru', 'uz', U[5], 'IMAGE_TOO_BIG', 'больше 1 МБ')):
        b, err = image(f, s, t, user)
        check(err is None and b == {'reason': reason} and not CALLS, 'image, %s — %s, наружу не ходили' % (label, reason), (b, err, CALLS))

    mark = e.last_error_id()
    b, err = image(fid(1))
    L = b.get('lines') or []
    check(err is None and b['reason'] is None and b['kind'] == 'image' and b['id'] and b['source'] == 'ru' and b['provider'] == 'mymemory_raw'
          and b['image_url'] == 'https://easy-trip.com/file/api/v1/public/download/' + fid(1), 'image: перевод есть, ссылка на фото есть', (b, err))
    check([x['text'] for x in L] == ['МЕНЮ', 'Плов по-бухарски — 45 000', 'Зелёный чай']
          and [x['translation'] for x in L] == ['[ru|uz] МЕНЮ', '[ru|uz] Плов по-бухарски — 45 000', '[ru|uz] Зелёный чай'],
          'строки: точки стали тире, «•...•» выброшена, у каждой строки свой перевод', L)
    check(b['source_text'] == 'МЕНЮ\nПлов по-бухарски — 45 000\nЗелёный чай' and b['translated_text'].split('\n')[2] == '[ru|uz] Зелёный чай',
          'общий текст — те же строки', b)
    check(L[1]['x'] == 40 and L[1]['y'] == 150 and L[1]['w'] == 490 and L[1]['h'] == 38, 'рамка строки собрана из слов, целые пиксели', L[1])
    ocr = [c for c in CALLS if 'ocr.space' in c['url']]
    check(len(ocr) == 1 and len(CALLS) == 2 and 'OCREngine=2' in ocr[0]['body'] and OCR_KEY not in ocr[0]['body'],
          'один запрос к OCR.space, один к переводчику; ключ — в заголовке, не в теле', CALLS)
    check(e.errors_since(mark) == '', 'сбоев не записано')
    c, err = image(fid(1))
    check(err is None and c['id'] == b['id'] and c['lines'] == b['lines'] and not CALLS, 'то же фото ещё раз — из истории, наружу не ходили', (c, CALLS))
    c, err = image(fid(1), 'auto', 'uz')
    check(err is None and c['id'] == b['id'] and not CALLS, 'и с auto тоже')
    c, err = image(fid(1), 'ru', 'en')
    check(err is None and c['id'] != b['id'] and c['lines'][0]['translation'] == '[ru|en] МЕНЮ' and not [x for x in CALLS if 'ocr' in x['url']],
          'то же фото на другой язык: читать заново не нужно, только перевод', (c, CALLS))

    b, err = image(fid(2), 'auto', 'en', ocr=['ДИККАТ!', 'Чикиш унг томонда', 'Тел: +998 71 200 00 00', '09:00–18:00'])
    check(err is None and b['source'] == 'uz' and b['lines'][1]['translation'] == '[uz|en] Chikish ung tomonda'
          and b['lines'][3]['translation'] == '09:00–18:00' and '09:00' not in CALLS[-1]['url'],
          'auto: узбекская вывеска без ў и қ узнана; часы работы не переводим', (b, CALLS))
    b, err = image(fid(3), 'auto', 'uz', ocr=['Exit', 'Entrance fee'], detect='en')
    check(err is None and b['source'] == 'en' and b['translated_text'] == '[en|uz] Exit\n[en|uz] Entrance fee', 'auto: английскую определил MyMemory', b)
    n = rows(U[5])
    b, err = image(fid(4), 'auto', 'en', ocr=['Exit', 'Entrance'], detect='en')
    check(err is None and b == {'reason': 'SAME_LANG', 'source': 'en'} and rows(U[5]) == n, 'надпись уже на языке перевода — SAME_LANG', b)
    for lines, label in (([], 'на фото ничего'), (['•...•', '— —'], 'одни знаки'), (['45 000', '12:30'], 'одни цифры')):
        b, err = image(fid(5), ocr=lines)
        check(err is None and b == {'reason': 'IMAGE_EMPTY'}, '%s — IMAGE_EMPTY' % label, (b, err))
    for kind, words in (('throw', 'Read timed out'), ('error', 'Unable to recognize'), ('busy', 'E584')):
        mark = e.last_error_id()
        b, err = image(fid(6), ocr=kind)
        d = ms('select detail from project.ti_translator_errors where id > %d;' % mark)
        check(err is None and b == {'reason': 'IMAGE_FAILED'} and words in d and OCR_KEY not in d, 'OCR.space: %s — IMAGE_FAILED, причина записана' % kind, (b, err, d))
    setting('ocr_api_key', 'wrong')
    b, err = image(fid(6))
    check(err is None and b == {'reason': 'IMAGE_FAILED'}, 'негодный ключ OCR.space — IMAGE_FAILED', b)
    setting('ocr_api_key', OCR_KEY)
    b, err = image(fid(7), 'ka', 'en', ocr='error3')
    eng = [c['body'].split('OCREngine=')[1][0] for c in CALLS if 'ocr' in c['url']]
    check(err is None and b['reason'] is None and eng == ['3', '2'], 'грузинский: сначала движок 3, при сбое — 2', (b, eng))
    b, err = image(fid(8), ocr_string=True, ocr_plain=True)
    check(err is None and b['lines'][0]['text'] == 'МЕНЮ' and 'x' not in b['lines'][0], 'ответ строкой и без координат — текст всё равно переведён', (b, err))
    b, err = image(fid(9), mymemory='glue')
    check(err is None and b['reason'] is None and b['lines'][0]['translation'] is None and '[ru|uz] Зелёный чай' in b['translated_text'],
          'переводчик склеил строки: общий перевод есть, построчного нет', b)
    b, err = image(fid(10), mymemory='quota')
    check(err is None and b['provider'] == 'rsvoice' and b['lines'][2]['translation'] == '<rs ru>uz> Зелёный чай', 'лимит MyMemory — строки перевёл rs-voice', b)
    b, err = image(fid(11), 'ru', 'ka', mymemory='quota')
    check(err is None and b == {'reason': 'FAILED'} and rows(U[5], "image_id = '%s'" % fid(11)) == 0, 'не перевёл никто — FAILED, в истории пусто', b)
    long = ['Строка номер %02d %s' % (i, 'слово ' * 12) for i in range(30)]
    b, err = image(fid(12), ocr=long)
    got = b.get('lines') or []
    check(err is None and sum(len(x['text']) + 1 for x in got) <= 1501 and len(got) == 17 and all(x['translation'] for x in got)
          and len([c for c in CALLS if 'mymemory' in c['url']]) == 4, 'длинный текст: взяли 1500 символов целыми строками, переводчику — пачками до 500', (len(got), len(CALLS)))
    b, err = image(fid(13), extra={'save': False})
    check(err is None and b['id'] is None and b['lines'][0]['translation'] and rows(U[5], "image_id = '%s'" % fid(13)) == 0, 'save = false: перевод есть, в истории нет', b)
    e.fresh_minute()
    setting('image_per_minute', '2')
    for i in (1, 2, 3):
        photo('8a81819bmoblimit00%02d' % i, U[7])
    res = [image('8a81819bmoblimit00%02d' % i, user=U[7])[0]['reason'] for i in (1, 2, 3)]
    check(res == [None, None, 'RATE_MINUTE'], '2 фото в минуту: третье — RATE_MINUTE', res)
    setting('image_per_minute', '1000')
    setting('image_total_per_day', '3')
    b, err = image('8a81819bmoblimit0003', user=U[7])
    c, _ = image(fid(10))
    check(b == {'reason': 'IMAGE_BUSY'} and c['reason'] is None, 'дневной запас на всех кончился — IMAGE_BUSY, но переведённые фото открываются', (b, c['reason']))
    setting('image_total_per_day', '450')

    print('== история')
    H = U[8]
    ids = {}
    for text, s, t in (('¿Dónde está el museo?', 'es', 'uz'), ('Registon maydoni qayerda?', 'uz', 'en'), ('Хочу плов', 'ru', 'uz'),
                       ('Hisobni keltiring!', 'uz', 'en'), ('Go‘shtsiz ovqat bormi?', 'uz', 'ru')):
        ids[text] = tr(text, s, t, H)[0]['id']
    photo('8a81819bmobhist000001', H)
    ids['фото'] = image('8a81819bmobhist000001', 'ru', 'uz', H)[0]['id']
    h = hist(H, limit='3')
    check(h['reason'] is None and h['total'] == 6 and h['has_more'] is True and len(h['items']) == 3 and h['kinds'] == {'text': 5, 'image': 1},
          'total, kinds и страница', h)
    check(h['langs'] == [{'code': 'uz', 'total': 6}, {'code': 'ru', 'total': 3}, {'code': 'en', 'total': 2}, {'code': 'es', 'total': 1}],
          'langs: языки вкладки по числу строк', h['langs'])
    x = h['items'][0]
    check(x['kind'] == 'image' and x['image_url'].endswith('8a81819bmobhist000001') and 'lines' not in x and 'image_lines' not in x
          and x['translated_at'][10] == 'T' and x['translated_at'].endswith('+05:00') and len(x['translated_at']) == 25,
          'строка с фото: ссылка, время с часовым поясом, без построчных данных', x)
    check(h['items'][1]['image_url'] is None and h['items'][1]['kind'] == 'text', 'у текста image_url пуст', h['items'][1])
    h = hist(H, kind='image')
    check(h['total'] == 1 and h['kinds'] == {'text': 5, 'image': 1} and [l['code'] for l in h['langs']] == ['ru', 'uz'], 'kind = image: одно фото, счётчики видов прежние', h)
    h = hist(H, kind='text', lang='en')
    check(h['total'] == 2 and all('en' in (i['source'], i['target']) for i in h['items']) and len(h['langs']) == 4, 'kind + lang: два перевода с английским, кнопки языков на месте', h)
    for q, want in (("go'sht", 'Go‘shtsiz ovqat bormi?'), ('ПЛОВ', None), ('museo', '¿Dónde está el museo?'), ('hisobni', 'Hisobni keltiring!')):
        h = hist(H, q=q, kind='text')
        check(h['total'] == 1 and (want is None or h['items'][0]['source_text'] == want), 'поиск «%s»' % q, h)
    h = hist(H, q='нет такого слова')
    check(h['total'] == 0 and h['items'] == [] and h['has_more'] is False, 'ничего не нашлось — пустой список')
    h = hist(H, limit='2', offset='4')
    check(len(h['items']) == 2 and h['has_more'] is False and h['total'] == 6, 'последняя страница')
    h = hist(U[9])
    check(h == {'reason': None, 'items': [], 'has_more': False, 'total': 0, 'kinds': {'text': 0, 'image': 0}, 'langs': []}, 'пустая история', h)

    print('== очистка')
    keep, keep2 = ids['Хочу плов'], ids['фото']
    for i in (keep, keep2, ids['Hisobni keltiring!']):
        call('POST', 'like', {'id': i, 'liked': True}, H)
    c, err = call('POST', 'history/clear', {'kind': 'image'}, H)
    check(err is None and c == {'reason': None, 'deleted': 1} and hist(H)['kinds'] == {'text': 5, 'image': 0} and hist(H, liked='true')['total'] == 3,
          'очистили только фото: в истории его нет, в сохранённых осталось', (c, err))
    c, err = call('POST', 'history/clear', {}, H)
    s = hist(H, liked='true')
    check(err is None and c == {'reason': None, 'deleted': 5} and hist(H)['total'] == 0 and s['total'] == 3 and rows(H) == 3,
          'очистили всё: история пуста, сохранённые на месте', (c, s))
    c, _ = call('POST', 'history/clear', {}, H)
    check(c == {'reason': None, 'deleted': 0}, 'ещё раз — нечего удалять', c)
    b, _ = tr('Хочу плов', 'ru', 'uz', H)
    check(b['id'] == keep and b['is_liked'] is True and hist(H)['total'] == 1, 'тот же текст перевели снова — вернулся в историю, лайк цел', b)
    b, _ = image('8a81819bmobhist000001', 'ru', 'uz', H)
    check(b['id'] == keep2 and hist(H)['total'] == 2, 'и фото тоже', b)
    call('POST', 'history/clear', {}, H)
    lk, _ = call('POST', 'like', {'id': ids['Hisobni keltiring!'], 'liked': False}, H)
    check(lk == {'reason': None, 'id': ids['Hisobni keltiring!'], 'is_liked': False} and rows(H) == 2, 'сняли то, чего в истории нет, — удалено совсем', lk)
    tr('Yana bitta', 'uz', 'en', H)
    c, _ = call('POST', 'history/clear', {'liked': True}, H)
    check(c == {'reason': None, 'deleted': 2} and hist(H, liked='true')['total'] == 0 and hist(H)['total'] == 1, 'очистили сохранённые: история не тронута', c)
    c, _ = call('POST', 'history/clear', {}, None)
    check(c == {'reason': 'NO_USER'}, 'без входа — NO_USER')
    check(rows(U[5]) > 0, 'чужая история цела')
    setting('history_keep', '2')
    for i in range(4):
        tr('Matn %d' % i, 'uz', 'en', U[10])
    photo('8a81819bmobkeep000001', U[10])
    image('8a81819bmobkeep000001', 'ru', 'uz', U[10])
    check(rows(U[10]) == 2 and hist(U[10])['kinds'] == {'text': 1, 'image': 1}, 'history_keep: тексты и фото в общем счёте', hist(U[10]))
    setting('history_keep', '50')

    print('== голос')
    for i, (lang, said) in enumerate((('auto', 'ru'), ('auto', 'uz-cyrl'), ('en', 'en'))):
        f = '8a81819bmobvoice%06d' % i
        ms("""insert into project.files (id, category_id, content_type, created_at, extension, name, path, size, state, version, save_mode, created_by)
values ('%s', 8, 'audio/mp4', localtimestamp, 'm4a', 'v.m4a', '%s%s.m4a', 12000, 0, 1, 'SYSTEM_SERVER', '%s');""" % (f, e.VOICE_DIR, f, U[11]))
        b, err = call('POST', 'stt', {'file_id': f, 'lang': lang}, U[11], stt_lang=said)
        check(err is None and b['reason'] is None and b['lang'] == said[:2] and ('language=' + lang) in CALLS[0]['body'], 'stt, lang = %s: сказано на %s' % (lang, b.get('lang')), (b, err))
    for voice, name in (('female', 'nozina'), ('male', 'otabek'), (None, 'otabek'), ('robot', 'otabek')):
        b, err = call('POST', 'tts', {'text': 'Rahmat!', 'lang': 'uz', 'voice': voice}, U[11])
        check(err is None and b['reason'] is None and json.loads(CALLS[0]['body'])['voice'] == name, 'tts, voice = %s — %s' % (voice, name), (b.get('reason'), err))

    fails = e.ns['fails']
    if old_pl:
        print('== прежние стадии с новыми функциями: сервер между 07 и P04')
        e.setup(emu, work, old_pl, db_ms)
        b, err = tr('Muzey qayerda?', 'uz', 'en', U[12])
        check(err is None and b['reason'] is None and b['id'] and b['translated_text'] == '[uz|en] Muzey qayerda?', 'перевод', (b, err))
        c, err = tr('Muzey qayerda?', 'uz', 'en', U[12])
        check(err is None and c['id'] == b['id'] and not CALLS, 'повтор из истории', (c, err))
        b, err = tr('Rahmat!', 'uz', 'ru', U[12])
        check(err is None and b['reason'] is None and b['id'], 'готовая фраза', (b, err))
        h = hist(U[12], limit='5')
        check(len(h['items']) == 2, 'история', h)
        lk, err = call('POST', 'like', {'id': b['id'], 'liked': True}, U[12])
        check(err is None and lk['is_liked'] is True, 'лайк', (lk, err))
        b, err = call('POST', 'tts', {'text': 'Rahmat!', 'lang': 'uz'}, U[12])
        check(err is None and b['reason'] is None, 'озвучка', err)
        ms("""insert into project.files (id, category_id, content_type, created_at, extension, name, path, size, state, version, save_mode, created_by)
values ('8a81819bmobvoiceold01', 8, 'audio/webm', localtimestamp, 'webm', 'v.webm', '%sx.webm', 12000, 0, 1, 'SYSTEM_SERVER', '%s');""" % (e.VOICE_DIR, U[12]))
        b, err = call('POST', 'stt', {'file_id': '8a81819bmobvoiceold01', 'lang': 'uz'}, U[12])
        check(err is None and b['reason'] is None and b['text'], 'распознавание', (b, err))

        fails += e.ns['fails']
    print('== 07 и P04: ' + ('ВСЁ ПРОШЛО' if not fails else 'ОШИБОК: %d' % fails))
    sys.exit(1 if fails else 0)


main()
