"""Генератор P03-Platon-озвучка.sql (база platon): эндпоинт POST v1/ti/translator/tts.

  python -I tools/gen_p03.py P03-Platon-озвучка.sql

Обёртка стадий (esc, js_code, sql_stage) и JS-помощник why — из gen_p01.py.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[1]

src = open(os.path.join(HERE, 'gen_p01.py'), encoding='utf-8').read()
p01 = {'__name__': 'gen_p01'}
exec(compile(src[:src.index("\nU = '$user.id::uuid'")], 'gen_p01.py', 'exec'), p01)
js_code, sql_stage, q_group = p01['js_code'], p01['sql_stage'], p01['GROUP']

JS_TTS = '''// Озвучка текста. prep — стадия 10: проверки, лимиты, адрес, голос и ключ.
// rs-voice отвечает не JSON, а самим mp3. Что из него сделает платформа, заранее не известно, поэтому
// понимаем все виды: строка из байтов, массив байтов, исключение с телом ответа внутри, а от
// конвертера (rsvoice_tts_url) — JSON {mime, audio_base64} или {audio_url}.
// Ответ: {mime, audio_base64}, {audio_url} или {reason, error}. TTS_BINARY — платформа портит mp3.
var p = variables.prep;
if (!p) {
    return {reason: "TTS_FAILED", error: "стадия prep пустая"};
}
if (p.reason) {
    return {reason: String(p.reason)};
}
var B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
var broken = false;
var fail = null;
var status = null;
var r = null;

WHY

// В журнал — только читаемое: в испорченном mp3 есть нулевые символы, их база не примет
function clean(s) {
    return String(s).replace(/[^ -~А-Яа-яЁё]/g, "?");
}

// Тело запроса — только ASCII, остальные буквы escape-ами: кодировка платформы его не испортит
function ascii(s) {
    var out = [];
    for (var i = 0; i < s.length; i++) {
        var c = s.charCodeAt(i);
        out.push(c < 127 ? s.charAt(i) : String.fromCharCode(92) + "u" + ("000" + c.toString(16)).slice(-4));
    }
    return out.join("");
}

// Байт номер i: в строке — код символа, в массиве Java байты со знаком
function byteAt(x, i) {
    return typeof x === "string" ? x.charCodeAt(i) : x[i] & 255;
}

// Вид звука по первым байтам: ID3 или кадр MPEG, RIFF. Пусто — это не звук
function kind(x) {
    if (x.length < 64) {
        return "";
    }
    var a = byteAt(x, 0);
    var b = byteAt(x, 1);
    if ((a === 73 && b === 68 && byteAt(x, 2) === 51) || (a === 255 && b >= 224 && b < 256)) {
        return "audio/mpeg";
    }
    return a === 82 && b === 73 && byteAt(x, 2) === 70 && byteAt(x, 3) === 70 ? "audio/wav" : "";
}

function base64(x) {
    var n = x.length;
    var out = [];
    for (var i = 0; i < n; i += 3) {
        var a = byteAt(x, i);
        var b = i + 1 < n ? byteAt(x, i + 1) : 0;
        var c = i + 2 < n ? byteAt(x, i + 2) : 0;
        if (a > 255 || b > 255 || c > 255) {
            broken = true;
            return "";
        }
        out.push(B64.charAt(a >> 2) + B64.charAt((a & 3) << 4 | b >> 4)
            + (i + 1 < n ? B64.charAt((b & 15) << 2 | c >> 6) : "=") + (i + 2 < n ? B64.charAt(c & 63) : "="));
    }
    return out.join("");
}

// Звук из того, что вернула платформа; null — звука там нет
function take(x) {
    if (x === null || x === undefined) {
        return null;
    }
    if (typeof x === "string" && x.charAt(0) === "{") {
        x = JSON.parse(x);
    }
    if (typeof x !== "string") {
        if (x.error) {
            fail = JSON.stringify(x.error);
            return null;
        }
        if (x.audio_url) {
            return {audio_url: String(x.audio_url)};
        }
        if (x.audio_base64) {
            return {mime: x.mime ? String(x.mime) : "audio/mpeg", audio_base64: String(x.audio_base64)};
        }
        if (typeof x.length !== "number") {
            return null;
        }
    }
    var mime = kind(x);
    var s = mime ? base64(x) : "";
    return s ? {mime: mime, audio_base64: s} : null;
}

// Тело ответа из исключения: RestTemplate кладёт его туда, если не знает, как разобрать audio/mpeg
function bodyOf(e) {
    try {
        return e && e.getResponseBody ? e.getResponseBody() : null;
    } catch (x) {
        return null;
    }
}

// Платформа вернула пустоту и промолчала почему. Список голосов — обычный JSON с тем же ключом: пришёл
// он — значит, ключ и связь в порядке, а потерялся именно mp3
function keyWorks() {
    try {
        var v = http.get(String(p.rsv_url) + "/tts/voices", {"Authorization": "Bearer " + String(p.rsv_key)});
        v = typeof v === "string" ? JSON.parse(v) : v;
        return !!(v && v.data);
    } catch (e) {
        return false;
    }
}

var body = ascii(JSON.stringify({text: String(p.q), voice: String(p.voice), language: String(p.lang), format: "mp3"}));
var headers = {"Authorization": "Bearer " + String(p.rsv_key), "Content-Type": "application/json"};
try {
    r = http.post(String(p.tts_url), body, headers, function (e, s) {
        fail = e;
        status = s;
    });
} catch (e) {
    fail = e;
}
var seen = typeof r + (r && r.length ? ", длина " + r.length : "");
var out = null;
try {
    out = take(r) || take(bodyOf(fail));
} catch (e) {
    fail = fail || e;
}
if (out) {
    return out;
}
var detail = "ответ: " + seen + (status ? ", код " + clean(status) : "")
    + (fail ? ", ошибка: " + clean(why(fail)).substring(0, 300) : "")
    + (typeof r === "string" ? ", начало: " + clean(r.substring(0, 60)) : "");
if (broken || (r === null && !fail && !status && keyWorks())) {
    return {reason: "TTS_BINARY", error: "платформа не передаёт mp3 целым, нужен конвертер. " + detail};
}
return {reason: "TTS_FAILED", error: detail};'''.replace('WHY', p01['JS_WHY'])

JS_INFO = '''// Итог озвучки без звука: в SQL-стадию уходят только причина и подробности сбоя
var t = variables.tts;
if (typeof t === "string") {
    t = JSON.parse(t);
}
if (!t) {
    return {reason: "TTS_FAILED", error: "стадия tts пустая"};
}
return {reason: t.reason ? String(t.reason) : null, error: t.error ? String(t.error) : null};'''

JS_BODY = '''// Ответ: {reason} или {reason: null, mime, audio_base64} / {reason: null, audio_url}
var r = JSON.parse(variables.r.value);
if (r.reason) {
    return r;
}
var t = variables.tts;
if (typeof t === "string") {
    t = JSON.parse(t);
}
return t.audio_url ? {reason: null, audio_url: t.audio_url} : {reason: null, mime: t.mime, audio_base64: t.audio_base64};'''

U = '$user.id::uuid'
PATH = 'v1/ti/translator/tts'
NOTE = 'Переводчик: озвучить текст (text, lang) голосом rs-voice. Ответ — mp3 в audio_base64, звук не хранится'
STAGES = [
    (10, 'prep', 'sql_select', sql_stage(
        'select * from project.ti_translator_tts_prepare(%s, #text::text, #lang::text)' % U, 'map')),
    (20, 'tts', 'js_eval_handler', js_code(JS_TTS)),
    (30, 'info', 'js_eval_handler', js_code(JS_INFO)),
    (40, 'r', 'sql_select', sql_stage(
        'select project.ti_translator_tts_finish(%s, :prep.reason::text, :info::text)' % U, 'object')),
    (50, '_body', 'js_eval_handler', js_code(JS_BODY)),
]


def q(s):
    return "'" + s.replace("'", "''") + "'"


rows = []
for sort, alias, handler, attrs in STAGES:
    json.loads(attrs)  # JSON валиден
    rows.append('(%d, %s, %s,\n              %s)' % (sort, q(alias), q(handler), q(attrs)))

SQL = f"""-- =====================================================================================
-- Platon, 24.12.2026 (P03): переводчик easy-trip — эндпоинт озвучки POST {PATH}.
--
-- База — platon, после P01. В microservice до этого — 06-Озвучка.sql: стадии вызывают его функции.
--
-- Запрос: {{text, lang}}, вход обязателен (bearer). Ответ:
--   {{reason: null, mime, audio_base64}} или {{reason: null, audio_url}} — звук;
--   {{reason}} — отказ: NO_USER, TTS_OFF (нет ключа или tts_enabled = false), TTS_LANG (rs-voice не
--   читает на этом языке), EMPTY, TOO_LONG, RATE_MINUTE, RATE_DAY, TTS_BUSY (дневной запас на всех),
--   TTS_BINARY (платформа портит mp3 — нужен конвертер, настройка rsvoice_tts_url), TTS_FAILED.
--   Подробности сбоев — в microservice: project.ti_translator_errors, kind = 'tts'.
--
-- Стадии: prep (SQL: проверки, лимиты) → tts (JS: rs-voice, mp3 в base64) → info (JS: итог без звука)
-- → r (SQL: записать сбой) → _body (JS: ответ). Звук в SQL не ходит: он бывает на сотни килобайт.
--
-- Запуск: DataGrip, консоль на базе platon → весь файл (Ctrl+A, Ctrl+Enter). Повторный запуск не
-- задвоит эндпоинт, а код стадий обновит. Генератор — tools/gen_p03.py, проверка — tools/emu_tr.py.
-- =====================================================================================

