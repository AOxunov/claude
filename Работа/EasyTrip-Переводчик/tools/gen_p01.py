"""Генератор P01-Platon-API-переводчик.sql (база platon): эндпоинты переводчика и категория файлов
для записей с микрофона.

  python -I tools/gen_p01.py P01-Platon-API-переводчик.sql

Подстановки платформы (:стадия, #поле, $user) внутри JSON стадий пишутся JSON-escape-ом, чтобы
DataGrip не принял их за свои параметры (как в бонусных картах и Uzum). JS-стадии пишутся сразу на
ES5: в базе хранится и исходник (code), и то, что выполняется (es5) — у нас это один и тот же код
в обёртке, комментарии из es5 убраны.
"""
import json
import re
import sys

BS = chr(92)
OUT = sys.argv[1]
GROUP = 'Translator (Mutalib)'

# Общий помощник: текст ошибки платформы. У исключения RestTemplate есть тело ответа — так же
# достаёт его v1/notifications/push/send.
JS_WHY = '''function why(e) {
    if (e === null || e === undefined) {
        return "нет ответа";
    }
    var m = "";
    try { if (e.getMessage) { m = String(e.getMessage()); } } catch (e1) { m = ""; }
    if (!m) { try { if (e.message) { m = String(e.message); } } catch (e2) { m = ""; } }
    try { if (e.getResponseBodyAsString) { m = m + " " + String(e.getResponseBodyAsString()); } } catch (e3) { m = m + ""; }
    if (!m) { try { m = String(e); } catch (e4) { m = "ошибка"; } }
    return m.substring(0, 500);
}'''

