"""Сценарий P01–P03 на локальных копиях: стадии переводчика через эмулятор бонусных карт (emu.py), с
поддельными MyMemory, rs-voice и OCR.space вместо http платформы. Всё, что добавили 07 и P04, — emu_mob.py.

  python -I emu_tr.py <emu.py> <папка для временных файлов> [база platon] [база microservice]
  python -I emu_tr.py <emu.py> <папка> [база platon] [база microservice] --live

Базы по умолчанию — pl_tr (platon с P01–P04) и ms_tr (microservice с 01, 02, 04–07). Копии
одноразовые: сценарий пишет в microservice историю, счётчики, сбои и файлы-записи.

Модуль годится и для импорта: setup() + call() — так стенд компонента (components/serve.py) ходит в
те же стадии на тех же базах.

http в JS-стадиях подменён (FAKE ниже): MyMemory и rs-voice отвечают по сценарию — как положено,
квота, пустота (так платформа отдаёт 4xx), исключение. platform = template изображает RestTemplate
с адресом-строкой: он сам кодирует адрес и превращает наш %XX в %25XX. tts — во что платформа
превратила mp3 от rs-voice: на сервере это не проверено, поэтому изображаем все варианты.
--live — в конце один перевод настоящими MyMemory и rs-voice через curl (ключ rs-voice — из
переменной RSV_KEY, в файлы не пишется).
"""
import base64
import json
import os
import subprocess
import sys
import time

KEY = 'test-key'
FAKE = {}             # поведение поддельных сервисов на один вызов эндпоинта
CALLS = []            # запросы JS-стадий наружу за этот вызов
ns = {'__name__': 'emu'}
eps = {}
cfg = {'work': ''}
psql = emu_call = check = None
StageError = Exception

