"""Генератор P04-Platon-мобильное-приложение.sql (база platon): перевод с фото, очистка истории и новые
параметры прежних эндпоинтов переводчика.

  python -I tools/gen_p04.py P04-Platon-мобильное-приложение.sql

Стадии, которые P04 меняет, — здесь, в последнем виде: tr у translate, stt у stt и SQL-стадии с новыми
параметрами. Обёртка стадий (esc, js_code, sql_stage) и помощники JS (why, uzLatin) — из gen_p01.py.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[1]

src = open(os.path.join(HERE, 'gen_p01.py'), encoding='utf-8').read()
p01 = {'__name__': 'gen_p01'}
exec(compile(src[:src.index("\nU = '$user.id::uuid'")], 'gen_p01.py', 'exec'), p01)
js_code, js_parse, sql_stage, GROUP, JS_WHY = (p01[k] for k in ('js_code', 'js_parse', 'sql_stage', 'GROUP', 'JS_WHY'))


def cut(text, start, end):
    """Кусок JS из gen_p01.py: помощники, которые не изменились."""
    return text[text.index(start):text.index(end)].rstrip()


OLD_TR = p01['JS_TRANSLATE']
JS_UZ = cut(OLD_TR, 'function uzLatin(s)', 'function asObject(r)')
JS_HELPERS = cut(OLD_TR, 'function asObject(r)', '// Адрес MyMemory')
JS_PICK = cut(OLD_TR, '// translatedText у MyMemory', 'function viaMyMemory(mode)')

# Переводчики: общий код текста и фото. Ждёт переменные p (стадия prep или txt), dst и errors
JS_TRANSLATORS = JS_WHY + '''

// Узбекскую кириллицу MyMemory не переводит (отвечает пустым), а сайт по умолчанию открыт на ней.
// Переводчикам уходит латиница; в истории остаётся текст, который ввёл пользователь.
''' + JS_UZ + '\n\n' + JS_HELPERS + '''

// Адрес MyMemory. raw — платформа кодирует адрес сама (так на сервере): текст идёт как есть, а знаки,
// ломающие адрес (& # + = { }), заменены похожими широкими; в переводе меняем их обратно.
// encoded — кодируем мы. Исходный язык auto определит сам MyMemory.
var WIDE = {"&": "\\uFF06", "#": "\\uFF03", "+": "\\uFF0B", "=": "\\uFF1D", "{": "\\uFF5B", "}": "\\uFF5D"};
var NARROW = {"\\uFF06": "&", "\\uFF03": "#", "\\uFF0B": "+", "\\uFF1D": "=", "\\uFF5B": "{", "\\uFF5D": "}"};
function mmUrl(mode, q, src) {
    var email = p.mm_email ? String(p.mm_email) : "";
    var from = src === "auto" ? "Autodetect" : src;
    if (mode === "raw") {
        var t = q.replace(/[&#+={}]/g, function (c) { return WIDE[c]; });
        return String(p.mm_url) + "?q=" + t + "&langpair=" + from + "|" + dst + (email ? "&de=" + email : "");
    }
    return String(p.mm_url) + "?q=" + encodeURIComponent(q) + "&langpair=" + from + "%7C" + dst
        + (email ? "&de=" + encodeURIComponent(email) : "");
}

// encoding = true — похоже, что сломалась кодировка адреса: стоит попробовать raw
function mmFail(text, encoding) {
    var e = new Error(text);
    e.encoding = encoding;
    return e;
}

''' + JS_PICK + '''

// {text, source}: source — язык, который определил MyMemory. {same: true} — текст уже на языке перевода
function viaMyMemory(mode, q, src) {
    var r = asObject(http.get(mmUrl(mode, q, src), {"Accept": "application/json"}));
    if (!r) {
        throw mmFail("пустой ответ", false);
    }
    var status = String(r.responseStatus);
    var details = r.responseDetails ? String(r.responseDetails) : "";
    var data = r.responseData || {};
    var best = data.translatedText === null || data.translatedText === undefined ? "" : String(data.translatedText);
    if (/DISTINCT LANGUAGES/i.test(details)) {
        return {same: true};
    }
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
    return {text: t, source: data.detectedLanguage ? String(data.detectedLanguage) : null};
}

// Несколько строк уходят списком: так строки перевода точно совпадут со строками текста
function viaRsVoice(q, src) {
    if (!p.rsv_key || !p.rsv_url) {
        throw new Error("нет ключа или адреса rs-voice");
    }
    var list = q.split("\\n");
    var many = list.length > 1 && !/\\n\\s*\\n/.test(q);
    var r = asObject(http.post(String(p.rsv_url) + "/translate",
        JSON.stringify(many ? {texts: list, source: src, target: dst} : {text: q, source: src, target: dst}),
        {"Authorization": "Bearer " + String(p.rsv_key), "Content-Type": "application/json", "Accept": "application/json"}));
    if (!r) {
        throw new Error("пустой ответ (отказ 4xx платформа отдаёт пустым)");
    }
    if (r.error) {
        throw new Error("rs-voice: " + JSON.stringify(r.error).substring(0, 300));
    }
    var t = many ? (r.translations || []).join("\\n") : (r.translation === null || r.translation === undefined ? "" : String(r.translation));
    if (!t) {
        throw new Error("rs-voice: в ответе нет перевода");
    }
    return {text: t, source: null};
}

// Переводит первый ответивший из очереди providers. null — не смог никто, причины — в errors
function translate(q, src) {
    var mq = p.mm_query ? String(p.mm_query) : "auto";
    var modes = mq === "raw" ? ["raw"] : (mq === "encoded" ? ["encoded"] : ["encoded", "raw"]);
    var order = String(p.providers || "mymemory,rsvoice").split(",");
    var t;
    for (var i = 0; i < order.length; i++) {
        var name = order[i].replace(/^\\s+|\\s+$/g, "");
        if (name === "mymemory") {
            for (var k = 0; k < modes.length; k++) {
                var label = modes[k] === "raw" ? "mymemory_raw" : "mymemory";
                try {
                    t = viaMyMemory(modes[k], q, src);
                    t.provider = label;
                    return t;
                } catch (e) {
                    errors.push({provider: label, detail: why(e)});
                    if (!(e && e.encoding === true)) {
                        break;
                    }
                }
            }
        } else if (name === "rsvoice") {
            try {
                t = viaRsVoice(q, src);
                t.provider = "rsvoice";
                return t;
            } catch (e) {
                errors.push({provider: "rsvoice", detail: why(e)});
            }
        }
    }
    return null;
}'''

JS_TRANSLATE = '''// Перевод текста. prep — стадия 10: проверки и лимиты сделаны там.
// cached — готовый перевод (cached_by: history — из истории пользователя, phrase — из разговорника).
// Иначе переводчики по очереди (настройка providers): переводит первый ответивший.
// Ответ: {text, provider, source, errors} или {reason, errors}; errors запишет стадия 30.
var p = variables.prep;
if (!p) {
    return {reason: "FAILED", errors: [{provider: "platon", detail: "стадия prep пустая"}]};
}
if (p.reason) {
    return {reason: String(p.reason)};
}
if (p.cached !== null && p.cached !== undefined) {
    return {text: String(p.cached), provider: String(p.cached_by || "history")};
}
var dst = String(p.dst);
var errors = [];

TRANSLATORS

var from = String(p.src);
var res = translate(from === "uz" ? uzLatin(String(p.q)) : String(p.q), from);
if (!res) {
    return {reason: "FAILED", errors: errors};
}
if (res.same) {
    return {reason: "SAME_LANG", errors: errors};
}
return {text: res.text, provider: res.provider, source: res.source, errors: errors};'''.replace('TRANSLATORS', JS_TRANSLATORS)

JS_OCR = '''// Текст с фото. prep — стадия 10: проверки, ссылка на фото, ключ и движок OCR.space.
// OCR.space сам забирает фото по открытой ссылке — так же rs-voice забирает запись голоса.
// Ответ: {lines: [{text, x, y, w, h}], errors} или {reason, errors}. Координаты — в пикселях фото.
var p = variables.prep;
if (!p) {
    return {reason: "IMAGE_FAILED", errors: [{provider: "platon", detail: "стадия prep пустая"}]};
}
if (p.reason || p.ready) {
    return {lines: []};
}
if (p.lines) {
    return {lines: JSON.parse(String(p.lines))};
}

WHY

// Рамка строки — по словам: у наклонного текста слова стоят на разной высоте
function box(line) {
    var words = line.Words || [];
    var b = {text: line.LineText === null || line.LineText === undefined ? "" : String(line.LineText)};
    var x2 = 0;
    var y2 = 0;
    for (var i = 0; i < words.length; i++) {
        var w = words[i];
        b.x = i ? Math.min(b.x, w.Left) : w.Left;
        b.y = i ? Math.min(b.y, w.Top) : w.Top;
        x2 = Math.max(x2, w.Left + w.Width);
        y2 = Math.max(y2, w.Top + w.Height);
    }
    if (words.length) {
        b.x = Math.round(b.x);
        b.y = Math.round(b.y);
        b.w = Math.round(x2) - b.x;
        b.h = Math.round(y2) - b.y;
    }
    return b;
}

function read(engine) {
    var r = http.post(String(p.ocr_url), "url=" + encodeURIComponent(String(p.image_url)) + "&filetype=" + String(p.filetype)
        + "&OCREngine=" + engine + "&isOverlayRequired=true&scale=true",
        {"apikey": String(p.ocr_key), "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"});
    if (typeof r === "string") {
        r = JSON.parse(r);
    }
    if (!r) {
        throw new Error("пустой ответ (отказ 4xx платформа отдаёт пустым)");
    }
    var page = r.ParsedResults && r.ParsedResults[0];
    if (r.IsErroredOnProcessing === true || !page) {
        throw new Error("OCR.space: " + JSON.stringify(r.ErrorMessage || r.error || r).substring(0, 300));
    }
    var found = page.TextOverlay && page.TextOverlay.Lines ? page.TextOverlay.Lines : [];
    var lines = [];
    for (var i = 0; i < found.length; i++) {
        lines.push(box(found[i]));
    }
    if (!lines.length && page.ParsedText) {
        var text = String(page.ParsedText).split("\\n");
        for (var k = 0; k < text.length; k++) {
            lines.push({text: text[k]});
        }
    }
    return lines;
}

var errors = [];
var first = Number(p.engine) || 2;
var engines = first === 2 ? [2] : [first, 2];
for (var n = 0; n < engines.length; n++) {
    try {
        return {lines: read(engines[n]), errors: errors};
    } catch (e) {
        errors.push({provider: "ocr" + engines[n], detail: why(e)});
    }
}
return {reason: "IMAGE_FAILED", errors: errors};'''.replace('WHY', JS_WHY)

JS_IMAGE_TR = '''// Перевод строк с фото. txt — стадия 30: строки, язык и переводчики.
// Строки уходят переводчику пачками до 500 символов, через перенос строки: MyMemory его сохраняет, и
// строки перевода встают на свои места.
// Ответ: {lines: [{text, translation, x, y, w, h}], text, provider, source, errors} или {reason, errors}.
var p = variables.txt;
if (!p) {
    return {reason: "FAILED", errors: [{provider: "platon", detail: "стадия txt пустая"}]};
}
if (p.reason || p.ready) {
    return {reason: p.reason ? String(p.reason) : null};
}
var dst = String(p.dst);
var errors = [];

TRANSLATORS

var from = String(p.src);
var lines = JSON.parse(String(p.lines));
var out = [];
var parts = [];
var part = null;
for (var n = 0; n < lines.length; n++) {
    var s = String(lines[n].text).substring(0, 500);
    lines[n].translation = null;
    // Цены, телефоны, время — без букв: переводить нечего
    if (!/[^\\d\\s!-\\/:-@\\[-\\x60{-~№–—«»°€₽]/.test(s)) {
        lines[n].translation = s;
        out[n] = s;
        continue;
    }
    if (from === "uz") {
        s = uzLatin(s);
    }
    if (!part || part.text.length + s.length + 1 > 500) {
        part = {text: s, idx: [n]};
        parts.push(part);
    } else {
        part.text += "\\n" + s;
        part.idx.push(n);
    }
}
var provider = null;
var found = null;
var same = false;
for (var m = 0; m < parts.length; m++) {
    var res = translate(parts[m].text, from);
    if (!res) {
        continue;
    }
    if (res.same) {
        same = true;
        continue;
    }
    provider = provider || res.provider;
    found = found || res.source;
    var got = res.text.split("\\n");
    var idx = parts[m].idx;
    for (var j = 0; j < got.length; j++) {
        got[j] = got[j].replace(/^\\s+|\\s+$/g, "");
    }
    if (got.length === idx.length) {
        for (var g = 0; g < idx.length; g++) {
            lines[idx[g]].translation = got[g];
            out[idx[g]] = got[g];
        }
    } else {
        // Переводчик склеил строки: общий перевод есть, а по строкам его не разложить
        out[idx[0]] = got.join("\\n");
    }
}
if (!provider) {
    return {reason: same ? "SAME_LANG" : "FAILED", errors: errors};
}
var text = [];
for (var q = 0; q < lines.length; q++) {
    if (out[q]) {
        text.push(out[q]);
    }
}
return {lines: lines, text: text.join("\\n"), provider: provider, source: found, errors: errors};'''.replace('TRANSLATORS', JS_TRANSLATORS)

JS_STT = p01['JS_STT'].replace('Ответ: {text, duration} или {reason, error}.',
                               'lang = auto — язык речи определит rs-voice.\n// Ответ: {text, duration, lang} или {reason, error}.')
JS_STT = JS_STT.replace('duration: r.duration || 0};', 'duration: r.duration || 0,\n    lang: r.language ? String(r.language) : null};')
assert JS_STT.count('lang: r.language') == 1 and 'определит rs-voice' in JS_STT, 'стадия stt в gen_p01.py изменилась'

U = '$user.id::uuid'
T = 'v1/ti/translator/'
S = 'project.ti_translator_'

# Новые эндпоинты: (method, path, has_transaction, note). Вход обязателен (bearer), без кэша
NEW = [
    ('POST', T + 'image', False,
     'Переводчик: перевести текст с фото (file_id из хранилища, категория translator_image; source — код или auto; '
     'target; save). OCR.space читает, переводит MyMemory. Ответ — построчно, с координатами'),
    ('POST', T + 'history/clear', True,
     'Переводчик: очистить историю (liked = true — сохранённые; kind — только text или только image)'),
]
# Описания прежних эндпоинтов: новые параметры
NOTES = [
    ('POST', T + 'translate',
     'Переводчик: перевести текст (text; source — код языка из phrases или auto; target; save = false — без истории) и '
     'сохранить в историю. MyMemory, при сбое — rs-voice'),
    ('GET', T + 'history',
     'Переводчик: переводы пользователя (limit, offset; liked = true — только сохранённые; kind — text или image; lang — '
     'код языка; q — поиск)'),
    ('POST', T + 'stt',
     'Переводчик: распознать запись с микрофона (file_id из хранилища, категория translator_voice; lang — код или auto)'),
    ('POST', T + 'tts',
     'Переводчик: озвучить текст (text, lang; voice — male или female) голосом rs-voice. Ответ — mp3 в audio_base64, звук не хранится'),
]
# (method, path, sort, alias, handler, attributes): у новых эндпоинтов — все стадии, у прежних — изменённые
STAGES = [
    ('POST', T + 'translate', 20, 'tr', 'js_eval_handler', js_code(JS_TRANSLATE)),
    ('POST', T + 'translate', 30, 'r', 'sql_select', sql_stage(
        f'select {S}translate_save({U}, :prep.reason::text, :prep.q::text, :prep.src::text,\n'
        '                                           :prep.dst::text, :tr::text, #source::text, #save::text)', 'object')),
    ('GET', T + 'history', 10, 'r', 'sql_select', sql_stage(
        f'select {S}history_list({U}, #liked::text, #limit::text, #offset::text,\n'
        '                                          #kind::text, #lang::text, #q::text)', 'object')),
    ('POST', T + 'stt', 20, 'stt', 'js_eval_handler', js_code(JS_STT)),
    ('POST', T + 'tts', 10, 'prep', 'sql_select', sql_stage(
        f'select * from {S}tts_prepare({U}, #text::text, #lang::text, #voice::text)', 'map')),
    ('POST', T + 'history/clear', 10, 'r', 'sql_select', sql_stage(
        f'select {S}history_clear({U}, #liked::text, #kind::text)', 'object')),
    ('POST', T + 'history/clear', 20, '_body', 'js_eval_handler', js_parse('r')),
    ('POST', T + 'image', 10, 'prep', 'sql_select', sql_stage(
        f'select * from {S}image_prepare({U}, #file_id::text, #source::text, #target::text)', 'map')),
    ('POST', T + 'image', 20, 'ocr', 'js_eval_handler', js_code(JS_OCR)),
    ('POST', T + 'image', 30, 'txt', 'sql_select', sql_stage(
        f'select * from {S}image_text({U}, :prep.reason::text, :prep.ready::text, :prep.src::text,\n'
        '                                             :prep.dst::text, :ocr::text)', 'map')),
    ('POST', T + 'image', 40, 'tr', 'js_eval_handler', js_code(JS_IMAGE_TR)),
    ('POST', T + 'image', 50, 'r', 'sql_select', sql_stage(
        f'select {S}image_save({U}, :txt.reason::text, :txt.ready::text, :prep.fid::text, :txt.src::text,\n'
        '                                        :txt.dst::text, :tr::text, #save::text)', 'object')),
    ('POST', T + 'image', 60, '_body', 'js_eval_handler', js_parse('r')),
]


def q(s):
    return "'" + s.replace("'", "''") + "'"


def rows(items, indent):
    return (',\n' + ' ' * indent).join(items)


new_rows = rows(['(%d, %s, %s, %s, %s)' % (i, q(m), q(p), 'true' if tx else 'false', q(note))
                 for i, (m, p, tx, note) in enumerate(NEW, 1)], 13)
note_rows = rows(['(%s, %s, %s)' % (q(m), q(p), q(note)) for m, p, note in NOTES], 13)
stage_rows = []
for i, (m, p, sort, alias, handler, attrs) in enumerate(STAGES, 1):
    json.loads(attrs)  # JSON валиден
    stage_rows.append('(%d, %s, %s, %d, %s, %s,\n              %s)' % (i, q(m), q(p), sort, q(alias), q(handler), q(attrs)))
stage_rows = rows(stage_rows, 13)

SQL = f"""-- =====================================================================================
-- Platon, 25.12.2026 (P04): переводчик easy-trip — API мобильного приложения.
--
-- Новые эндпоинты (вход обязателен, bearer), группа «{GROUP}»:
--   POST {T}image          перевод с фото: prep → ocr (OCR.space) → txt → tr (MyMemory) → r → _body
--   POST {T}history/clear  очистка истории или сохранённых
-- Новые параметры прежних (старые запросы сайта работают как раньше):
--   translate  source = auto — определить язык; save = false — не писать в историю
--   history    kind = text | image, lang — код языка, q — поиск; в ответе total, kinds, langs
--   stt        lang = auto; в ответе lang — язык речи
--   tts        voice = male | female
-- Новая категория файлов translator_image: jpg, jpeg, png до 1 МБ.
--
-- Коды отказа image: NO_USER, BAD_LANG, SAME_LANG (текст уже на языке перевода), IMAGE_OFF (нет ключа OCR.space
-- или image_enabled = false), IMAGE_FILE (нет такого фото, чужое, не jpg и не png), IMAGE_TOO_BIG, IMAGE_EMPTY
-- (текста на фото нет), IMAGE_FAILED (OCR.space не ответил), IMAGE_BUSY (дневной запас фото на всех),
-- RATE_MINUTE, RATE_DAY, FAILED (не перевели). Подробности сбоев — в microservice:
-- project.ti_translator_errors, kind = 'image'.
--
-- База — platon, после P01, P02 и P03. В microservice до этого — 07-Мобильное-приложение.sql: стадии зовут его
-- функции, без него перевод на сайте перестанет работать.
-- Запуск: DataGrip, консоль на базе platon → весь файл (Ctrl+A, Ctrl+Enter). Повторный запуск ничего не
-- задвоит, а код стадий обновит. P02 и P03 после этого файла не запускать: они вернут прежние стадии.
-- Генератор — tools/gen_p04.py, проверка — tools/emu_mob.py.
-- =====================================================================================