JS_TRANSLATE = '''// Перевод текста. prep — стадия 10: проверки и лимиты сделаны там.
// cached — перевод этого же текста из истории пользователя: внешние сервисы не нужны.
// Иначе переводчики по очереди (настройка providers): переводит первый ответивший.
// Ответ: {text, provider, errors} или {reason, errors}; errors запишет стадия 30.
var p = variables.prep;
if (!p) {
    return {reason: "FAILED", errors: [{provider: "platon", detail: "стадия prep пустая"}]};
}
if (p.reason) {
    return {reason: String(p.reason)};
}
if (p.cached !== null && p.cached !== undefined) {
    return {text: String(p.cached), provider: "history"};
}
var src = String(p.src);
var dst = String(p.dst);
var q = src === "uz" ? uzLatin(String(p.q)) : String(p.q);
var errors = [];

WHY

// Узбекскую кириллицу MyMemory не переводит (отвечает пустым), а сайт по умолчанию открыт на ней.
// Переводчикам уходит латиница; в истории остаётся текст, который ввёл пользователь.
function uzLatin(s) {
    var map = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ё": "yo", "ж": "j", "з": "z", "и": "i", "й": "y",
        "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
        "х": "x", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "’", "ы": "i", "ь": "", "э": "e", "ю": "yu", "я": "ya",
        "ў": "o‘", "қ": "q", "ғ": "g‘", "ҳ": "h"};
    return s.replace(/[А-Яа-яЁёЎўҚқҒғҲҳ]/g, function (c, i) {
        var low = c.toLowerCase();
        var prev = i > 0 ? s.charAt(i - 1).toLowerCase() : "";
        var t = map[low];
        if (low === "е") {
            t = /[бвгджзйклмнпрстфхцчшщқғҳ]/.test(prev) ? "e" : "ye";
        } else if (low === "ц") {
            t = /[аеёиоуўэюя]/.test(prev) ? "ts" : "s";
        }
        return c === low ? t : t.charAt(0).toUpperCase() + t.substring(1);
    });
}

function asObject(r) {
    if (typeof r === "string") {
        return JSON.parse(r);
    }
    return r;
}

// &#39; и другие сущности: MyMemory иногда отдаёт их вместо апострофа и кавычек
function unhtml(s) {
    return s.replace(/&#(\\d+);/g, function (m, n) { return String.fromCharCode(parseInt(n, 10)); })
        .replace(/&#x([0-9a-f]+);/gi, function (m, n) { return String.fromCharCode(parseInt(n, 16)); })
        .replace(/&quot;/g, "\\"").replace(/&apos;/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
        .replace(/&amp;/g, "&");
}

// Адрес MyMemory. encoded — как положено: текст через encodeURIComponent.
// raw — если платформа кодирует адрес сама (RestTemplate с адресом-строкой превращает наш %XX
// в %25XX): текст идёт как есть, а знаки, ломающие адрес (& # + = { }), заменены похожими
// широкими — их платформа закодирует правильно; в переводе меняем их обратно.
var WIDE = {"&": "\\uFF06", "#": "\\uFF03", "+": "\\uFF0B", "=": "\\uFF1D", "{": "\\uFF5B", "}": "\\uFF5D"};
var NARROW = {"\\uFF06": "&", "\\uFF03": "#", "\\uFF0B": "+", "\\uFF1D": "=", "\\uFF5B": "{", "\\uFF5D": "}"};
function mmUrl(mode) {
    var email = p.mm_email ? String(p.mm_email) : "";
    if (mode === "raw") {
        var t = q.replace(/[&#+={}]/g, function (c) { return WIDE[c]; });
        return String(p.mm_url) + "?q=" + t + "&langpair=" + src + "|" + dst + (email ? "&de=" + email : "");
    }
    return String(p.mm_url) + "?q=" + encodeURIComponent(q) + "&langpair=" + src + "%7C" + dst
        + (email ? "&de=" + encodeURIComponent(email) : "");
}

// encoding = true — похоже, что сломалась кодировка адреса: стоит попробовать raw
function mmFail(text, encoding) {
    var e = new Error(text);
    e.encoding = encoding;
    return e;
}

// translatedText у MyMemory — лучшее совпадение из общей памяти переводов. Если оно неточное, это
// бывает обрывок чужой фразы: «Where is the bank?» на португальский — «Poker maquina» (0.86).
// Поэтому сначала машинный перевод (в matches он подписан MT!), а память — только при точном совпадении.
function mmText(r, data) {
    var list = r.matches || [];
    for (var n = 0; n < list.length; n++) {
        if (list[n] && String(list[n]["created-by"]) === "MT!" && list[n].translation) {
            return String(list[n].translation);
        }
    }
    return data.translatedText && Number(data.match) >= 0.99 ? String(data.translatedText) : "";
}

function viaMyMemory(mode) {
    var r = asObject(http.get(mmUrl(mode), {"Accept": "application/json"}));
    if (!r) {
        throw mmFail("пустой ответ", false);
    }
    var status = String(r.responseStatus);
    var details = r.responseDetails ? String(r.responseDetails) : "";
    var data = r.responseData || {};
    var best = data.translatedText === null || data.translatedText === undefined ? "" : String(data.translatedText);
    if (status !== "200" || r.quotaFinished === true) {
        throw mmFail("MyMemory " + status + ": " + (details || best || "пусто").substring(0, 300),
            /LANGUAGE|%7C/i.test(details));
    }
    if (/MYMEMORY WARNING|QUERY LENGTH LIMIT/i.test(best)) {
        throw mmFail("MyMemory: " + best.substring(0, 300), false);
    }
    var t = mmText(r, data);
    if (!t) {
        throw mmFail("MyMemory: нет машинного перевода, совпадение " + String(data.match) + ": " + best.substring(0, 200), false);
    }
    if (/%[0-9A-F]{2}/i.test(t) && !/%[0-9A-F]{2}/i.test(q)) {
        throw mmFail("MyMemory получил текст в %-кодах: " + t.substring(0, 200), true);
    }
    t = unhtml(t);
    if (mode === "raw") {
        t = t.replace(/[\\uFF06\\uFF03\\uFF0B\\uFF1D\\uFF5B\\uFF5D]/g, function (c) { return NARROW[c]; });
    }
    return t;
}

function viaRsVoice() {
    if (!p.rsv_key || !p.rsv_url) {
        throw new Error("нет ключа или адреса rs-voice");
    }
    var r = asObject(http.post(String(p.rsv_url) + "/translate", JSON.stringify({text: q, source: src, target: dst}),
        {"Authorization": "Bearer " + String(p.rsv_key), "Content-Type": "application/json", "Accept": "application/json"}));
    if (!r) {
        throw new Error("пустой ответ (отказ 4xx платформа отдаёт пустым)");
    }
    if (r.error) {
        throw new Error("rs-voice: " + JSON.stringify(r.error).substring(0, 300));
    }
    var t = r.translation === null || r.translation === undefined ? "" : String(r.translation);
    if (!t) {
        throw new Error("rs-voice: в ответе нет translation");
    }
    return t;
}

var mq = p.mm_query ? String(p.mm_query) : "auto";
var modes = mq === "raw" ? ["raw"] : (mq === "encoded" ? ["encoded"] : ["encoded", "raw"]);
var order = String(p.providers || "mymemory,rsvoice").split(",");
for (var i = 0; i < order.length; i++) {
    var name = order[i].replace(/^\\s+|\\s+$/g, "");
    if (name === "mymemory") {
        for (var k = 0; k < modes.length; k++) {
            var label = modes[k] === "raw" ? "mymemory_raw" : "mymemory";
            try {
                return {text: viaMyMemory(modes[k]), provider: label, errors: errors};
            } catch (e) {
                errors.push({provider: label, detail: why(e)});
                if (!(e && e.encoding === true)) {
                    break;
                }
            }
        }
    } else if (name === "rsvoice") {
        try {
            return {text: viaRsVoice(), provider: "rsvoice", errors: errors};
        } catch (e) {
            errors.push({provider: "rsvoice", detail: why(e)});
        }
    }
}
return {reason: "FAILED", errors: errors};'''.replace('WHY', JS_WHY)