begin;

insert into api_endpoints (id, state, version, created_at, attributes, method, path, auth_handler,
                           has_transaction, group_by, result_cached_seconds, note)
select (select least(min(id), 0) from api_endpoints) - 1,
       1, 1, now(), '{{}}', 'POST', {q(PATH)}, 'bearer', false, {q(q_group)}, 0,
       {q(NOTE)}
where not exists (select 1 from api_endpoints e where e.method = 'POST' and e.path = {q(PATH)});

-- Стадии: новые вставляем, у существующих обновляем код
with s(sort_order, alias, handler, attributes) as
         (values {(',' + chr(10) + '             ').join(rows)}),
     e as (select id from api_endpoints where method = 'POST' and path = {q(PATH)}),
     upd as (
         update api_stages x
             set attributes = s.attributes::json,
                 updated_at = now()
             from s, e
             where x.endpoint_id = e.id
               and x.alias = s.alias
               and x.attributes::jsonb is distinct from s.attributes::jsonb)
insert
into api_stages (id, endpoint_id, sort_order, alias, handler, serialize_result, state, version, created_at, attributes)
select (select least(min(id), 0) from api_stages) - row_number() over (order by s.sort_order),
       e.id, s.sort_order, s.alias, s.handler, true, 1, 1, now(), s.attributes::json
from s
         cross join e
where not exists (select 1 from api_stages x where x.endpoint_id = e.id and x.alias = s.alias);

commit;

-- Проверка: одна строка — bearer, 5 стадий, prep → tts → info → r → _body
select e.id, e.method, e.path, e.auth_handler, count(s.id) as stages,
       string_agg(s.alias, ' → ' order by s.sort_order) as chain
from api_endpoints e
         join api_stages s on s.endpoint_id = e.id
where e.method = 'POST'
  and e.path = {q(PATH)}
group by e.id, e.method, e.path, e.auth_handler;
"""

with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
    f.write(SQL)
print('written', OUT, 'stages', len(STAGES))