begin;

do
$$
    begin
        if (select count(*)
            from api_endpoints e
            where e.path in ('{T}translate', '{T}history', '{T}stt', '{T}tts')) <> 4 then
            raise exception 'Эндпоинтов переводчика нет: сначала запустите P01, P02 и P03 в этой базе';
        end if;
    end
$$;

-- 1. Новые эндпоинты: id — отрицательные, ниже текущего минимума
insert into api_endpoints (id, state, version, created_at, attributes, method, path, auth_handler,
                           has_transaction, group_by, result_cached_seconds, note)
select (select least(min(id), 0) from api_endpoints) - row_number() over (order by v.ord),
       1, 1, now(), '{{}}', v.method, v.path, 'bearer', v.tx, {q(GROUP)}, 0, v.note
from (values {new_rows}) as v(ord, method, path, tx, note)
where not exists (select 1 from api_endpoints e where e.method = v.method and e.path = v.path);

update api_endpoints e
set note       = v.note,
    updated_at = now()
from (values {note_rows}) as v(method, path, note)
where e.method = v.method
  and e.path = v.path
  and e.note is distinct from v.note;

-- 2. Стадии: новые вставляем, у существующих обновляем код
with s(ord, method, path, sort_order, alias, handler, attributes) as
         (values {stage_rows}),
     x as (select s.*, e.id as endpoint_id from s join api_endpoints e on e.method = s.method and e.path = s.path),
     upd as (
         update api_stages a
             set attributes = x.attributes::json,
                 updated_at = now()
             from x
             where a.endpoint_id = x.endpoint_id
               and a.alias = x.alias
               and a.attributes::jsonb is distinct from x.attributes::jsonb)