JS_STT = '''// Распознавание записи. prep — стадия 10: проверки, ссылка на запись (audio_url) и ключ.
// rs-voice берёт audio_url обычной формой (x-www-form-urlencoded) — так же шлёт форму
// v1/notifications/push/send. Ответ: {text, duration} или {reason, error}.
var p = variables.prep;
if (!p) {
    return {reason: "STT_FAILED", error: "стадия prep пустая"};
}
if (p.reason) {
    return {reason: String(p.reason)};
}

WHY

var body = "audio_url=" + encodeURIComponent(String(p.audio_url)) + "&language=" + encodeURIComponent(String(p.lang))
    + "&punctuation=true";
var r = null;
try {
    r = http.post(String(p.rsv_url) + "/stt/transcribe", body,
        {"Authorization": "Bearer " + String(p.rsv_key), "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json"});
    if (typeof r === "string") {
        r = JSON.parse(r);
    }
} catch (e) {
    return {reason: "STT_FAILED", error: why(e)};
}
if (!r) {
    return {reason: "STT_FAILED", error: "пустой ответ (отказ 4xx платформа отдаёт пустым)"};
}
if (r.error) {
    return {reason: "STT_FAILED", error: JSON.stringify(r.error).substring(0, 500)};
}
if (r.status && String(r.status) !== "completed") {
    return {reason: "STT_FAILED", error: "status " + String(r.status) + (r.job_id ? ", job " + String(r.job_id) : "")};
}
return {text: r.text === null || r.text === undefined ? "" : String(r.text), duration: r.duration || 0};'''.replace('WHY', JS_WHY)