FAKE_HTTP = r"""
const calls = [];
// Коды, которые настоящий MyMemory не принимает (проверено 24.12.2026)
const MM_BAD = new Set(['gom', 'jv', 'kaa', 'kri', 'xx']);
const mmLang = c => /^[a-z]{2,3}(-[a-z]{2,8})?$/.test(c) && !MM_BAD.has(c);
const cp = require('child_process');
const fs = require('fs');

// RestTemplate с адресом-строкой: в каждом параметре кодирует всё, что там не разрешено, и %
// тоже — уже закодированное кодируется второй раз. + и , разрешены и уходят как есть.
function templateEncode(url) {
  if (/[{}]/.test(url)) throw new Error('Not enough variables available to expand');
  const i = url.indexOf('?');
  if (i < 0) return url;
  const enc = s => Array.from(Buffer.from(s, 'utf8')).map(b => {
    const c = String.fromCharCode(b);
    return b < 128 && /[A-Za-z0-9\-._~!$'()*+,;:@\/?]/.test(c) ? c : '%' + b.toString(16).toUpperCase().padStart(2, '0');
  }).join('');
  return url.slice(0, i) + '?' + url.slice(i + 1).split('&').map(kv => {
    const j = kv.indexOf('=');
    return j < 0 ? enc(kv) : enc(kv.slice(0, j)) + '=' + enc(kv.slice(j + 1));
  }).join('&');
}

// Разбор запроса так, как PHP-сервер MyMemory: + — пробел, %XX — байт
function parseQuery(s) {
  const out = {};
  const i = s.indexOf('?');
  for (const kv of s.slice(i + 1).split('&')) {
    if (!kv) continue;
    const j = kv.indexOf('=');
    const dec = x => decodeURIComponent(x.replace(/\+/g, ' '));
    out[dec(j < 0 ? kv : kv.slice(0, j))] = dec(j < 0 ? '' : kv.slice(j + 1));
  }
  return out;
}

function mymemory(wire) {
  const b = FAKE.mymemory || 'ok';
  if (b === 'null') return null;
  if (b === 'throw') throw new Error('I/O error on GET request: Read timed out');
  if (b === 'quota') return {responseData: {translatedText: 'MYMEMORY WARNING: YOU USED ALL AVAILABLE FREE TRANSLATIONS FOR TODAY. NEXT AVAILABLE IN 10 HOURS', match: 0},
                             quotaFinished: true, responseStatus: 429, responseDetails: 'MYMEMORY WARNING: YOU USED ALL AVAILABLE FREE TRANSLATIONS FOR TODAY.'};
  const qs = parseQuery(wire);
  let lp = (qs.langpair || '').toLowerCase();
  const auto = lp.startsWith('autodetect|');
  const detected = auto ? FAKE.detect || 'en' : undefined;
  if (auto) lp = lp.replace('autodetect', detected.toLowerCase());
  // Проверено вживую 25.12.2026: один язык с обеих сторон — отказ, в том числе после автоопределения
  if (lp.split('|')[0] === lp.split('|')[1]) {
    const msg = 'PLEASE SELECT TWO DISTINCT LANGUAGES';
    return {responseData: {translatedText: msg, match: null}, quotaFinished: false, responseStatus: '403', responseDetails: msg};
  }
  if (!auto && (lp.split('|').length !== 2 || !lp.split('|').every(mmLang))) {
    const msg = "'" + lp.toUpperCase() + "' IS AN INVALID TARGET LANGUAGE . EXAMPLE: LANGPAIR=EN|IT USING 2 LETTER ISO OR RFC3066 LIKE ZH-CN.";
    return {responseData: {translatedText: msg, match: 0}, quotaFinished: false, responseStatus: '403', responseDetails: msg};
  }
  // Узбекскую кириллицу MyMemory не переводит: 200 и пустой перевод (проверено вживую 24.12.2026)
  if (lp.startsWith('uz|') && /[а-яўқғҳ]/i.test(qs.q)) {
    return {responseData: {translatedText: null, match: null}, quotaFinished: false, responseStatus: 200, responseDetails: '', matches: []};
  }
  // Перенос строки возвращается сущностью и с пробелом после неё (проверено вживую 25.12.2026)
  let t = qs.q.split('\n').map(s => '[' + lp + '] ' + s).join(b === 'glue' ? ' ' : '&#10; ');
  if (b === 'entities') t = t.replace(/'/g, '&#39;').replace(/"/g, '&quot;');
  const mt = {id: 0, segment: qs.q, translation: t, quality: 70, 'created-by': 'MT!', match: 0.85};
  const tm = (text, match) => ({id: '7', segment: 'What is the bank?', translation: text, quality: '74', 'created-by': 'MateCat', match});
  const ans = (text, match, matches) => ({responseData: {translatedText: text, match, detectedLanguage: detected}, quotaFinished: false, responseStatus: 200,
                                          responseDetails: '', matches});
  // fragment — память предлагает обрывок чужой фразы, машинный перевод рядом; exact — точное совпадение
  // без машинного; far — ни того ни другого; empty — перевода нет вовсе
  if (b === 'fragment') return ans('Poker maquina', 0.87, [tm('Poker maquina', 0.87), tm('Kje je', 0.86), mt]);
  if (b === 'exact') return ans('Aniq tarjima', 1, [tm('Aniq tarjima', 1)]);
  if (b === 'far') return ans('Kje je', 0.86, [tm('Kje je', 0.86)]);
  if (b === 'empty') return ans(null, null, []);
  const r = ans(t, 0.85, [mt]);
  return b === 'string' ? JSON.stringify(r) : r;
}

function rsTranslate(body, h) {
  const b = FAKE.rsvoice || 'ok';
  if (h['Authorization'] !== 'Bearer ' + FAKE.key) return null;
  if (b === 'null') return null;
  if (b === 'error') return {error: {code: 'limit_exceeded', message: 'Oylik limit tugadi'}};
  const j = JSON.parse(body);
  const t = s => '<rs ' + j.source + '>' + j.target + '> ' + s;
  if (j.texts) return {translations: j.texts.map(t), source: j.source, target: j.target};
  return {translation: t(j.text), source: j.source, target: j.target};
}

function rsStt(body, h) {
  const b = FAKE.stt || 'ok';
  if (h['Content-Type'] !== 'application/x-www-form-urlencoded')
    return {error: {code: 'invalid_request', message: 'file yoki audio_url yuborilishi kerak'}};
  if (h['Authorization'] !== 'Bearer ' + FAKE.key) return null;
  const f = parseQuery('?' + body);
  if (!f.audio_url) return {error: {code: 'invalid_request', message: 'file yoki audio_url yuborilishi kerak'}};
  if (b === 'null') return null;
  if (b === 'throw') throw new Error('I/O error on POST request: Connection reset');
  if (b === 'processing') return {job_id: 'job_9', status: 'processing'};
  const lang = f.language === 'auto' ? FAKE.stt_lang || 'uz' : f.language;
  if (b === 'empty') return {job_id: 'job_8', status: 'completed', duration: 1.5, language: lang, text: '', segments: []};
  return {job_id: 'job_7', status: 'completed', duration: 3.2, language: lang,
          text: 'Registon maydoniga qanday borsam bo\u2018ladi?', segments: []};
}

// Озвучка: rs-voice отвечает самим файлом. Что увидит стадия, зависит от платформы
function rsTts(body, h, cb) {
  const b = FAKE.tts || 'latin1';
  const bytes = Buffer.from(FAKE.tts_b64, 'base64');
  const refuse = (code, name) => { if (b !== 'silent') cb(JSON.stringify({error: {code: name, message: 'x'}}), code); return null; };
  if (/[^ -~]/.test(body)) throw new Error('в теле запроса не только ASCII');
  if (h['Authorization'] !== 'Bearer ' + FAKE.key) return refuse(401, 'invalid_key');
  // исключение RestTemplate, который не умеет audio/mpeg: тело лежит внутри, байты Java — со знаком
  const unknown = Object.assign(new Error('no suitable HttpMessageConverter for content type [audio/mpeg]'),
                                {getResponseBody: () => Array.from(bytes, x => x > 127 ? x - 256 : x)});
  switch (b) {
    case 'latin1': return bytes.toString('latin1');           // символ — байт
    case 'utf8': return bytes.toString('utf8');               // двоичное прочли как UTF-8: испорчено
    case 'bytes': return Array.from(bytes, x => x > 127 ? x - 256 : x);
    case 'thrown': throw unknown;
    case 'callback': cb(unknown, 200); return null;
    case 'silent': return null;
    case 'limit': return refuse(403, 'limit_exceeded');
    case 'throw': throw new Error('I/O error on POST request: Read timed out');
    case 'error': return {error: {code: 502, message: 'rs-voice: Bad Gateway'}};
    case 'json': return {mime: 'audio/mpeg', audio_base64: FAKE.tts_b64};
    case 'json_string': return JSON.stringify({audio_base64: FAKE.tts_b64});
    case 'url': return {audio_url: 'https://rs-voice.uz/a/1.mp3'};
  }
  throw new Error('нет такого варианта tts: ' + b);
}

// OCR.space: слова с координатами, строки из слов. FAKE.ocr — строки фото или вид отказа
function ocrSpace(body, h) {
  const b = FAKE.ocr || ['МЕНЮ', 'Плов по-бухарски ........ 45 000', '•...•', 'Зелёный чай'];
  const f = parseQuery('?' + body);
  if (h['Content-Type'] !== 'application/x-www-form-urlencoded' || !/^https:\/\/easy-trip\.com\/file\//.test(f.url || '')
      || !/^(JPG|PNG)$/.test(f.filetype) || f.isOverlayRequired !== 'true') throw new Error('не тот запрос к OCR.space: ' + body);
  if (h['apikey'] !== FAKE.ocr_key) return null;                       // 403 платформа отдаёт пустым
  if (b === 'throw') throw new Error('I/O error on POST request: Read timed out');
  if (b === 'busy') return {error: 'E584: Rate limit reached'};
  if (b === 'error' || (b === 'error3' && f.OCREngine === '3'))
    return {OCRExitCode: 3, IsErroredOnProcessing: true, ErrorMessage: ['Unable to recognize the file type'], ParsedResults: null};
  const list = Array.isArray(b) ? b : ['МЕНЮ'];
  const Lines = list.map((s, i) => ({LineText: s, MinTop: 100 + i * 50, MaxHeight: 40,
    Words: s.split(' ').map((w, k) => ({WordText: w, Left: 40.4 + k * 100, Top: 100 + i * 50 + k * 2, Width: 90, Height: 30}))}));
  const r = {OCRExitCode: 1, IsErroredOnProcessing: false, ErrorMessage: null, ParsedResults: [{FileParseExitCode: 1, TextOrientation: '0',
    ParsedText: list.join('\r\n'), TextOverlay: FAKE.ocr_plain ? {Lines: []} : {Lines}}]};
  return FAKE.ocr_string ? JSON.stringify(r) : r;
}

function curl(argv, enc) {
  const out = cp.execFileSync('curl', ['-s', '-m', '60'].concat(argv), {encoding: enc || 'utf8', maxBuffer: 1e7});
  try { return JSON.parse(out); } catch (e) { return out; }
}
function hdr(h) { return [].concat(...Object.keys(h || {}).map(k => ['-H', k + ': ' + h[k]])); }
function live(url) {
  return FAKE.live === true || (FAKE.live_hosts || []).some(h => url.indexOf('https://' + h + '/') === 0);
}

const http = {
  get(url, h) {
    if (live(url)) { calls.push({m: 'GET', url}); return curl([url].concat(hdr(h))); }
    const wire = FAKE.platform === 'template' ? templateEncode(url) : url;
    calls.push({m: 'GET', url: wire, headers: h});
    if (wire.startsWith('https://api.mymemory.translated.net/get?')) return mymemory(wire);
    if (url === 'https://rs-voice.uz/v1/tts/voices')
      return h['Authorization'] === 'Bearer ' + FAKE.key ? {data: [{id: 'otabek'}]} : null;
    throw new Error('неожиданный GET ' + url);
  },
  post(url, body, h, cb) {
    if (live(url)) {
      const f = FAKE.work + '/emu_tr_body.txt';
      fs.writeFileSync(f, body, 'utf8');
      calls.push({m: 'POST', url});
      return curl(['-X', 'POST', url, '--data-binary', '@' + f].concat(hdr(h)), /\/tts$/.test(url) ? 'latin1' : 'utf8');
    }
    calls.push({m: 'POST', url, body, headers: h});
    if (url === 'https://rs-voice.uz/v1/translate') return rsTranslate(body, h);
    if (url === 'https://rs-voice.uz/v1/stt/transcribe') return rsStt(body, h);
    if (url === 'https://api.ocr.space/parse/image') return ocrSpace(body, h);
    if (url === 'https://rs-voice.uz/v1/tts' || url === 'https://tts.example.workers.dev') return rsTts(body, h, cb);
    throw new Error('неожиданный POST ' + url);
  }
};
"""


