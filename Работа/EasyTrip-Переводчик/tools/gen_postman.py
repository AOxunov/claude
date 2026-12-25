"""Генератор коллекции Postman для разработчика мобильного приложения: все эндпоинты переводчика по порядку сценария.

  python -I tools/gen_postman.py Translator-app-easy-trip.postman_collection.json

Токена в коллекции нет: et_token пустой, его вписывает тот, кто запускает. Примеры записи и фото —
Документация/примеры. Очистка истории (последний запрос) выполняется, только если confirm_clear = yes.
"""
import json
import sys

T = '{{base}}/v1/ti/translator/'
FILES = '{{file_base}}/v1/upload/category/'

# Токен могли скопировать с «Bearer», кавычками или переносом строки
PRE = ['const raw = String(pm.variables.get("et_token") || "");',
       'const token = raw.replace(/["\'\\s]/g, "").replace(/^(Authorization:)?(Bearer)?/i, "");',
       'if (token !== raw) { pm.variables.set("et_token", token); }']
HEAD = ['let j = null; try { j = pm.response.json(); } catch (e) { j = null; }',
        'const d = j && j.data ? j.data : (j || {});',
        'const ok = pm.response.code === 200;',
        'pm.test("HTTP 200" + (ok ? "" : ", keldi " + pm.response.code + ": " + (pm.response.code === 401 ? "et_token eskirgan yoki bo‘sh" : (j && (j.message || j.detail)) || "")), () => pm.expect(pm.response.code).to.eql(200));']


def item(name, method, url, desc, tests, body=None, form=None, query=None, auth=True, pre=None):
    full = url + ('?' + '&'.join('%s=%s' % (k, v) for k, v in query) if query else '')
    host, path = url.split('/', 1)
    req = {'method': method, 'header': [], 'description': desc,
           'url': dict({'raw': full, 'host': [host], 'path': path.split('/')},
                       **({'query': [{'key': k, 'value': v} for k, v in query]} if query else {}))}
    if not auth:
        req['auth'] = {'type': 'noauth'}
    if body is not None:
        req['header'] = [{'key': 'Content-Type', 'value': 'application/json'}]
        req['body'] = {'mode': 'raw', 'raw': json.dumps(body, ensure_ascii=False, indent=2), 'options': {'raw': {'language': 'json'}}}
    if form is not None:
        req['body'] = {'mode': 'formdata', 'formdata': form}
    ev = [{'listen': 'test', 'script': {'type': 'text/javascript', 'exec': HEAD + ['if (ok) {'] + ['    ' + t for t in tests] + ['}']}}]
    if pre:
        ev.insert(0, {'listen': 'prerequest', 'script': {'type': 'text/javascript', 'exec': pre}})
    return {'name': name, 'event': ev, 'request': req}


def fine(what):
    return 'pm.test(%s + (d.reason ? ", reason = " + d.reason : ""), () => pm.expect(d.reason).to.eql(null));' % what