def esc(s):
    """JSON-строка; символы подстановок — escape-ом."""
    j = json.dumps(s, ensure_ascii=False)
    j = re.sub(r'(?<!:):(?=[A-Za-z_])', lambda m: BS + 'u003a', j)
    j = re.sub(r'#(?=[A-Za-z_])', lambda m: BS + 'u0023', j)
    j = re.sub(r'\$(?=[A-Za-z_])', lambda m: BS + 'u0024', j)
    return j


def sql_stage(sql, rtype):
    return '{"datasource": "project", "sql_result_type": %s, "sql": %s}' % (json.dumps(rtype), esc(sql))


def js_parse(alias):
    code = 'return JSON.parse(variables.%s.value)' % alias
    es5 = 'return (function(){return JSON.parse(variables.%s.value)})();' % alias
    return '{"js_eval": %s}' % esc(json.dumps({'code': code, 'es5': es5}, ensure_ascii=False, separators=(',', ':')))


def js_code(code):
    body = '\n'.join(line for line in code.split('\n') if not line.lstrip().startswith('//'))
    es5 = 'return (function(){\n' + body + '\n})();'
    return '{"js_eval": %s}' % esc(json.dumps({'code': code, 'es5': es5}, ensure_ascii=False, separators=(',', ':')))


U = '$user.id::uuid'

# (method, path, auth, has_transaction, cache_seconds, note, [(sort, alias, handler, attributes)])
# has_transaction = false у перевода и распознавания: счётчик лимита (стадия 10) должен сохраниться,
# даже если внешний сервис потом не ответил.
ENDPOINTS = [
    ('GET', 'v1/ti/translator/phrases', None, False, 300,
     'Переводчик: фразы путешественника по разделам, языки и длина текста. Открытый, кэш 5 минут',
     [(10, 'r', 'sql_select', sql_stage('select project.ti_translator_phrases()', 'object')),
      (20, '_body', 'js_eval_handler', js_parse('r'))]),

    ('POST', 'v1/ti/translator/translate', 'bearer', False, 0,
     'Переводчик: перевести текст (text, source, target — коды языков из phrases) и сохранить в историю. '
     'MyMemory, при сбое — rs-voice',
     [(10, 'prep', 'sql_select', sql_stage(
         'select * from project.ti_translator_translate_prepare(%s, #text::text, #source::text, #target::text)' % U, 'map')),
      (20, 'tr', 'js_eval_handler', js_code(JS_TRANSLATE)),
      (30, 'r', 'sql_select', sql_stage(
          'select project.ti_translator_translate_save(%s, :prep.reason::text, :prep.q::text, :prep.src::text,\n'
          '                                           :prep.dst::text, :tr::text)' % U, 'object')),
      (40, '_body', 'js_eval_handler', js_parse('r'))]),

    ('GET', 'v1/ti/translator/history', 'bearer', False, 0,
     'Переводчик: недавние переводы пользователя (limit, offset; liked = true — только сохранённые)',
     [(10, 'r', 'sql_select', sql_stage(
         'select project.ti_translator_history_list(%s, #liked::text, #limit::text, #offset::text)' % U, 'object')),
      (20, '_body', 'js_eval_handler', js_parse('r'))]),

    ('POST', 'v1/ti/translator/like', 'bearer', True, 0,
     'Переводчик: сохранить перевод («Saqlash») или убрать из сохранённых (id, liked)',
     [(10, 'r', 'sql_select', sql_stage(
         'select project.ti_translator_like(%s, #id::text, #liked::text)' % U, 'object')),
      (20, '_body', 'js_eval_handler', js_parse('r'))]),

    ('POST', 'v1/ti/translator/stt', 'bearer', False, 0,
     'Переводчик: распознать запись с микрофона (file_id из хранилища, категория translator_voice; lang). '
     'rs-voice забирает файл по ссылке, потом запись скрывается',
     [(10, 'prep', 'sql_select', sql_stage(
         'select * from project.ti_translator_stt_prepare(%s, #file_id::text, #lang::text)' % U, 'map')),
      (20, 'stt', 'js_eval_handler', js_code(JS_STT)),
      (30, 'r', 'sql_select', sql_stage(
          'select project.ti_translator_stt_finish(%s, #file_id::text, :prep.reason::text, :stt::text)' % U, 'object')),
      (40, '_body', 'js_eval_handler', js_parse('r'))]),
]