def run_node(code, vars_):
    """Как run_node в emu.py, плюс поддельный http и журнал вызовов. JSON из SQL-стадии платформа
    отдаёт в JS обёрткой {type, value: строка} — здесь так же (emu.py хранит его разобранным)."""
    vars_ = {k: {'type': 'jsonb', 'value': json.dumps(v, ensure_ascii=False)} if k in FAKE.get('jsonb', ()) else v
             for k, v in vars_.items()}
    path = os.path.join(cfg['work'], 'emu_tr_js.js')
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('const FAKE = %s;\n' % json.dumps(FAKE, ensure_ascii=False))
        f.write(FAKE_HTTP)
        f.write('const variables = %s;\n' % json.dumps(vars_, ensure_ascii=False))
        f.write('const throws = {responseException: (c, m) => { const e = new Error(m); e.http = c; throw e; }};\n')
        f.write('let out;\ntry { const r = (function () {\n%s\n})(); out = {result: r === undefined ? null : r}; }\n' % code)
        f.write('catch (e) { out = {__error: (e.http ? e.http + ": " : "") + e.message}; }\n')
        f.write('out.calls = calls;\nprocess.stdout.write(JSON.stringify(out));\n')
    r = subprocess.run([ns['NODE'], path], capture_output=True)
    if r.returncode != 0:
        raise StageError('Node: ' + r.stderr.decode('utf-8', 'replace').strip()[-400:])
    v = json.loads(r.stdout.decode('utf-8'))
    CALLS.extend(v['calls'])
    if '__error' in v:
        raise StageError(v['__error'])
    return v['result']


def setup(emu_path, work, db_pl='pl_tr', db_ms='ms_tr'):
    """emu.py бонусных карт с подменой run_node и баз; эндпоинты P01 — из platon."""
    global psql, emu_call, check, StageError
    cfg['work'] = work
    src = open(emu_path, encoding='utf-8').read()
    src = src[:src.rindex('\nmain()')]
    saved = sys.argv
    sys.argv = ['emu', work]
    try:
        exec(compile(src, 'emu.py', 'exec'), ns)
    finally:
        sys.argv = saved
    orig = ns['psql']
    ns['psql'] = lambda db, sql: orig({'platon': db_pl, 'microservice': db_ms}[db], sql)
    ns['run_node'] = run_node
    psql, emu_call, check, StageError = ns['psql'], ns['call'], ns['check'], ns['StageError']
    rows = psql('platon', """
select json_agg(json_build_object(
        'method', e.method, 'path', e.path, 'auth', e.auth_handler, 'tx', e.has_transaction,
        'cache', e.result_cached_seconds,
        'stages', (select json_agg(json_build_object('sort', s.sort_order, 'alias', s.alias, 'handler', s.handler,
                                                     'attributes', s.attributes, 'cond', s.access_condition,
                                                     'state', s.state, 'ser', s.serialize_result)
                                   order by s.sort_order)
                   from api_stages s where s.endpoint_id = e.id)))
from api_endpoints e
where e.state = 1 and e.path like 'v1/ti/translator/%';
""").strip()
    eps.clear()
    eps.update({(x['method'], x['path']): x for x in json.loads(rows or '[]')})

T1 = '00000000-0000-4000-8000-00000000e001'
T2 = '00000000-0000-4000-8000-00000000e002'
T3 = '00000000-0000-4000-8000-00000000e003'
T4 = '00000000-0000-4000-8000-00000000e004'
A = 'v1/ti/translator/'
# «mp3»: заголовок ID3 и все значения байтов — длина не кратна трём, чтобы проверить конец base64
MP3 = base64.b64encode(b'ID3' + bytes([4, 0, 0, 0, 0, 0, 35]) + bytes(range(256)) * 5 + b'\xff\xfb\x90').decode('ascii')
VOICE_DIR = '/srv/platon/backend/resource/media/images/translator_voice/'


def call(method, path, params=None, user=None, **fake):
    FAKE.clear()
    FAKE.update({'key': KEY, 'platform': 'asis', 'work': cfg['work'].replace('\\', '/'), 'tts_b64': MP3})
    FAKE.update(fake)
    FAKE['jsonb'] = [s['alias'] for s in eps.get((method, path), {}).get('stages', [])
                     if s['attributes'].get('sql_result_type') == 'object']
    del CALLS[:]
    body, log, err = emu_call(eps, method, path, params, {'id': user, 'username': 'emu'} if user else {})
    return body, err


def tr(text, source='uz', target='en', user=T1, **fake):
    return call('POST', A + 'translate', {'text': text, 'source': source, 'target': target}, user, **fake)


def ms(sql):
    return psql('microservice', sql).strip()


def setting(code, value):
    ms("update project.ti_translator_settings set value = %s where code = '%s';"
       % ('null' if value is None else "'%s'" % value, code))


def fresh_minute():
    """Лимит считается по минутам базы: у конца минуты ждём следующую, иначе запросы попадут в разные."""
    left = 60 - float(ms('select extract(second from now());'))
    if left < 12:
        time.sleep(left + 0.2)


def errors_since(mark):
    return ms("select coalesce(string_agg(provider, ',' order by id), '') from project.ti_translator_errors where id > %d;" % mark)


def last_error_id():
    return int(ms('select coalesce(max(id), 0) from project.ti_translator_errors;'))


# Хранилище на сервере создаёт загрузку с state = 0 (в 1 файл переводит платформа позже)
def voice_file(fid, user, ext='webm', size=48000, path=None, state=0):
    ms("""insert into project.files (id, category_id, content_type, created_at, extension, name, path, size, state,
                                  version, save_mode, created_by)
values ('%s', 8, 'audio/webm', localtimestamp, '%s', 'voice.%s', '%s', %d, %d, 1, 'SYSTEM_SERVER', '%s');"""
       % (fid, ext, ext, path or (VOICE_DIR + fid + '.' + ext), size, state, user))


def clean(files, users):
    """Следы прошлого прогона: свои файлы и свои пользователи. Остальное в копии не трогаем."""
    ms("delete from project.ti_translator_stt_log where file_id like '%s%%';" % files)
    ms("delete from project.files where id like '%s%%';" % files)
    for t in ('history', 'usage'):
        ms("delete from project.ti_translator_%s where user_id::text like '%s%%';" % (t, users))