ITEMS = [
    item('01 phrases — tillar, iboralar, sozlamalar', 'GET', T + 'phrases', 'Tokensiz. Javobni qurilmada saqlang.',
         ['pm.test("tillar: " + d.langs.length + ", iboralar bo‘limlari: " + d.categories.length, () => pm.expect(d.langs.length > 100).to.eql(true));',
          'pm.test("stt = " + d.stt + ", tts = " + d.tts + ", image = " + d.image, () => pm.expect(typeof d.image).to.eql("boolean"));'], auth=False),
    item('02 translate — Auto Detect', 'POST', T + 'translate', 'source = auto: til o‘zi aniqlanadi. id keyingi so‘rovlarga saqlanadi.',
         [fine('"tarjima: " + d.source + " → " + d.target + ": " + d.translated_text'),
          'pm.collectionVariables.set("tr_id", d.id || "");'],
         {'text': '¿Dónde está la estación de tren?', 'source': 'auto', 'target': 'uz'}),
    item('03 translate — tarixga yozmasdan', 'POST', T + 'translate', '«Tarixni saqlash» o‘chirilgan bo‘lsa: save = false, id = null.',
         [fine('"tarjima: " + d.translated_text'), 'pm.test("tarixga yozilmadi", () => pm.expect(d.id).to.eql(null));'],
         {'text': 'Je ne parle pas ouzbek', 'source': 'fr', 'target': 'uz', 'save': False}),
    item('04 history — tarix', 'GET', T + 'history', 'Filtrlar: kind = text | image, lang, q, liked = true.',
         [fine('"tarixda: " + d.total + ", matn " + d.kinds.text + ", rasm " + d.kinds.image'),
          'pm.test("tillar bo‘yicha: " + d.langs.map((l) => l.code + " " + l.total).join(", "), () => pm.expect(d.items.length > 0).to.eql(true));'],
         query=[('limit', '20'), ('offset', '0')]),
    item('05 like — saqlash', 'POST', T + 'like', 'id — 02-so‘rovdan.',
         [fine('"saqlandi: " + d.is_liked'), 'pm.test("is_liked = true", () => pm.expect(d.is_liked).to.eql(true));'], {'id': '{{tr_id}}', 'liked': True}),
    item('06 like — saqlanganlardan olish', 'POST', T + 'like', '',
         [fine('"olib tashlandi"'), 'pm.test("is_liked = false", () => pm.expect(d.is_liked).to.eql(false));'], {'id': '{{tr_id}}', 'liked': False}),
    item('07 ovoz yozuvini yuklash', 'POST', FILES + 'translator_voice',
         'Body → form-data → file: m4a yozuvni tanlang (namuna: Документация/примеры/voice-uz.m4a). Javob data ichida EMAS.',
         ['pm.test("fayl: " + j.id + ", " + j.size + " bayt", () => pm.expect(!!j.id).to.eql(true));', 'pm.collectionVariables.set("voice_id", j.id || "");'],
         form=[{'key': 'file', 'type': 'file', 'src': 'voice-uz.m4a'}]),
    item('08 stt — nutqni matnga', 'POST', T + 'stt', 'Bitta yozuv bir marta tanib olinadi: qayta yuborilsa — STT_FILE.',
         [fine('"tanildi (" + d.lang + "): " + d.text')], {'file_id': '{{voice_id}}', 'lang': 'auto'}),
    item('09 tts — ayol ovozi', 'POST', T + 'tts', 'audio_base64 — mp3.',
         [fine('"ovoz: " + d.mime + ", base64 " + (d.audio_base64 || "").length')], {'text': 'Xush kelibsiz!', 'lang': 'uz', 'voice': 'female'}),
    item('10 rasmni yuklash', 'POST', FILES + 'translator_image',
         'Body → form-data → file: jpg yoki png, 1 MB gacha (namuna: Документация/примеры/menu-ru.jpg).',
         ['pm.test("fayl: " + j.id + ", " + j.size + " bayt", () => pm.expect(!!j.id).to.eql(true));', 'pm.collectionVariables.set("image_id", j.id || "");'],
         form=[{'key': 'file', 'type': 'file', 'src': 'menu-ru.jpg'}]),
    item('11 image — rasmdan tarjima', 'POST', T + 'image', 'phrases dagi image = false bo‘lsa — IMAGE_OFF.',
         [fine('"qatorlar: " + (d.lines || []).length + ", " + d.source + " → " + d.target'),
          'pm.test("birinchi qator: " + JSON.stringify((d.lines || [])[0]), () => pm.expect((d.lines || []).length > 0).to.eql(true));'],
         {'file_id': '{{image_id}}', 'source': 'auto', 'target': 'uz'}),
    item('12 history/clear — tarixni tozalash (confirm_clear = yes)', 'POST', T + 'history/clear',
         'DIQQAT: hisobingizdagi tarixni o‘chiradi, qaytarib bo‘lmaydi. Faqat confirm_clear = yes bo‘lsa yuboriladi.',
         [fine('"o‘chirildi: " + d.deleted')], {'liked': False},
         pre=['if (pm.variables.get("confirm_clear") !== "yes") { pm.execution.skipRequest(); }']),
]

COLLECTION = {
    'info': {'name': 'easy-trip — tarjimon, mobil ilova',
             'description': 'Tarjimon API si, ssenariy tartibida.\n\n1. Variables: et_token ga o‘z tokeningizni yozing (ilova yuborayotgan Bearer token). Uni hech kimga yubormang.\n'
                            '2. 07 va 10 da faylni tanlang.\n3. Run. 12-so‘rov faqat confirm_clear = yes bo‘lsa ishlaydi.\n\nHujjat — «Easy-trip таржимон — мобил илова учун API».',
             'schema': 'https://schema.getpostman.com/json/collection/v2.1.0/collection.json'},
    'auth': {'type': 'bearer', 'bearer': [{'key': 'token', 'value': '{{et_token}}', 'type': 'string'}]},
    'event': [{'listen': 'prerequest', 'script': {'type': 'text/javascript', 'exec': PRE}}],
    'variable': [{'key': 'base', 'value': 'https://easy-trip.com/endpoint/api'}, {'key': 'file_base', 'value': 'https://easy-trip.com/file/api'},
                 {'key': 'et_token', 'value': ''}, {'key': 'confirm_clear', 'value': ''},
                 {'key': 'tr_id', 'value': ''}, {'key': 'voice_id', 'value': ''}, {'key': 'image_id', 'value': ''}],
    'item': ITEMS,
}

with open(sys.argv[1], 'w', encoding='utf-8', newline='\n') as f:
    json.dump(COLLECTION, f, ensure_ascii=False, indent=2)
    f.write('\n')
print('written', sys.argv[1], 'requests', len(ITEMS))