def q(s):
    return 'null::varchar' if s is None else "'" + s.replace("'", "''") + "'"


n_end = len(ENDPOINTS)
n_stages = sum(len(e[6]) for e in ENDPOINTS)
paths = ', '.join(q(e[1]) for e in ENDPOINTS)

end_rows = ['(%d, %s, %s, %s, %s, %s, %d, %s)' % (i, q(m), q(p), q(a), 'true' if tx else 'false', q(GROUP), cache, q(note))
            for i, (m, p, a, tx, cache, note, _) in enumerate(ENDPOINTS, 1)]
stage_rows = []
k = 0
for m, p, a, tx, cache, note, stages in ENDPOINTS:
    for sort, alias, handler, attrs in stages:
        k += 1
        json.loads(attrs)  # JSON валиден
        stage_rows.append('(%d, %s, %s, %d, %s, %s,\n                       %s)'
                          % (k, q(m), q(p), sort, q(alias), q(handler), q(attrs)))
lines = ['--   %-5s %-32s %-7s %s' % (e[0], e[1], e[2] or 'открыт', ('кэш %d с' % e[4]) if e[4] else '')
         for e in ENDPOINTS]

header = f"""-- =====================================================================================
-- Platon, 23.12.2026 (P01): переводчик easy-trip — эндпоинты и категория файлов для микрофона.
--
-- База — platon, не microservice. Сначала в microservice — 01-DDL.sql и 02-Фразы.sql: стадии
-- вызывают их функции.
--
-- 24.12.2026 в стадии tr эндпоинта translate поправлен выбор перевода из ответа MyMemory. Где P01
-- накатан раньше (сервер), код стадии обновляет P02: этот файл существующие стадии не трогает.
--
-- Эндпоинты ({n_end}, стадий {n_stages}), группа «{GROUP}»:
""" + '\n'.join(x.rstrip() for x in lines) + f"""
--
-- Ответы (reason не пустой — отказ, остальные поля тогда пустые):
--   phrases    {{langs: [{{code, name, names: {{uz, la, ru, en}}, stt, tts, popular}}], max_text_length, voice_max_bytes,
--               stt, tts, categories: [{{code, names: {{uz, la, ru, en}}, phrases: [{{code, texts: {{uz, ru, en, …}}}}]}}]}};
--              stt и tts — включены ли микрофон и серверная озвучка (настройки stt_enabled, tts_enabled и ключ),
--              langs[].stt и langs[].tts — распознаёт ли сервер речь на этом языке и читает ли (tts — с 06)
--   translate  {{reason, id, source, target, source_text, translated_text, provider, is_liked}};
--              reason: NO_USER, BAD_LANG, SAME_LANG, EMPTY, TOO_LONG, RATE_MINUTE, RATE_DAY, FAILED
--   history    {{reason, items: [{{id, source, target, source_text, translated_text, provider, is_liked}}], has_more}}
--   like       {{reason, id, is_liked}}; reason: NOT_FOUND, LIKED_LIMIT (+ limit)
--   stt        {{reason, text}}; reason: NO_USER, BAD_LANG, STT_OFF (нет ключа или stt_enabled = false),
--              STT_FILE, STT_TOO_BIG, RATE_MINUTE, RATE_DAY, STT_BUSY (дневной запас секунд на всех),
--              STT_EMPTY, STT_FAILED
--
-- Запуск: DataGrip, консоль на базе platon → весь файл (Ctrl+A, Ctrl+Enter). Повторный запуск
-- ничего не задвоит: эндпоинт с тем же методом и путём и категория с тем же slug пропускаются.
--
-- Как устроено: id эндпоинтов и стадий — отрицательные, ниже текущего минимума; подстановки
-- платформы (двоеточие, решётка, доллар перед именем) в JSON записаны escape-ами \\u003a, \\u0023,
-- \\u0024, в базе это обычные символы. Ответ собирает SQL-функция (jsonb), JS-стадия _body делает
-- JSON.parse — как в бонусных картах. Генератор — tools/gen_p01.py, проверка — tools/emu_tr.py.
-- =====================================================================================
"""