insert
into api_stages (id, endpoint_id, sort_order, alias, handler, serialize_result, state, version, created_at, attributes)
select (select least(min(id), 0) from api_stages) - row_number() over (order by x.ord),
       x.endpoint_id, x.sort_order, x.alias, x.handler, true, 1, 1, now(), x.attributes::json
from x
where not exists (select 1 from api_stages a where a.endpoint_id = x.endpoint_id and a.alias = x.alias);

-- 3. Категория файлов для фото: приложение загружает в /file/api/v1/upload/category/translator_image.
--    max_size — в КБ. webp и heic OCR.space не читает
insert into file_categories (id, attributes, created_at, state, version, allowed_extensions, max_size,
                             name1, name2, name3, name4, slug, upload_path)
select (select coalesce(max(id), 0) + 1 from file_categories), '{{}}', now(), 1, 1,
       '{{''jpg'',''jpeg'',''png''}}', 1024,
       'Таржимон: расмлар', 'Переводчик: фото для перевода', 'Tarjimon: rasmlar',
       'Translator: photos', 'translator_image', 'translator_image'
where not exists (select 1 from file_categories c where c.slug = 'translator_image');

commit;

-- Проверка: 8 строк. new_code = true у всех, кроме like и phrases (их стадии не менялись); category = 1
select e.id, e.method, e.path, e.auth_handler, count(s.id) as stages,
       string_agg(s.alias, ' → ' order by s.sort_order) as chain,
       bool_or(coalesce(s.attributes ->> 'sql', s.attributes ->> 'js_eval')
                   ~ '(Autodetect|history_clear|#kind|r[.]language|#voice)') as new_code,
       (select count(*) from file_categories c where c.slug = 'translator_image') as category
from api_endpoints e
         join api_stages s on s.endpoint_id = e.id
where e.path like '{T}%'
group by e.id, e.method, e.path, e.auth_handler
order by e.path, e.method;
"""

with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
    f.write(SQL)
print('written', OUT, 'new endpoints', len(NEW), 'stages', len(STAGES))