def scenario(live):
    clean('8a81819bemu', '00000000-0000-4000-8000-00000000e00')
    print('эндпоинтов из platon:', len(eps), ' стадий:', sum(len(x['stages']) for x in eps.values()))
    expect = {('GET', A + 'phrases'): (None, 2, 300), ('POST', A + 'translate'): ('bearer', 4, 0),
              ('GET', A + 'history'): ('bearer', 2, 0), ('POST', A + 'like'): ('bearer', 2, 0),
              ('POST', A + 'stt'): ('bearer', 4, 0), ('POST', A + 'tts'): ('bearer', 5, 0),
              ('POST', A + 'image'): ('bearer', 6, 0), ('POST', A + 'history/clear'): ('bearer', 2, 0)}
    got = {k: (v['auth'], len(v['stages']), v['cache']) for k, v in eps.items()}
    check(got == expect, 'P01, P03 и P04: 8 эндпоинтов, phrases открыт и с кэшем 300 с, остальные bearer', got)
    check(not any(eps[('POST', A + x)]['tx'] for x in ('translate', 'stt', 'tts')) and eps[('POST', A + 'like')]['tx'] is True,
          'транзакция: translate, stt и tts — нет (счётчик лимита не откатится), like — да')

    check(ms("select value from project.ti_translator_settings where code = 'mymemory_query';") == 'raw',
          '04: mymemory_query = raw (на сервере платформа кодирует адрес сама)')
    setting('mymemory_query', 'auto')
    setting('rsvoice_api_key', KEY)
    setting('mymemory_email', 'emu@example.com')

    print('== фразы')
    b, err = call('GET', A + 'phrases')
    cats = (b or {}).get('categories', [])
    check(err is None and b['max_text_length'] == 500
          and b['voice_max_bytes'] == 1048576 and b['stt'] is True and b['tts'] is True
          and [c['code'] for c in cats] == ['greeting', 'restaurant', 'taxi', 'hotel', 'shopping', 'sights', 'emergency'],
          'phrases: 500 символов, запись до 1 МБ, микрофон и серверная озвучка есть, 7 разделов', (b, err))
    langs = (b or {}).get('langs', [])
    codes = [x['code'] for x in langs]
    check(len(codes) == 133 and len(set(codes)) == 133 and codes[:4] == ['uz', 'ru', 'en', 'tr'],
          'phrases: 133 языка без повторов, популярные первыми', (len(codes), codes[:6]))
    check(all(set(x) == {'code', 'name', 'names', 'stt', 'tts', 'popular'} and x['name']
              and set(x['names']) == {'uz', 'la', 'ru', 'en'} and all(x['names'].values()) for x in langs),
          'у каждого языка самоназвание и названия uz/la/ru/en')
    pop = [x['popular'] for x in langs]
    check(pop.count(True) == 19 and pop == sorted(pop, reverse=True) and codes[19:] == sorted(codes[19:]),
          '19 популярных, дальше остальные по коду')
    check({x['code'] for x in langs if x['stt']} == {'uz', 'ru', 'en', 'fr', 'es', 'it'}, 'голосовой ввод: uz, ru, en, fr, es, it')
    check({x['code'] for x in langs if x['tts']} == {'uz', 'ru', 'en', 'de', 'es', 'it', 'fr', 'zh'},
          '06: голос rs-voice есть на uz, ru, en, de, es, it, fr, zh')
    full = set(cats[0]['phrases'][0]['texts']) if cats else set()
    check(sum(len(c['phrases']) for c in cats) == 53 and len(full) == 27 and full <= set(codes)
          and {'uz', 'ru', 'en'} | set(codes[:19]) <= full
          and all(set(p['texts']) == full and all(p['texts'].values()) for c in cats for p in c['phrases'])
          and all(set(c['names']) == {'uz', 'la', 'ru', 'en'} for c in cats),
          'phrases: 53 фразы на 27 языках, среди них все популярные; у разделов подписи uz/la/ru/en', (len(full), full))
    hello = cats[0]['phrases'][0] if cats else {'texts': {}}
    check(hello.get('code') == 'greeting.hello' and {k: hello['texts'].get(k) for k in ('uz', 'ru', 'en', 'tr', 'ko')}
          == {'uz': 'Assalomu alaykum!', 'ru': 'Здравствуйте!', 'en': 'Hello!', 'tr': 'Merhaba!', 'ko': '안녕하세요!'},
          'первая фраза — Assalomu alaykum!', hello)
    ms("update project.ti_translator_languages set state = 0 where code = 'af';")
    b, err = call('GET', A + 'phrases')
    check(err is None and 'af' not in [x['code'] for x in b['langs']], 'скрытый язык (state = 0) не отдаётся')
    b, err = tr('Hallo', 'af', 'en')
    check(err is None and b == {'reason': 'BAD_LANG'} and not CALLS, 'и не переводится — BAD_LANG', b)
    ms("update project.ti_translator_languages set state = 1 where code = 'af';")
    ms("update project.ti_translator_phrases set state = 0 where category_code = 'sights';")
    b, err = call('GET', A + 'phrases')
    check(err is None and 'sights' not in [c['code'] for c in b['categories']], 'раздел без живых фраз не отдаётся')
    ms("update project.ti_translator_phrases set state = 1 where category_code = 'sights';")

    print('== перевод: отказы до внешних сервисов')
    for params, reason, label in (
            ({'text': 'Salom', 'source': 'uz', 'target': 'en'}, 'NO_USER', 'без пользователя'),):
        b, err = call('POST', A + 'translate', params, None)
        check(err is None and b == {'reason': reason} and not CALLS, 'translate %s — %s, наружу не ходили' % (label, reason), (b, err, CALLS))
    for text, s, t, reason, label in (
            ('', 'uz', 'en', 'EMPTY', 'пустой текст'),
            ('  \n\t ', 'uz', 'en', 'EMPTY', 'одни пробелы'),
            ('Salom', 'xx', 'en', 'BAD_LANG', 'такого языка нет'),
            ('Salom', 'uz', 'kaa', 'BAD_LANG', 'каракалпакского нет в списке: MyMemory его не знает'),
            ('Salom', 'uz', None, 'BAD_LANG', 'нет target'),
            ('Salom', 'xx', 'xx', 'BAD_LANG', 'один и тот же неизвестный язык'),
            ('Salom', 'en', 'EN', 'SAME_LANG', 'один язык (регистр не важен)'),
            ('a' * 501, 'uz', 'en', 'TOO_LONG', '501 символ')):
        b, err = tr(text, s, t)
        check(err is None and b == {'reason': reason} and not CALLS, 'translate, %s — %s' % (label, reason), (b, err, CALLS))
    b, err = tr('a' * 500)
    check(err is None and b['reason'] is None and len(b['source_text']) == 500, 'ровно 500 символов — переводится', (err, b and b['reason']))

    print('== перевод MyMemory')
    mark = last_error_id()
    b, err = tr('  Registon maydoniga qanday borsam bo‘ladi?\r\n', 'uz', 'en')
    check(err is None and b['reason'] is None and b['provider'] == 'mymemory' and b['is_liked'] is False
          and b['source_text'] == 'Registon maydoniga qanday borsam bo‘ladi?'
          and b['translated_text'] == '[uz|en] Registon maydoniga qanday borsam bo‘ladi?',
          'translate uz→en: MyMemory, текст без пробелов по краям', (b, err))
    first_id = b and b['id']
    url = CALLS[0]['url'] if CALLS else ''
    check(len(CALLS) == 1 and url.startswith('https://api.mymemory.translated.net/get?q=Registon%20maydoniga')
          and '&langpair=uz%7Cen&de=emu%40example.com' in url, 'один GET к MyMemory: текст закодирован, почта в de', CALLS)
    check(errors_since(mark) == '', 'сбоев не записано')

    b, err = tr('Registon maydoniga qanday borsam bo‘ladi?', 'uz', 'en')
    check(err is None and b['id'] == first_id and b['provider'] == 'mymemory' and not CALLS,
          'тот же текст ещё раз — из истории, наружу не ходили, та же строка', (b, err, CALLS))
    b, err = tr('Registon maydoniga qanday borsam bo‘ladi?', 'uz', 'ru')
    check(err is None and b['id'] != first_id and b['translated_text'].startswith('[uz|ru]') and len(CALLS) == 1,
          'тот же текст на другой язык — новый перевод', (b, err))

    print('== любые пары языков')
    for s_, t_, text in (('tr', 'uz', 'Banka nerede?'), ('uz', 'ja', 'Bank qayerda?'), ('ko', 'ru', '은행이 어디에 있어요?'),
                         ('ar', 'zh-tw', 'أين البنك؟'), ('ka', 'haw', 'სად არის ბანკი?')):
        b, err = tr(text, s_, t_, T2)
        check(err is None and b['reason'] is None and b['provider'] == 'mymemory' and b['source'] == s_ and b['target'] == t_
              and b['translated_text'] == '[%s|%s] %s' % (s_, t_, text), '%s → %s переводится и ложится в историю' % (s_, t_), (b, err))
    b, err = tr('Bank qayerda?', 'UZ', 'ZH-TW', T2)
    check(err is None and b['target'] == 'zh-tw', 'регистр кода языка не важен', b)

    print('== узбекская кириллица')
    cyr = 'Ўзбекистонда ҳаёт! Етти поезд, «Ғиждувон» ва цирк: милиция, концерт'
    lat = 'O‘zbekistonda hayot! Yetti poyezd, «G‘ijduvon» va sirk: militsiya, konsert'
    b, err = tr(cyr, 'uz', 'ja', T2)
    check(err is None and b['translated_text'] == '[uz|ja] ' + lat and b['provider'] == 'mymemory' and b['source_text'] == cyr,
          'переводчику ушла латиница, в истории — кириллица, как ввели', (b, err))
    b, err = tr(cyr, 'uz', 'ja', T2)
    check(err is None and not CALLS and b['source_text'] == cyr, 'тот же текст ещё раз — из истории', (b, CALLS))
    b, err = tr('Бозор қачон очилади?', 'uz', 'ru', T2, mymemory='quota')
    check(err is None and b['translated_text'] == '<rs uz>ru> Bozor qachon ochiladi?', 'rs-voice тоже получает латиницу', b)
    b, err = tr('Где цирк?', 'ru', 'uz', T2)
    check(err is None and b['translated_text'] == '[ru|uz] Где цирк?', 'другие языки на кириллице не трогаем', b)

    print('== что брать из ответа MyMemory')
    mark = last_error_id()
    b, err = tr('Where is the bank?', 'en', 'pt', T2, mymemory='fragment')
    check(err is None and b['translated_text'] == '[en|pt] Where is the bank?' and b['provider'] == 'mymemory',
          'память предлагает обрывок чужой фразы — берём машинный перевод', b)
    b, err = tr('Bank', 'en', 'sr', T2, mymemory='exact')
    check(err is None and b['translated_text'] == 'Aniq tarjima', 'точное совпадение без машинного перевода — берём его', b)
    check(errors_since(mark) == '', 'сбоев не записано')
    b, err = tr('Where is the shop?', 'en', 'de', T2, mymemory='far')
    check(err is None and b['provider'] == 'rsvoice' and b['translated_text'] == '<rs en>de> Where is the shop?'
          and errors_since(mark) == 'mymemory', 'нет ни машинного, ни точного — переводит rs-voice', b)
    b, err = tr('Where is the school?', 'en', 'de', T2, mymemory='empty')
    check(err is None and b['provider'] == 'rsvoice', 'пустой перевод — тоже rs-voice', b)
    mark = last_error_id()
    b, err = tr('Where is the shop?', 'en', 'sl', T2, mymemory='far')
    check(err is None and b == {'reason': 'FAILED'} and not [c for c in CALLS if c['m'] == 'POST'] and errors_since(mark) == 'mymemory',
          'словенского rs-voice не знает: его не зовём, ответ FAILED, сбой один', (b, CALLS))
    setting('providers', 'rsvoice')
    b, err = tr('Where is the market?', 'en', 'ka', T2)
    check(err is None and b == {'reason': 'FAILED'} and not CALLS, 'providers = rsvoice, а пару он не знает — FAILED без запросов', (b, CALLS))
    b, err = tr('Where is the market?', 'en', 'kk', T2)
    check(err is None and b['provider'] == 'rsvoice', 'казахский rs-voice знает — переводит', b)
    setting('providers', 'rsvoice, mymemory')
    b, err = tr('Where is the square?', 'en', 'ka', T2)
    check(err is None and b['provider'] == 'mymemory' and len(CALLS) == 1, 'очередь «rsvoice, mymemory» с пробелом: грузинский — сразу MyMemory', b)
    setting('providers', 'mymemory,rsvoice')
    ms("delete from project.ti_translator_history where user_id = '%s';" % T2)

    print('== черновик: дописывание фразы не плодит строк')
    n0 = ms("select count(*) from project.ti_translator_history where user_id = '%s';" % T2)
    b1, _ = tr('Rahmat', 'uz', 'ru', T2)
    b2, _ = tr('Rahmat, juda', 'uz', 'ru', T2)
    b3, _ = tr('Rahmat, juda mazali!', 'uz', 'ru', T2)
    b4, _ = tr('Rahmat, juda', 'uz', 'ru', T2)
    n1 = ms("select count(*) from project.ti_translator_history where user_id = '%s';" % T2)
    check(b1['id'] == b2['id'] == b3['id'] == b4['id'] and n0 == '0' and n1 == '1'
          and b3['source_text'] == 'Rahmat, juda mazali!' and b4['source_text'] == 'Rahmat, juda',
          'Rahmat → Rahmat, juda → …mazali! → стёрли хвост: одна строка-черновик', (b1, b4, n1))
    b5, _ = tr('Xayr', 'uz', 'ru', T2)
    check(b5['id'] != b1['id'], 'другой текст — новая строка')
    ms("update project.ti_translator_history set updated_at = now() - interval '3 minutes' where id = '%s';" % b5['id'])
    b6, _ = tr('Xayr, do‘stim', 'uz', 'ru', T2)
    check(b6['id'] != b5['id'], 'продолжение через 3 минуты — уже новая строка')
    b7, _ = tr('Xayr, do‘stim!', 'uz', 'en', T2)
    check(b7['id'] != b6['id'], 'продолжение другой парой языков — новая строка')

    print('== ответы MyMemory')
    b, err = tr('Men yo‘l so‘ramoqchiman', 'uz', 'en', T2, mymemory='entities')
    check(err is None and b['translated_text'] == "[uz|en] Men yo‘l so‘ramoqchiman" and b['provider'] == 'mymemory',
          'сущности &#39; &quot; — разбираются (здесь их нет — текст тот же)', b)
    b, err = tr("Bu 'osh' emas, \"palov\"", 'uz', 'en', T2, mymemory='entities')
    check(err is None and b['translated_text'] == "[uz|en] Bu 'osh' emas, \"palov\"", "&#39; и &quot; → ' и \"", b)
    b, err = tr('Choy bering', 'uz', 'en', T2, mymemory='string')
    check(err is None and b['provider'] == 'mymemory' and b['translated_text'] == '[uz|en] Choy bering',
          'http.get отдал строку, а не объект — разбирается', (b, err))

    print('== запасной rs-voice')
    for behaviour, label in (('quota', 'квота MyMemory кончилась'), ('null', 'MyMemory 4xx — пустой ответ'),
                             ('throw', 'MyMemory: исключение (таймаут)')):
        mark = last_error_id()
        b, err = tr('Non bering, iltimos ' + behaviour, 'uz', 'en', T3, mymemory=behaviour)
        check(err is None and b['reason'] is None and b['provider'] == 'rsvoice'
              and b['translated_text'] == '<rs uz>en> Non bering, iltimos ' + behaviour
              and errors_since(mark) == 'mymemory', '%s → rs-voice, сбой MyMemory записан' % label, (b, err))
    post = [c for c in CALLS if c['m'] == 'POST']
    check(len(post) == 1 and post[0]['headers']['Authorization'] == 'Bearer ' + KEY
          and json.loads(post[0]['body']) == {'text': 'Non bering, iltimos throw', 'source': 'uz', 'target': 'en'},
          'rs-voice: ключ в Authorization, тело {text, source, target}', post)
    mark = last_error_id()
    b, err = tr('Suv bering', 'uz', 'en', T3, mymemory='quota', rsvoice='error')
    check(err is None and b == {'reason': 'FAILED'} and errors_since(mark) == 'mymemory,rsvoice',
          'оба не перевели — FAILED, оба сбоя записаны', (b, err))
    b, err = tr('Suv bering', 'uz', 'en', T3, mymemory='null', rsvoice='null')
    check(err is None and b == {'reason': 'FAILED'}, 'оба пустые — FAILED', (b, err))
    check(ms("select count(*) from project.ti_translator_history where user_id = '%s' and source_text = 'Suv bering';" % T3) == '0',
          'неудачный перевод в историю не попал')

    setting('rsvoice_api_key', None)
    mark = last_error_id()
    b, err = tr('Suv bering', 'uz', 'en', T3, mymemory='quota')
    check(err is None and b == {'reason': 'FAILED'} and not [c for c in CALLS if c['m'] == 'POST']
          and errors_since(mark) == 'mymemory,rsvoice', 'без ключа rs-voice не вызывается', (b, err, CALLS))
    setting('rsvoice_api_key', KEY)

    setting('providers', 'rsvoice,mymemory')
    b, err = tr('Qayerdasiz?', 'uz', 'en', T3)
    check(err is None and b['provider'] == 'rsvoice' and len(CALLS) == 1, 'providers = rsvoice,mymemory — первым rs-voice', (b, err))
    setting('providers', 'mymemory,rsvoice')

    print('== платформа кодирует адрес сама (RestTemplate)')
    mark = last_error_id()
    b, err = tr('Tuz & qalampir + choy = 100% {mazali}', 'uz', 'en', T3, platform='template')
    gets = [c for c in CALLS if c['m'] == 'GET']
    check(err is None and b['provider'] == 'mymemory_raw'
          and b['translated_text'] == '[uz|en] Tuz & qalampir + choy = 100% {mazali}'
          and len(gets) == 2 and '%257C' in gets[0]['url'] and errors_since(mark) == 'mymemory',
          'auto: encoded сломался (%7C стал %257C) → raw перевёл, & + = % { } целы', (b, err, gets))
    b, err = tr('Assalomu alaykum, do‘stlar!', 'uz', 'ru', T3, platform='template')
    check(err is None and b['provider'] == 'mymemory_raw' and b['translated_text'] == '[uz|ru] Assalomu alaykum, do‘stlar!',
          'raw: кириллица и ‘ доходят как есть', (b, err))
    setting('mymemory_query', 'raw')
    b, err = tr('Raw rejimi', 'uz', 'en', T3, platform='template')
    gets = [c for c in CALLS if c['m'] == 'GET']
    check(err is None and b['provider'] == 'mymemory_raw' and len(gets) == 1, 'mymemory_query = raw — сразу raw, без лишнего запроса', (b, err))
    setting('mymemory_query', 'encoded')
    b, err = tr('Faqat encoded', 'uz', 'en', T3, platform='template')
    check(err is None and b['provider'] == 'rsvoice', 'mymemory_query = encoded на такой платформе — выручает rs-voice', (b, err))
    setting('mymemory_query', 'auto')
    b, err = tr('Kvota tugadi', 'uz', 'en', T3, mymemory='quota')
    gets = [c for c in CALLS if c['m'] == 'GET']
    check(err is None and b['provider'] == 'rsvoice' and len(gets) == 1, 'auto: при квоте raw не пробуем — сразу rs-voice', (b, gets))

    print('== лимиты')
    fresh_minute()
    setting('translate_per_minute', '3')
    res = [tr('Limit %d' % i, 'uz', 'en', T4)[0]['reason'] for i in range(4)]
    check(res == [None, None, None, 'RATE_MINUTE'], '3 в минуту: четвёртый — RATE_MINUTE', res)
    setting('translate_per_minute', '30')
    setting('translate_per_day', '4')
    res = [tr('Kun %d' % i, 'uz', 'en', T4)[0]['reason'] for i in range(2)]
    check(res == [None, 'RATE_DAY'], '4 в день: пятый за день — RATE_DAY (отказы не считаются)', res)
    setting('translate_per_day', '500')

    print('== история')
    h, err = call('GET', A + 'history', {'limit': '2'}, T2)
    check(err is None and h['reason'] is None and len(h['items']) == 2 and h['has_more'] is True
          and h['items'][0]['source_text'] == 'Choy bering', 'history limit 2: два последних, есть ещё', (h, err))
    h2, err = call('GET', A + 'history', {'limit': '2', 'offset': '2'}, T2)
    check(err is None and len(h2['items']) == 2 and not set(x['id'] for x in h2['items']) & set(x['id'] for x in h['items']),
          'offset 2 — следующие два, без повторов', h2)
    hall, err = call('GET', A + 'history', {}, T2)
    check(err is None and len(hall['items']) == 7 and hall['has_more'] is False, 'без limit — до 10, у T2 их 7', hall)
    hbad, err = call('GET', A + 'history', {'limit': 'abc', 'offset': '-1'}, T2)
    check(err is None and len(hbad['items']) == 7, 'мусор в limit / offset — по умолчанию, без ошибки', (hbad, err))
    hb, err = call('GET', A + 'history', {}, None)
    check(err is None and hb['reason'] == 'NO_USER' and hb['items'] == [], 'без пользователя — NO_USER', hb)

    print('== лайк')
    lk, err = call('POST', A + 'like', {'id': first_id, 'liked': True}, T1)
    check(err is None and lk == {'reason': None, 'id': first_id, 'is_liked': True}, 'like true', (lk, err))
    lk, err = call('POST', A + 'like', {'id': first_id, 'liked': 'true'}, T1)
    check(err is None and lk['is_liked'] is True, 'повторный like строкой "true" — без изменений', lk)
    hl, err = call('GET', A + 'history', {'liked': 'true'}, T1)
    check(err is None and [x['id'] for x in hl['items']] == [first_id] and hl['items'][0]['is_liked'] is True,
          'history liked=true — только сохранённый', hl)
    for params, user, label in (({'id': first_id, 'liked': True}, T2, 'чужой перевод'),
                                ({'id': 'abc', 'liked': True}, T1, 'id не uuid'),
                                ({'liked': True}, T1, 'без id')):
        lk, err = call('POST', A + 'like', params, user)
        check(err is None and lk == {'reason': 'NOT_FOUND'}, 'like, %s — NOT_FOUND' % label, (lk, err))
    setting('liked_max', '1')
    other = hall['items'][0]['id']
    call('POST', A + 'like', {'id': other, 'liked': True}, T2)
    lk, err = call('POST', A + 'like', {'id': hall['items'][1]['id'], 'liked': True}, T2)
    check(err is None and lk == {'reason': 'LIKED_LIMIT', 'limit': 1}, 'liked_max 1: второй — LIKED_LIMIT', lk)
    setting('liked_max', '200')

    print('== обрезка истории')
    setting('history_keep', '3')
    tr('Yangi matn', 'uz', 'en', T2)
    rows = ms("select count(*) filter (where not is_liked) || '|' || count(*) filter (where is_liked) "
              "from project.ti_translator_history where user_id = '%s';" % T2)
    check(rows == '3|1', 'history_keep 3: обычных осталось 3, сохранённый на месте', rows)
    b, err = tr('Choy bering', 'uz', 'en', T2)
    check(err is None and b['id'] == other and b['is_liked'] is True, 'сохранённый перевод того же текста — из истории, лайк цел', b)
    setting('history_keep', '50')
    lk, err = call('POST', A + 'like', {'id': first_id, 'liked': False}, T1)
    check(err is None and lk['is_liked'] is False
          and ms("select liked_at is null from project.ti_translator_history where id = '%s';" % first_id) == 't',
          'like false — снят, liked_at пуст', lk)

    print('== распознавание речи')
    voice_file('8a81819bemu0000000000001', T1)
    voice_file('8a81819bemu0000000000002', T2, state=1)
    voice_file('8a81819bemu0000000000003', T1, ext='jpg', state=1)
    voice_file('8a81819bemu0000000000004', T1, path='/srv/platon/backend/resource/media/images/places/8a81819bemu0000000000004.webm', state=1)
    voice_file('8a81819bemu0000000000005', T1, size=2000000, state=1)
    voice_file('8a81819bemu0000000000006', T1)
    voice_file('8a81819bemu0000000000007', T1)
    voice_file('8a81819bemu0000000000008', T1, ext='m4a')

    def stt(fid, lang='uz', user=T1, **fake):
        return call('POST', A + 'stt', {'file_id': fid, 'lang': lang}, user, **fake)

    def state(fid):
        return ms("select state from project.files where id = '%s';" % fid)

    def log(fid):
        # журнал распознаваний: итог|секунды|завершено; пусто — записи в журнале нет
        return ms("select coalesce(reason, '') || '|' || seconds || '|' || (finished_at is not null) "
                  "from project.ti_translator_stt_log where file_id = '%s';" % fid)

    for fid, lang, user, reason, label in (
            ('8a81819bemu0000000000001', 'uz', None, 'NO_USER', 'без пользователя'),
            ('8a81819bemu0000000000007', 'tr', T1, 'BAD_LANG', 'турецкий: переводим, но речь не распознаём'),
            ('8a81819bemu0000000000007', 'xx', T1, 'BAD_LANG', 'такого языка нет'),
            ('../../etc/passwd', 'uz', T1, 'STT_FILE', 'id с / и точками'),
            ('8a81819bemu0000000000002', 'uz', T1, 'STT_FILE', 'чужая запись'),
            ('8a81819bemu0000000000003', 'uz', T1, 'STT_FILE', 'не звук (jpg)'),
            ('8a81819bemu0000000000004', 'uz', T1, 'STT_FILE', 'не из папки записей'),
            ('8a81819bemu0000000000005', 'uz', T1, 'STT_TOO_BIG', '2 МБ')):
        b, err = stt(fid, lang, user)
        check(err is None and b == {'reason': reason} and not CALLS, 'stt, %s — %s, rs-voice не вызывали' % (label, reason), (b, err, CALLS))
    check(state('8a81819bemu0000000000002') == '1' and state('8a81819bemu0000000000003') == '1'
          and state('8a81819bemu0000000000004') == '1', 'чужую запись, картинку и файл не из папки записей не скрыли')
    check(state('8a81819bemu0000000000005') == '0', 'слишком большую свою запись (state 1) скрыли')
    check(ms('select count(*) from project.ti_translator_stt_log;') == '0', 'отказы до распознавания журнал не трогают')

    setting('rsvoice_api_key', None)
    b, err = stt('8a81819bemu0000000000006')
    check(err is None and b == {'reason': 'STT_OFF'} and log('8a81819bemu0000000000006') == '', 'без ключа — STT_OFF, в журнал не попала', b)
    p, _ = call('GET', A + 'phrases')
    check(p['stt'] is False and p['tts'] is False, 'без ключа phrases: stt и tts — false', p and {k: p[k] for k in ('stt', 'tts')})
    setting('rsvoice_api_key', KEY)
    setting('stt_enabled', 'false')
    voice_file('8a81819bemu0000000000014', T1)
    b, err = stt('8a81819bemu0000000000014')
    p, _ = call('GET', A + 'phrases')
    check(err is None and b == {'reason': 'STT_OFF'} and p['stt'] is False, 'stt_enabled = false — STT_OFF, микрофон в phrases выключен', b)
    setting('stt_enabled', 'true')
    setting('tts_enabled', 'false')
    p, _ = call('GET', A + 'phrases')
    check(p['tts'] is False and p['stt'] is True, 'tts_enabled = false — phrases tts: false, микрофон остаётся')
    setting('tts_enabled', 'true')

    b, err = stt('8a81819bemu0000000000001')
    post = CALLS[0] if CALLS else {}
    form = dict(x.split('=', 1) for x in post.get('body', '').split('&')) if post else {}
    check(err is None and b == {'reason': None, 'lang': 'uz', 'text': 'Registon maydoniga qanday borsam bo‘ladi?'},
          'stt: текст распознан, язык — какой просили', (b, err))
    check(post.get('url') == 'https://rs-voice.uz/v1/stt/transcribe'
          and post['headers']['Content-Type'] == 'application/x-www-form-urlencoded'
          and form.get('audio_url') == 'https%3A%2F%2Feasy-trip.com%2Ffile%2Fapi%2Fv1%2Fpublic%2Fdownload%2F8a81819bemu0000000000001'
          and form.get('language') == 'uz', 'stt: форма audio_url + language, ссылка на открытое скачивание', post)
    check(log('8a81819bemu0000000000001') == '|3.2|true', 'свежая запись (state 0) распознана, в журнале: итог пуст, 3.2 с',
          log('8a81819bemu0000000000001'))
    check(ms("select seconds from project.ti_translator_usage where user_id = '%s' and kind = 'stt';" % T1) == '3.2',
          'секунды речи учтены: 3.2')
    b, err = stt('8a81819bemu0000000000001')
    check(err is None and b == {'reason': 'STT_FILE'} and not CALLS and log('8a81819bemu0000000000001') == '|3.2|true',
          'та же запись второй раз — STT_FILE, rs-voice не звали, журнал не перезаписан', b)
    voice_file('8a81819bemu0000000000015', T2, state=1)   # T2: у T1 и так 6 распознаваний в минуту
    b, err = stt('8a81819bemu0000000000015', user=T2)
    check(err is None and b.get('text') and state('8a81819bemu0000000000015') == '0',
          'своя запись со state 1 тоже распознаётся и получает state 0', b)

    voice_file('8a81819bemu0000000000009', T1)
    voice_file('8a81819bemu0000000000010', T1)
    voice_file('8a81819bemu0000000000011', T1)
    mark = last_error_id()
    b, err = stt('8a81819bemu0000000000009', stt='empty')
    check(err is None and b == {'reason': 'STT_EMPTY'} and log('8a81819bemu0000000000009').startswith('STT_EMPTY|'),
          'тишина — STT_EMPTY, итог в журнале', (b, log('8a81819bemu0000000000009')))
    b, err = stt('8a81819bemu0000000000010', stt='null')
    check(err is None and b == {'reason': 'STT_FAILED'} and errors_since(mark) == 'rsvoice'
          and log('8a81819bemu0000000000010') == 'STT_FAILED|0.0|true', 'rs-voice пустой ответ — STT_FAILED, сбой записан', b)
    b, err = stt('8a81819bemu0000000000011', stt='processing')
    check(err is None and b == {'reason': 'STT_FAILED'}, 'долгая обработка (202, job) — STT_FAILED', b)
    b, err = stt('8a81819bemu0000000000008', 'en', stt='throw')
    check(err is None and b == {'reason': 'STT_FAILED'} and log('8a81819bemu0000000000008') == 'STT_FAILED|0.0|true',
          'исключение — STT_FAILED, m4a тоже в журнале', b)

    voice_file('8a81819bemu0000000000012', T1)
    setting('stt_user_seconds_per_day', '3')
    b, err = stt('8a81819bemu0000000000012')
    check(err is None and b == {'reason': 'RATE_DAY'} and not CALLS, 'секунд речи за день больше лимита — RATE_DAY', b)
    setting('stt_user_seconds_per_day', '600')
    setting('stt_total_seconds_per_day', '4')   # у T1 за день 3.2 + 1.5 = 4.7 с
    voice_file('8a81819bemu0000000000013', T2)
    b, err = stt('8a81819bemu0000000000013', 'ru', T2)
    check(err is None and b == {'reason': 'STT_BUSY'}, 'общий дневной запас секунд кончился — STT_BUSY и у другого', b)
    setting('stt_total_seconds_per_day', '7200')

    print('== озвучка')
    uz, en = 'Bu joylar juda go‘zal.', 'These places are very beautiful.'

    def tts(text=uz, lang='uz', user=T3, **fake):
        return call('POST', A + 'tts', {'text': text, 'lang': lang}, user, **fake)

    def tts_errors(mark):
        return ms("select coalesce(string_agg(detail, ' || ' order by id), '') from project.ti_translator_errors "
                  "where kind = 'tts' and id > %d;" % mark)

    sound = {'reason': None, 'mime': 'audio/mpeg', 'audio_base64': MP3}
    setting('tts_per_minute', '1000')
    for text, lang, user, reason, label in (
            (uz, 'uz', None, 'NO_USER', 'без входа'),
            ('Bu yerlar çok güzel', 'tr', T3, 'TTS_LANG', 'турецкий: rs-voice на нём не читает'),
            (uz, 'xx', T3, 'TTS_LANG', 'такого языка нет'),
            (uz, None, T3, 'TTS_LANG', 'без языка'),
            ('  \n ', 'uz', T3, 'EMPTY', 'одни пробелы'),
            ('a' * 1501, 'uz', T3, 'TOO_LONG', '1501 символ')):
        b, err = tts(text, lang, user)
        check(err is None and b == {'reason': reason} and not CALLS, 'tts, %s — %s, rs-voice не вызывали' % (label, reason), (b, err, CALLS))
    for code, value, back in (('tts_enabled', 'false', 'true'), ('rsvoice_api_key', None, KEY)):
        setting(code, value)
        b, err = tts()
        check(err is None and b == {'reason': 'TTS_OFF'} and not CALLS, 'tts, %s = %s — TTS_OFF' % (code, value), (b, err))
        setting(code, back)

    mark = last_error_id()
    for text, lang in ((uz, 'uz'), (en, 'en'), ('Бу жойлар жуда гўзал.', 'uz')):
        b, err = tts('  ' + text + '\n', lang.upper())
        sent = json.loads(CALLS[0]['body']) if CALLS else {}
        check(err is None and b == sound and len(CALLS) == 1 and CALLS[0]['url'] == 'https://rs-voice.uz/v1/tts'
              and CALLS[0]['headers'] == {'Authorization': 'Bearer ' + KEY, 'Content-Type': 'application/json'}
              and sent == {'text': text, 'voice': 'otabek', 'language': lang, 'format': 'mp3'},
              'tts %s: читает otabek, mp3 дошёл байт в байт' % lang, (err, b and b.get('reason'), CALLS))
    for variant, label in (('bytes', 'массив байтов Java'), ('thrown', 'исключение с телом внутри'),
                           ('callback', 'то же через функцию ошибки'), ('json', 'JSON {mime, audio_base64}'),
                           ('json_string', 'JSON строкой, без mime')):
        b, err = tts(tts=variant)
        check(err is None and b == sound, 'платформа отдала: %s — звук целый' % label, (err, str(b)[:200]))
    b, err = tts(tts='url')
    check(err is None and b == {'reason': None, 'audio_url': 'https://rs-voice.uz/a/1.mp3'}, 'ссылка на звук — уходит ссылкой', b)
    b, err = tts(tts_b64=base64.b64encode(b'RIFF' + bytes(200)).decode())
    check(err is None and b['mime'] == 'audio/wav', 'WAV узнаётся по первым байтам', b)
    check(tts_errors(mark) == '', 'сбоев не записано', tts_errors(mark))

    for variant, reason, words, label in (
            ('utf8', 'TTS_BINARY', 'нужен конвертер', 'mp3 прочитан как UTF-8 и испорчен'),
            ('silent', 'TTS_BINARY', 'нужен конвертер', 'пустой ответ без причины, а ключ рабочий'),
            ('limit', 'TTS_FAILED', 'код 403, ошибка: {"error":{"code":"limit_exceeded"', 'лимит часов rs-voice кончился'),
            ('throw', 'TTS_FAILED', 'Read timed out', 'таймаут'),
            ('error', 'TTS_FAILED', 'Bad Gateway', 'ошибка в JSON')):
        mark = last_error_id()
        b, err = tts(tts=variant)
        d = tts_errors(mark)
        check(err is None and b == {'reason': reason} and d.startswith(reason + ': ') and words in d and KEY not in d,
              '%s — %s, причина в журнале' % (label, reason), (err, b, d))
    setting('rsvoice_api_key', 'wrong')
    for variant in ('latin1', 'silent'):
        mark = last_error_id()
        b, err = tts(tts=variant)
        check(err is None and b == {'reason': 'TTS_FAILED'} and 'wrong' not in tts_errors(mark),
              'негодный ключ (%s) — TTS_FAILED, ключа в журнале нет' % variant, (err, b, tts_errors(mark)))
    setting('rsvoice_api_key', KEY)
    setting('rsvoice_tts_url', 'https://tts.example.workers.dev')
    b, err = tts(tts='json')
    check(err is None and b == sound and CALLS[0]['url'] == 'https://tts.example.workers.dev', 'rsvoice_tts_url — запрос уходит в конвертер', CALLS)
    setting('rsvoice_tts_url', None)

    fresh_minute()
    setting('tts_per_minute', '2')
    res = [tts(user=T4)[0]['reason'] for _ in range(3)]
    check(res == [None, None, 'RATE_MINUTE'], '2 озвучки в минуту: третья — RATE_MINUTE', res)
    setting('tts_per_minute', '20')
    setting('tts_per_day', '3')
    res = [tts(user=T4)[0]['reason'] for _ in range(2)]
    check(res == [None, 'RATE_DAY'], '3 озвучки в день: четвёртая — RATE_DAY', res)
    setting('tts_per_day', '200')
    used = ms("select chars from project.ti_translator_usage where user_id = '%s' and kind = 'tts';" % T4)
    check(used == str(3 * len(uz)), 'символы озвучки учтены, отказы — нет', used)
    setting('tts_total_chars_per_day', used)
    b, err = tts(user=T1)
    check(err is None and b == {'reason': 'TTS_BUSY'} and not CALLS, 'дневной запас символов на всех кончился — TTS_BUSY', b)
    setting('tts_total_chars_per_day', '50000')

    print('== итог')
    check(ms("select count(*) from project.ti_translator_history where user_id is null or source_text = '';") == '0', 'мусора в истории нет')
    check(ms("select count(*) from project.ti_translator_history where is_liked <> (liked_at is not null);") == '0', 'is_liked и liked_at согласованы')

    if live:
        print('== вживую (curl): MyMemory, затем rs-voice')
        key = os.environ.get('RSV_KEY', '')
        setting('mymemory_email', None)
        setting('rsvoice_api_key', key or None)
        b, err = tr('Registon maydoniga qanday borsam bo‘ladi?', 'uz', 'en', T4, live=True)
        print('   MyMemory:', b, err)
        check(err is None and b['reason'] is None and b['provider'] == 'mymemory' and 'Registan' in b['translated_text'],
              'MyMemory вживую: uz→en', b)
        b, err = tr('Where is the bank?', 'en', 'ro', T4, live=True)
        print('   en→ro:', b, err)
        check(err is None and b['reason'] is None and 'banca' in b['translated_text'].lower(),
              'MyMemory вживую: en→ro — перевод, а не обрывок из памяти («A perfect co...»)', b)
        if key:
            setting('providers', 'rsvoice')
            b, err = tr('Где ближайшая аптека?', 'ru', 'uz', T4, live=True, key=key)
            print('   rs-voice:', b, err)
            check(err is None and b['reason'] is None and b['provider'] == 'rsvoice', 'rs-voice вживую: ru→uz', b)
            setting('providers', 'mymemory,rsvoice')
            for text, lang in ((uz, 'uz'), (en, 'en')):
                b, err = tts(text, lang, T4, live=True, key=key)
                size = len(base64.b64decode((b or {}).get('audio_base64') or ''))
                print('   озвучка %s: %s, %d байт' % (lang, {k: v for k, v in (b or {}).items() if k != 'audio_base64'}, size), err)
                check(err is None and b['reason'] is None and size > 5000, 'rs-voice вживую: озвучка ' + lang)
        setting('rsvoice_api_key', None)

    print('== P01–P03:', 'ВСЁ ПРОШЛО' if ns['fails'] == 0 else 'ОШИБОК: %d' % ns['fails'])
    return ns['fails']


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    setup(*args[0:4])
    sys.exit(1 if scenario('--live' in sys.argv) else 0)


if __name__ == '__main__':
    main()