sql = header + f"""
begin;

-- 1. Эндпоинты
insert into api_endpoints (id, state, version, created_at, attributes, method, path, auth_handler,
                           has_transaction, group_by, result_cached_seconds, note)
select (select least(min(id), 0) from api_endpoints) - row_number() over (order by v.ord),
       1, 1, now(), '{{}}', v.method, v.path, v.auth, v.tx, v.grp, v.cache, v.note
from (values {(',' + chr(10) + '             ').join(end_rows)})
         as v(ord, method, path, auth, tx, grp, cache, note)
where not exists (select 1 from api_endpoints e where e.method = v.method and e.path = v.path);

-- 2. Стадии
insert into api_stages (id, endpoint_id, sort_order, alias, handler, serialize_result, state, version, created_at,
                        attributes)
select (select least(min(id), 0) from api_stages) - row_number() over (order by s.ord),
       e.id, s.sort_order, s.alias, s.handler, true, 1, 1, now(), s.attributes::json
from api_endpoints e
         join (values {(',' + chr(10) + '                      ').join(stage_rows)})
    as s(ord, method, path, sort_order, alias, handler, attributes) on s.method = e.method and s.path = e.path
where not exists (select 1 from api_stages x where x.endpoint_id = e.id);

-- 3. Категория файлов для записей с микрофона: только звук, до 1 МБ (max_size — в КБ, как у
--    остальных категорий). Компонент загружает в /file/api/v1/upload/category/translator_voice.
insert into file_categories (id, attributes, created_at, state, version, allowed_extensions, max_size,
                             name1, name2, name3, name4, slug, upload_path)
select (select coalesce(max(id), 0) + 1 from file_categories), '{{}}', now(), 1, 1,
       '{{''webm'',''ogg'',''oga'',''opus'',''m4a'',''mp4'',''aac'',''wav'',''mp3''}}', 1024,
       'Таржимон: овоз ёзувлари', 'Переводчик: записи голоса', 'Tarjimon: ovoz yozuvlari',
       'Translator: voice recordings', 'translator_voice', 'translator_voice'
where not exists (select 1 from file_categories c where c.slug = 'translator_voice');

commit;

-- Проверка 1: {n_end} эндпоинтов, {n_stages} стадий; phrases открыт (auth_handler пустой) и с кэшем
select e.id, e.method, e.path, e.auth_handler, e.has_transaction, e.result_cached_seconds, count(s.id) as stages
from api_endpoints e
         left join api_stages s on s.endpoint_id = e.id
where e.path in ({paths})
group by e.id, e.method, e.path, e.auth_handler, e.has_transaction, e.result_cached_seconds
order by e.path, e.method;

-- Проверка 2: стадии как их прочтёт платформа — двоеточия, решётки и доллар на месте
select e.path, s.sort_order, s.alias, s.handler,
       left(coalesce(s.attributes ->> 'sql', s.attributes ->> 'js_eval'), 300) as body
from api_endpoints e
         join api_stages s on s.endpoint_id = e.id
where e.path in ({paths})
order by e.path, e.method, s.sort_order;

-- Проверка 3: категория для записей
select id, slug, upload_path, allowed_extensions, max_size, state from file_categories where slug = 'translator_voice';
"""

with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
    f.write(sql)
print('written', OUT, 'endpoints', n_end, 'stages', n_stages)
