-- =====================================================================================
-- Переводчик easy-trip, миграция 07 (25.12.2026): всё, чего не хватало мобильному приложению.
-- Макет — Figma «Easy trip · Main», страница Ilovalar, раздел Translator.
--
-- Что добавляется:
--   - «Auto Detect»: перевод с source = auto и распознавание речи с lang = auto. Узбекский и русский
--     узнаём сами (ti_translator_guess_lang), остальные языки определяет MyMemory;
--   - «Kamera», «Galereya»: перевод с фото. Фото — в хранилище (категория translator_image), текст с него
--     читает OCR.space по открытой ссылке, ответ — построчно с координатами;
--   - «Tarix», «Saqlanganlar»: дата, вид (текст или фото), поиск, фильтр по языку, счётчики;
--   - «Barchasini tozalash»: очистка истории. Сохранённые переводы при этом остаются в сохранённых;
--   - «Tarixni saqlash» выключен: перевод с save = false в историю не пишется;
--   - «Ovoz turi»: женский голос озвучки (Нозина);
--   - готовая фраза переводится из разговорника, а не через MyMemory.
--
-- Сайт работает как раньше: новые параметры необязательные, а в ответах поля только добавились.
-- Старые стадии Платона с новыми функциями тоже работают, поэтому между 07 и P04 простоя нет.
--
-- Запуск: база microservice, после 01, 02, 04, 05 и 06, весь файл одним прогоном (DataGrip: консоль на
-- microservice, Ctrl+A, Ctrl+Enter). Скрипт сам переходит на роль project. Повторный запуск ничего не
-- задвоит и настройки не сбросит. Потом — P04 в базе platon.
-- 01, 04, 05 и 06 после этого файла не запускать: они вернут старые функции. Если запустили — 07 ещё раз.
--
-- Ключ OCR.space (бесплатный, приходит на почту: https://ocr.space/ocrapi/freekey) — после накатки, со своим
-- значением. В заметки и git не писать. Без ключа всё остальное работает, а камеры нет (phrases.image = false):
--   update project.ti_translator_settings set value = '<ключ>', updated_at = now() where code = 'ocr_api_key';
-- =====================================================================================

begin;
set local lock_timeout = '5s';
set local role project;


-- =====================================================================================
-- 1. Настройки, таблицы
-- =====================================================================================

insert into project.ti_translator_settings (code, value, comment)
values ('tts_voice_female', 'nozina', 'Женский голос rs-voice: озвучка с voice = female'),
       ('image_enabled', 'true', 'Перевод с фото: true / false. Работает только с ключом ocr_api_key'),
       ('ocr_api_key', null, 'Ключ OCR.space: читает текст с фото. Пусто — перевода с фото нет'),
       ('ocr_url', 'https://api.ocr.space/parse/image', 'Адрес распознавания текста на фото'),
       ('image_path_part', '/translator_image/',
        'Кусок пути files.path у фото для перевода (папка категории translator_image). Пусто — не проверять'),
       ('image_max_bytes', '1048576', 'Наибольший размер фото, байт: бесплатный OCR.space берёт до 1 МБ'),
       ('image_max_chars', '1500', 'Сколько символов с одного фото переводим'),
       ('image_per_minute', '6', 'Фото в минуту на пользователя'),
       ('image_per_day', '50', 'Фото в день на пользователя (сутки по Ташкенту)'),
       ('image_total_per_day', '450', 'Фото в день на всех: бесплатный OCR.space — 500 в день с одного адреса')
on conflict (code) do nothing;

alter table project.ti_translator_history
    add column if not exists kind        varchar(10) not null default 'text',
    add column if not exists image_id    varchar(64),
    add column if not exists image_lines jsonb,
    add column if not exists hidden      boolean     not null default false;
comment on column project.ti_translator_history.kind is 'text — перевод текста или голоса, image — перевод с фото';
comment on column project.ti_translator_history.image_id is 'Фото в project.files, только у kind = image';
comment on column project.ti_translator_history.image_lines is 'Строки с фото: [{text, translation, x, y, w, h}], координаты — в пикселях фото';
comment on column project.ti_translator_history.hidden is 'Историю очистили, а перевод сохранён: виден только в сохранённых';

alter table project.ti_translator_history
    drop constraint if exists ti_translator_history_kind_chk,
    drop constraint if exists ti_translator_history_hidden_chk;
alter table project.ti_translator_history
    add constraint ti_translator_history_kind_chk
        check (kind in ('text', 'image') and (kind = 'image') = (image_id is not null)),
    add constraint ti_translator_history_hidden_chk check (not hidden or is_liked);

-- Один и тот же текст бывает и набран, и снят: это две строки истории
drop index if exists project.ti_translator_history_text_uq;
create unique index ti_translator_history_text_uq
    on project.ti_translator_history (user_id, kind, source_lang, target_lang, md5(source_text));

alter table project.ti_translator_usage
    drop constraint if exists ti_translator_usage_kind_chk;
alter table project.ti_translator_usage
    add constraint ti_translator_usage_kind_chk check (kind in ('translate', 'stt', 'tts', 'image'));

do
$$
    begin
        if not exists (select 1
                       from information_schema.columns c
                       where c.table_schema = 'project'
                         and c.table_name = 'ti_translator_languages'
                         and c.column_name = 'ocr_engine') then
            alter table project.ti_translator_languages
                add column ocr_engine smallint not null default 3;
            update project.ti_translator_languages
            set ocr_engine = 2,
                updated_at = now()
            where code in ('uz', 'ru', 'uk', 'be', 'bg', 'sr', 'mk',
                           'en', 'fr', 'it', 'de', 'es', 'pt', 'tr', 'id', 'ms', 'cs', 'da', 'nl', 'no', 'pl', 'ro', 'sv', 'fi',
                           'vi', 'az', 'tk', 'hr', 'bs', 'sk', 'sl', 'hu', 'sq', 'et', 'lv', 'lt', 'is', 'ga', 'cy', 'eu', 'ca',
                           'gl', 'mt', 'af', 'la', 'eo', 'lb', 'sw', 'tl',
                           'zh', 'zh-tw', 'yue', 'ja', 'ko', 'ar', 'th', 'hi', 'mr');
        end if;
    end
$$;
comment on column project.ti_translator_languages.ocr_engine is 'Движок OCR.space для фото на этом языке: 2 — быстрый, 25 000 фото в месяц; 3 — остальные письменности, 1 000 в месяц';


-- =====================================================================================
-- 2. Язык текста
-- =====================================================================================

-- Текст для сравнения: строчные буквы, без знаков и апострофов («Yo‘q!» = «yoq»).
create or replace function project.ti_translator_norm(p_text text)
    returns text
    language sql
    immutable
as
$$
select btrim(regexp_replace(translate(lower(coalesce(p_text, '') collate pg_catalog.pg_c_utf8), '''`´‘’ʻʼ′', ''),
                            '[^[:alnum:]]+', ' ', 'g'))
$$;

-- Код языка от внешнего сервиса (uzn, zh-CN, prs) → код из нашего списка. Не знаем такого — null.
create or replace function project.ti_translator_lang_code(p_raw text)
    returns varchar
    language sql
    stable
as
$$
with r as (select replace(lower(btrim(coalesce(p_raw, ''))), '_', '-') as code),
     m as (select coalesce(v.code, r.code) as code
           from r
                    left join (values ('uzn', 'uz'), ('uzs', 'uz'), ('azj', 'az'), ('azb', 'az'), ('kaz', 'kk'), ('pes', 'fa'), ('prs', 'fa'),
                                      ('arb', 'ar'), ('ars', 'ar'), ('arz', 'ar'), ('ary', 'ar'), ('acm', 'ar'), ('acq', 'ar'), ('aeb', 'ar'),
                                      ('ajp', 'ar'), ('apc', 'ar'), ('nob', 'no'), ('nno', 'no'), ('nb', 'no'), ('nn', 'no'), ('als', 'sq'),
                                      ('lvs', 'lv'), ('ltg', 'lv'), ('ekk', 'et'), ('khk', 'mn'), ('zsm', 'ms'), ('fil', 'tl'), ('iw', 'he'),
                                      ('ydd', 'yi'), ('ji', 'yi'), ('npi', 'ne'), ('ory', 'or'), ('swh', 'sw'), ('plt', 'mg'), ('pbt', 'ps'),
                                      ('gaz', 'om'), ('kmr', 'ku'), ('quy', 'qu'), ('ayr', 'ay'), ('twi', 'ak'), ('cmn', 'zh'),
                                      ('zh-hant', 'zh-tw'), ('zh-hk', 'zh-tw')) v(raw, code) on v.raw = r.code)
select l.code
from m
         join project.ti_translator_languages l on l.code in (m.code, split_part(m.code, '-', 1))
where l.state = 1
order by l.code = m.code desc
limit 1
$$;

-- Язык текста, если он понятен без внешнего сервиса; иначе null — определит MyMemory.
-- Узбекский и русский узнаём сами: на кириллице и на коротких словах MyMemory ошибается («Rahmat» —
-- немецкий, «Плов по-бухарски» — болгарский, «Регистон майдонига…» — таджикский).
-- Слова сравниваем без ў қ ғ ҳ ё: на вывесках OCR читает их как у к г х е.
create or replace function project.ti_translator_guess_lang(p_text text)
    returns varchar
    language plpgsql
    stable
as
$$
declare
    t      text   := lower(coalesce(p_text, '') collate pg_catalog.pg_c_utf8);
    n      text   := project.ti_translator_norm(p_text);
    w      text[] := string_to_array(translate(n, 'ўқғҳё', 'укгхе'), ' ');
    v_lang varchar;
begin
    if length(regexp_replace(t, '[^а-яёўқғҳ]', '', 'g')) > length(regexp_replace(t, '[^a-z]', '', 'g')) then
        -- Казахский, киргизский, украинский, сербский и другие: у них свои буквы
        if t ~ '[әөүұһҗңіїєґјљњћђџѓќѕӣӯҷ]' or w && array ['аст', 'чанд', 'кучо', 'лутфан', 'барои', 'мехохам'] then
            null;
        elsif t ~ '[ўқғҳ]' or n ~ '(нинг|моқда|япти|ларни|ларга)( |$)'
            or w && array ['салом', 'ассалому', 'алайкум', 'рахмат', 'хайр', 'илтимос', 'кечирасиз', 'кандай', 'качон', 'каерда',
                'каерга', 'нима', 'нархи', 'неча', 'керак', 'мумкин', 'борми', 'йук', 'яхши', 'яхшимисиз', 'мехмонхона',
                'дорихона', 'касалхона', 'ошхона', 'чойхона', 'хозир', 'менга', 'сизга', 'бизга', 'булади', 'булса',
                'учун', 'билан', 'эмас', 'жуда', 'вакти', 'кучаси', 'томонда', 'кирманг', 'чикиш', 'кириш', 'очик',
                'епик', 'хурматли', 'мехмонлар', 'келибсиз', 'диккат', 'эшик', 'ишлаймиз', 'навбат'] then
            return 'uz';
        elsif w && array ['что', 'это', 'где', 'сколько', 'спасибо', 'пожалуйста', 'здравствуйте', 'привет', 'можно', 'нужно', 'есть',
            'меня', 'мне', 'вы', 'еще', 'или', 'чтобы', 'когда', 'если', 'очень', 'хочу', 'стоит', 'меню', 'вход', 'выход',
            'цена', 'руб', 'работы', 'нет', 'для', 'без', 'не', 'улица', 'аптека', 'касса', 'туалет', 'закрыто', 'открыто'] then
            return 'ru';
        end if;
    elsif t ~ '[og][‘ʻ][a-z]' or (t ~ '[og][''’`´][a-z]' and t ~ 'q([^u]|$)')
        or w && array ['salom', 'assalomu', 'alaykum', 'rahmat', 'raxmat', 'xayr', 'iltimos', 'kechirasiz', 'qancha', 'qanday', 'qachon',
            'qayerda', 'qayerga', 'nima', 'narxi', 'necha', 'kerak', 'mumkin', 'bormi', 'yoq', 'yaxshi', 'yaxshimisiz',
            'mehmonxona', 'dorixona', 'kasalxona', 'bozor', 'oshxona', 'choyxona', 'hozir', 'menga', 'sizga', 'bizga',
            'boladi', 'bolsa', 'uchun', 'bilan', 'emas', 'juda', 'vaqti', 'kochasi', 'tomonda', 'kirmang', 'chiqish',
            'kirish', 'ochiq', 'yopiq', 'hurmatli', 'mehmonlar', 'kelibsiz', 'diqqat', 'eshik', 'navbat'] then
        return 'uz';
    end if;

    -- Готовая фраза: её язык известен точно. После своих правил: «Рахмат» есть и у киргизов, но здесь это узбекский
    if length(n) between 1 and 100 then
        select x.lang
        into v_lang
        from project.ti_translator_phrases p
                 cross join lateral jsonb_each_text(p.texts) x(lang, phrase)
                 left join project.ti_translator_languages l on l.code = x.lang
        where p.state = 1
          and abs(length(x.phrase) - length(p_text)) <= 6
          and project.ti_translator_norm(x.phrase) = n
        order by l.popular_order nulls last
        limit 1;
    end if;
    return v_lang;
end
$$;

-- Язык, который определил внешний сервис, — нашим кодом. Русский текст из пары слов MyMemory часто
-- называет болгарским или украинским, хотя переводит верно: нет чужих букв и слов — это русский.
create or replace function project.ti_translator_detected_lang(p_text text, p_raw text)
    returns varchar
    language sql
    stable
as
$$
select case
           when c.code in ('bg', 'mk', 'be', 'uk')
               and t.s !~ '[іїєґўјљњћђџѓќѕ]' and t.s !~ '[бвгджзклмнпрстфхцчшщ]ъ[бвгджзклмнпрстфхцчшщ]'
               and not string_to_array(project.ti_translator_norm(p_text), ' ') && array ['колко', 'моля', 'какво', 'той', 'тя', 'съм']
               then 'ru'
           else c.code
           end
from (select project.ti_translator_lang_code(p_raw) as code) c
         cross join (select lower(coalesce(p_text, '') collate pg_catalog.pg_c_utf8) as s) t
$$;

-- Переводчики для пары: rs-voice — только если знает оба языка, а исходный уже известен.
create or replace function project.ti_translator_providers(p_src varchar, p_dst varchar)
    returns text
    language sql
    stable
as
$$
select coalesce(nullif(string_agg(x.name, ',' order by x.n), ''), 'none')
from unnest(string_to_array(replace(coalesce(project.ti_translator_setting('providers'), 'mymemory,rsvoice'), ' ', ''), ','))
         with ordinality x(name, n)
where x.name <> 'rsvoice'
   or (select count(*) from project.ti_translator_languages l where l.code in (p_src, p_dst) and l.state = 1 and l.rsvoice) = 2
$$;


-- =====================================================================================
-- 3. Перевод: POST v1/ti/translator/translate
-- =====================================================================================

-- Строка истории для ответа. translated_at — когда переводили последний раз, по нему порядок истории.
create or replace function project.ti_translator_history_json(h project.ti_translator_history)
    returns jsonb
    language sql
    stable
as
$$
select jsonb_build_object('id', h.id, 'kind', h.kind, 'source', h.source_lang, 'target', h.target_lang,
                          'source_text', h.source_text, 'translated_text', h.translated_text,
                          'provider', h.provider, 'is_liked', h.is_liked,
                          'translated_at', to_char(h.updated_at at time zone 'Asia/Tashkent', 'YYYY-MM-DD"T"HH24:MI:SS') || '+05:00',
                          'image_url', project.ti_translator_setting('file_public_url') || h.image_id)
$$;

-- Лишние строки истории: обычных держим history_keep последних, сохранённые не трогаем.
create or replace function project.ti_translator_history_trim(p_user uuid)
    returns void
    language sql
as
$$
delete
from project.ti_translator_history t
where t.id in (select x.id
               from project.ti_translator_history x
               where x.user_id = p_user
                 and not x.is_liked
               order by x.updated_at desc
               offset project.ti_translator_setting_int('history_keep', 50))
$$;

-- Параметр save: не передан — сохраняем.
create or replace function project.ti_translator_save_flag(p_save text)
    returns boolean
    language sql
    immutable
as
$$
select btrim(coalesce(p_save, '')) = '' or project.ti_translator_flag(p_save)
$$;

-- Стадия 10. Проверки, лимиты и всё, что нужно JS-стадии: адреса, ключи, порядок переводчиков.
-- src = auto — язык определит MyMemory. cached — готовый перевод: тогда внешние сервисы не нужны,
-- cached_by — откуда он: history (история пользователя) или phrase (разговорник).
-- Ключи уходят только в JS-стадию, в ответ клиенту не попадают (ответ собирает стадия 30).
drop function if exists project.ti_translator_translate_prepare(uuid, text, text, text);
create function project.ti_translator_translate_prepare(p_user uuid, p_text text, p_source text, p_target text)
    returns table
            (
                reason    varchar,
                q         text,
                src       varchar,
                dst       varchar,
                cached    text,
                cached_by varchar,
                providers text,
                mm_url    text,
                mm_email  text,
                mm_query  text,
                rsv_url   text,
                rsv_key   text
            )
    language plpgsql
as
$$
declare
    v_text text    := btrim(replace(coalesce(p_text, ''), E'\r\n', E'\n'), E' \t\r\n');
    v_src  varchar := lower(btrim(coalesce(p_source, '')));
    v_dst  varchar := lower(btrim(coalesce(p_target, '')));
begin
    if p_user is null then
        reason := 'NO_USER';
        return next;
        return;
    end if;
    if exists (select 1
               from (values (case when v_src = 'auto' then v_dst else v_src end), (v_dst)) v(code)
                        left join project.ti_translator_languages l on l.code = v.code and l.state = 1
               where l.code is null) then
        reason := 'BAD_LANG';
        return next;
        return;
    end if;
    if v_src = v_dst then
        reason := 'SAME_LANG';
        return next;
        return;
    end if;
    if v_text = '' then
        reason := 'EMPTY';
        return next;
        return;
    end if;
    if length(v_text) > project.ti_translator_setting_int('max_text_length', 500) then
        reason := 'TOO_LONG';
        return next;
        return;
    end if;
    if v_src = 'auto' then
        v_src := coalesce(project.ti_translator_guess_lang(v_text), 'auto');
        if v_src = v_dst then
            reason := 'SAME_LANG';
            src := v_src;
            return next;
            return;
        end if;
    end if;

    reason := project.ti_translator_usage_hit(p_user, 'translate', length(v_text),
                                              project.ti_translator_setting_int('translate_per_minute', 30),
                                              project.ti_translator_setting_int('translate_per_day', 500));
    if reason is not null then
        return next;
        return;
    end if;

    q := v_text;
    dst := v_dst;
    select h.translated_text, h.source_lang, 'history'
    into cached, src, cached_by
    from project.ti_translator_history h
    where h.user_id = p_user
      and h.kind = 'text'
      and (v_src = 'auto' or h.source_lang = v_src)
      and h.target_lang = v_dst
      and md5(h.source_text) = md5(v_text)
      and h.source_text = v_text
    order by h.updated_at desc
    limit 1;
    if cached is null then
        src := v_src;
        select p.texts ->> v_dst, 'phrase'
        into cached, cached_by
        from project.ti_translator_phrases p
        where p.state = 1
          and p.texts ->> v_dst is not null
          and project.ti_translator_norm(p.texts ->> v_src) = project.ti_translator_norm(v_text)
        order by p.sort_order
        limit 1;
    end if;

    providers := project.ti_translator_providers(src, dst);
    mm_url := project.ti_translator_setting('mymemory_url');
    mm_email := project.ti_translator_setting('mymemory_email');
    mm_query := coalesce(project.ti_translator_setting('mymemory_query'), 'auto');
    rsv_url := project.ti_translator_setting('rsvoice_url');
    rsv_key := project.ti_translator_setting('rsvoice_api_key');
    return next;
end
$$;

-- Стадия 30. Сохранить перевод в историю и собрать ответ.
-- p_tr — ответ JS-стадии: {text, provider, source, errors} или {reason, errors}; source — язык, который
-- определил MyMemory (при src = auto). p_asked — какой source просил клиент. p_save = false — в историю не писать.
-- Строка истории одна на текст и пару языков. Пока человек дописывает фразу (новый текст
-- продолжает прежний или наоборот, прошло меньше 2 минут), переписывается последняя строка, а
-- не добавляется новая: иначе «Regis», «Registon», «Registon maydoniga…» легли бы тремя строками.
drop function if exists project.ti_translator_translate_save(uuid, text, text, text, text, text);
create or replace function project.ti_translator_translate_save(p_user uuid, p_reason text, p_text text,
                                                               p_source text, p_target text, p_tr text,
                                                               p_asked text default null, p_save text default null)
    returns jsonb
    language plpgsql
as
$$
declare
    v_tr       jsonb;
    v_out      text;
    v_src      varchar(10);
    v_provider varchar(20);
    v_auto     boolean := lower(btrim(coalesce(p_asked, ''))) = 'auto';
    v_save     boolean := project.ti_translator_save_flag(p_save);
    h          project.ti_translator_history;
begin
    if p_reason is not null then
        return jsonb_build_object('reason', p_reason)
                   || case when p_source is null then '{}'::jsonb else jsonb_build_object('source', p_source) end;
    end if;
    if p_user is null or p_text is null or p_source is null or p_target is null then
        return jsonb_build_object('reason', 'FAILED');
    end if;

    begin
        v_tr := p_tr::jsonb;
    exception
        when others then
            v_tr := null;
    end;
    if v_tr is null or jsonb_typeof(v_tr) <> 'object' then
        insert into project.ti_translator_errors (user_id, kind, provider, detail)
        values (p_user, 'translate', 'platon', 'ответ JS-стадии не объект: ' || left(coalesce(p_tr, 'null'), 1900));
        return jsonb_build_object('reason', 'FAILED');
    end if;
    perform project.ti_translator_log_errors(p_user, 'translate', v_tr -> 'errors');
    if v_tr ->> 'reason' is not null then
        return jsonb_build_object('reason', left(v_tr ->> 'reason', 30))
                   || case when v_tr ->> 'reason' = 'SAME_LANG' then jsonb_build_object('source', p_target) else '{}'::jsonb end;
    end if;

    v_out := left(btrim(coalesce(v_tr ->> 'text', ''), E' \t\r\n'), 5000);
    v_provider := left(coalesce(v_tr ->> 'provider', 'unknown'), 20);
    if v_out = '' then
        return jsonb_build_object('reason', 'FAILED');
    end if;
    v_src := p_source;
    if p_source = 'auto' then
        -- Языка нет в нашем списке — отдаём код сервиса как есть
        v_src := coalesce(project.ti_translator_detected_lang(p_text, v_tr ->> 'source'),
                          left(lower(nullif(btrim(v_tr ->> 'source'), '')), 10), 'auto');
        if v_src = p_target then
            return jsonb_build_object('reason', 'SAME_LANG', 'source', v_src);
        end if;
    end if;

    -- 1. Тот же текст той же парой — поднять наверх (перевод из истории не переписываем)
    if v_save then
        update project.ti_translator_history t
        set updated_at      = now(),
            hidden          = false,
            translated_text = case when v_provider = 'history' then t.translated_text else v_out end,
            provider        = case when v_provider = 'history' then t.provider else v_provider end
        where t.user_id = p_user
          and t.kind = 'text'
          and t.source_lang = v_src
          and t.target_lang = p_target
          and md5(t.source_text) = md5(p_text)
          and t.source_text = p_text
        returning * into h;
    else
        select *
        into h
        from project.ti_translator_history t
        where t.user_id = p_user
          and t.kind = 'text'
          and t.source_lang = v_src
          and t.target_lang = p_target
          and md5(t.source_text) = md5(p_text)
          and t.source_text = p_text;
        if h.id is null then
            h.kind := 'text';
            h.source_lang := v_src;
            h.target_lang := p_target;
            h.source_text := p_text;
            h.translated_text := v_out;
            h.provider := v_provider;
            h.is_liked := false;
            h.updated_at := now();
        end if;
        return jsonb_build_object('reason', null) || project.ti_translator_history_json(h);
    end if;

    -- 2. Черновик: последняя строка пользователя, если фраза её продолжает. При автоопределении язык
    --    по ходу набора уточняется: «Reg» — английский, «Registon maydoniga» — уже узбекский
    if h.id is null and v_provider <> 'history' then
        update project.ti_translator_history t
        set source_lang     = v_src,
            source_text     = p_text,
            translated_text = v_out,
            provider        = v_provider,
            updated_at      = now()
        where t.id = (select x.id
                      from project.ti_translator_history x
                      where x.user_id = p_user
                        and not x.hidden
                      order by x.updated_at desc
                      limit 1)
          and t.kind = 'text'
          and (t.source_lang = v_src or v_auto)
          and t.target_lang = p_target
          and not t.is_liked
          and t.updated_at > now() - interval '2 minutes'
          and (left(p_text, length(t.source_text)) = t.source_text or left(t.source_text, length(p_text)) = p_text)
        returning * into h;
    end if;

    -- 3. Новая строка
    if h.id is null then
        insert into project.ti_translator_history (user_id, source_lang, target_lang, source_text, translated_text, provider)
        values (p_user, v_src, p_target, p_text, v_out, v_provider)
        on conflict (user_id, kind, source_lang, target_lang, md5(source_text)) do update
            set translated_text = excluded.translated_text,
                provider        = excluded.provider,
                hidden          = false,
                updated_at      = now()
        returning * into h;
    end if;

    perform project.ti_translator_history_trim(p_user);
    return jsonb_build_object('reason', null) || project.ti_translator_history_json(h);
end
$$;


-- =====================================================================================
-- 4. История: GET v1/ti/translator/history, POST …/history/clear, POST …/like
-- =====================================================================================

-- {items, has_more, total, kinds, langs}. p_liked — только сохранённые (порядок — когда сохранили).
-- total — сколько строк подходит под фильтры. kinds — сколько текстов и фото во вкладке.
-- langs — языки вкладки (и исходные, и целевые) для кнопок-фильтров, с числом строк.
drop function if exists project.ti_translator_history_list(uuid, text, text, text);
create or replace function project.ti_translator_history_list(p_user uuid, p_liked text, p_limit text, p_offset text,
                                                             p_kind text default null, p_lang text default null,
                                                             p_q text default null)
    returns jsonb
    language plpgsql
    stable
as
$$
declare
    v_liked  boolean := project.ti_translator_flag(p_liked);
    v_limit  integer := case when btrim(coalesce(p_limit, '')) ~ '^\d{1,3}$' then least(greatest(btrim(p_limit)::integer, 1), 50) else 10 end;
    v_offset integer := case when btrim(coalesce(p_offset, '')) ~ '^\d{1,5}$' then btrim(p_offset)::integer else 0 end;
    v_kind   varchar := nullif(lower(btrim(coalesce(p_kind, ''))), '');
    v_lang   varchar := nullif(lower(btrim(coalesce(p_lang, ''))), '');
    v_q      text    := nullif(project.ti_translator_norm(p_q), '');
    v_out    jsonb;
begin
    if p_user is null then
        return jsonb_build_object('reason', 'NO_USER', 'items', '[]'::jsonb, 'has_more', false);
    end if;

    with tab as (select h
                 from project.ti_translator_history h
                 where h.user_id = p_user
                   and case when v_liked then h.is_liked else not h.hidden end),
         of_kind as (select t.h
                     from tab t
                     where v_kind is null
                        or (t.h).kind = v_kind),
         found as (select k.h,
                          row_number() over (order by case when v_liked then (k.h).liked_at else (k.h).updated_at end desc, (k.h).id) as n
                   from of_kind k
                   where (v_lang is null or v_lang in ((k.h).source_lang, (k.h).target_lang))
                     and (v_q is null
                       or strpos(project.ti_translator_norm((k.h).source_text), v_q) > 0
                       or strpos(project.ti_translator_norm((k.h).translated_text), v_q) > 0))
    select jsonb_build_object(
                   'reason', null,
                   'items', (select coalesce(jsonb_agg(project.ti_translator_history_json(f.h) order by f.n), '[]'::jsonb)
                             from found f
                             where f.n > v_offset
                               and f.n <= v_offset + v_limit),
                   'has_more', (select count(*) from found) > v_offset + v_limit,
                   'total', (select count(*) from found),
                   'kinds', (select jsonb_build_object('text', count(*) filter (where (t.h).kind = 'text'),
                                                       'image', count(*) filter (where (t.h).kind = 'image'))
                             from tab t),
                   'langs', (select coalesce(jsonb_agg(jsonb_build_object('code', l.code, 'total', l.total)
                                                       order by l.total desc, l.code), '[]'::jsonb)
                             from (select x.code, count(*) as total
                                   from of_kind k
                                            cross join lateral (values ((k.h).source_lang), ((k.h).target_lang)) x(code)
                                   group by x.code) l))
    into v_out;
    return v_out;
end
$$;

-- Очистить историю («Barchasini tozalash») или, с p_liked, — сохранённые. p_kind — только тексты или только фото.
-- Из истории сохранённые переводы пропадают, а в сохранённых остаются (hidden). Сняли сохранённые —
-- в истории они остаются, кроме уже убранных оттуда. deleted — сколько строк ушло из вкладки.
create or replace function project.ti_translator_history_clear(p_user uuid, p_liked text, p_kind text)
    returns jsonb
    language plpgsql
as
$$
declare
    v_liked boolean := project.ti_translator_flag(p_liked);
    v_kind  varchar := nullif(lower(btrim(coalesce(p_kind, ''))), '');
    v_gone  integer;
    v_kept  integer;
begin
    if p_user is null then
        return jsonb_build_object('reason', 'NO_USER');
    end if;

    delete
    from project.ti_translator_history t
    where t.user_id = p_user
      and (v_kind is null or t.kind = v_kind)
      and case when v_liked then t.hidden else not t.is_liked end;
    get diagnostics v_gone = row_count;

    if v_liked then
        update project.ti_translator_history t
        set is_liked = false,
            liked_at = null
        where t.user_id = p_user
          and t.is_liked
          and (v_kind is null or t.kind = v_kind);
        get diagnostics v_kept = row_count;
        perform project.ti_translator_history_trim(p_user);
    else
        update project.ti_translator_history t
        set hidden = true
        where t.user_id = p_user
          and not t.hidden
          and (v_kind is null or t.kind = v_kind);
        get diagnostics v_kept = row_count;
    end if;
    return jsonb_build_object('reason', null, 'deleted', v_gone + v_kept);
end
$$;

-- Сохранить («Saqlash») или убрать из сохранённых. Чужую строку не найдёт. Убрали то, чего в истории
-- уже нет (её очистили), — строка удаляется совсем.
create or replace function project.ti_translator_like(p_user uuid, p_id text, p_liked text)
    returns jsonb
    language plpgsql
as
$$
declare
    v_liked boolean := project.ti_translator_flag(p_liked);
    v_max   integer := project.ti_translator_setting_int('liked_max', 200);
    h       project.ti_translator_history;
begin
    if p_user is null then
        return jsonb_build_object('reason', 'NO_USER');
    end if;
    if btrim(coalesce(p_id, '')) !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
        return jsonb_build_object('reason', 'NOT_FOUND');
    end if;

    select *
    into h
    from project.ti_translator_history t
    where t.id = btrim(p_id)::uuid
      and t.user_id = p_user
        for update;
    if h.id is null then
        return jsonb_build_object('reason', 'NOT_FOUND');
    end if;

    if v_liked and not h.is_liked
        and (select count(*) from project.ti_translator_history t where t.user_id = p_user and t.is_liked) >= v_max then
        return jsonb_build_object('reason', 'LIKED_LIMIT', 'limit', v_max);
    end if;

    if not v_liked and h.hidden then
        delete from project.ti_translator_history t where t.id = h.id;
    else
        update project.ti_translator_history t
        set is_liked = v_liked,
            liked_at = case when v_liked then coalesce(t.liked_at, now()) end
        where t.id = h.id;
    end if;
    return jsonb_build_object('reason', null, 'id', h.id, 'is_liked', v_liked);
end
$$;


-- =====================================================================================
-- 5. Голос: POST v1/ti/translator/stt и …/tts
-- =====================================================================================

-- Стадия 10. Отличие от 05: lang = auto — язык речи определит rs-voice (из тех, что он распознаёт).
create or replace function project.ti_translator_stt_prepare(p_user uuid, p_file_id text, p_lang text)
    returns table
            (
                reason    varchar,
                lang      varchar,
                audio_url text,
                rsv_url   text,
                rsv_key   text
            )
    language plpgsql
as
$$
declare
    v_lang  varchar := lower(btrim(coalesce(p_lang, '')));
    v_day   date    := (now() at time zone 'Asia/Tashkent')::date;
    v_user  numeric;
    v_total numeric;
    f       project.files;
begin
    if p_user is null then
        reason := 'NO_USER';
        return next;
        return;
    end if;
    if v_lang <> 'auto' and not exists (select 1
                                        from project.ti_translator_languages l
                                        where l.code = v_lang
                                          and l.state = 1
                                          and l.stt) then
        reason := 'BAD_LANG';
        return next;
        return;
    end if;
    if project.ti_translator_setting('rsvoice_api_key') is null
        or not project.ti_translator_flag(project.ti_translator_setting('stt_enabled')) then
        reason := 'STT_OFF';
        return next;
        return;
    end if;
    if btrim(coalesce(p_file_id, '')) !~ '^[0-9A-Za-z_-]{8,64}$' then
        reason := 'STT_FILE';
        return next;
        return;
    end if;

    -- Чужая, не звук, не из папки записей или уже распознавалась
    f := project.ti_translator_voice_file(p_user, p_file_id);
    if f.id is null or exists (select 1 from project.ti_translator_stt_log l where l.file_id = f.id) then
        reason := 'STT_FILE';
        return next;
        return;
    end if;
    if coalesce(f.size, 0) > project.ti_translator_setting_int('stt_max_bytes', 1048576) then
        reason := 'STT_TOO_BIG';
        return next;
        return;
    end if;

    select coalesce(sum(u.seconds) filter (where u.user_id = p_user), 0), coalesce(sum(u.seconds), 0)
    into v_user, v_total
    from project.ti_translator_usage u
    where u.day = v_day
      and u.kind = 'stt';
    if v_user >= project.ti_translator_setting_int('stt_user_seconds_per_day', 600) then
        reason := 'RATE_DAY';
        return next;
        return;
    end if;
    if v_total >= project.ti_translator_setting_int('stt_total_seconds_per_day', 7200) then
        reason := 'STT_BUSY';
        return next;
        return;
    end if;

    reason := project.ti_translator_usage_hit(p_user, 'stt', 0,
                                              project.ti_translator_setting_int('stt_per_minute', 6),
                                              project.ti_translator_setting_int('stt_per_day', 60));
    if reason is not null then
        return next;
        return;
    end if;

    -- Занять запись. Если два запроса пришли с одной записью одновременно, распознаёт первый
    insert into project.ti_translator_stt_log (file_id, user_id, lang)
    values (f.id, p_user, v_lang)
    on conflict (file_id) do nothing;
    if not found then
        reason := 'STT_FILE';
        return next;
        return;
    end if;

    lang := v_lang;
    audio_url := coalesce(project.ti_translator_setting('file_public_url'), '') || f.id;
    rsv_url := project.ti_translator_setting('rsvoice_url');
    rsv_key := project.ti_translator_setting('rsvoice_api_key');
    return next;
end
$$;

-- Стадия 30. Учесть секунды речи, записать итог в журнал, собрать ответ {reason, text, lang}.
-- p_reason — отказ стадии 10. Тогда журнал не трогаем: этот запрос запись не занимал.
-- p_stt — ответ JS-стадии: {text, duration, lang} или {reason, error}. lang — язык, на котором говорили.
create or replace function project.ti_translator_stt_finish(p_user uuid, p_file_id text, p_reason text, p_stt text)
    returns jsonb
    language plpgsql
as
$$
declare
    v        jsonb;
    v_text   text    := '';
    v_sec    numeric := 0;
    v_lang   varchar;
    v_reason text;
    f        project.files;
begin
    -- Своя запись получает state = 0, как после v1/image/delete. Свежие записи хранилище и так
    -- создаёт с 0. От скачивания по открытой ссылке это не защищает.
    if p_user is not null and btrim(coalesce(p_file_id, '')) <> '' then
        f := project.ti_translator_voice_file(p_user, p_file_id);
        if f.id is not null and f.state is distinct from 0 then
            update project.files t
            set state      = 0,
                updated_by = p_user,
                updated_at = localtimestamp
            where t.id = f.id;
        end if;
    end if;

    if p_reason is not null then
        return jsonb_build_object('reason', p_reason);
    end if;

    begin
        v := p_stt::jsonb;
    exception
        when others then
            v := null;
    end;
    if v is null or jsonb_typeof(v) <> 'object' then
        insert into project.ti_translator_errors (user_id, kind, provider, detail)
        values (p_user, 'stt', 'platon', 'ответ JS-стадии не объект: ' || left(coalesce(p_stt, 'null'), 1900));
        v_reason := 'STT_FAILED';
    else
        v_sec := case when v ->> 'duration' ~ '^\d{1,6}(\.\d+)?$' then round((v ->> 'duration')::numeric, 1) else 0 end;
        if v_sec > 0 then
            update project.ti_translator_usage u
            set seconds = u.seconds + v_sec
            where u.user_id = p_user
              and u.kind = 'stt'
              and u.day = (now() at time zone 'Asia/Tashkent')::date;
        end if;
        if v ->> 'reason' is not null then
            insert into project.ti_translator_errors (user_id, kind, provider, detail)
            values (p_user, 'stt', 'rsvoice', left(coalesce(v ->> 'error', v ->> 'reason'), 2000));
            v_reason := left(v ->> 'reason', 30);
        else
            v_text := btrim(coalesce(v ->> 'text', ''), E' \t\r\n');
            if v_text = '' then
                v_reason := 'STT_EMPTY';
            end if;
        end if;
    end if;

    update project.ti_translator_stt_log l
    set finished_at = now(),
        reason      = v_reason,
        seconds     = v_sec
    where l.file_id = btrim(p_file_id)
      and l.user_id = p_user
      and l.finished_at is null
    returning l.lang into v_lang;

    if v_reason is not null then
        return jsonb_build_object('reason', v_reason);
    end if;
    if v_lang = 'auto' then
        v_lang := coalesce(project.ti_translator_lang_code(v ->> 'lang'), project.ti_translator_guess_lang(v_text));
    end if;
    return jsonb_build_object('reason', null, 'lang', v_lang,
                              'text', left(v_text, project.ti_translator_setting_int('max_text_length', 500)));
end
$$;

-- Стадия 10. Отличие от 06: p_voice = female — женский голос. Пусто и всё остальное — мужской.
drop function if exists project.ti_translator_tts_prepare(uuid, text, text);
create or replace function project.ti_translator_tts_prepare(p_user uuid, p_text text, p_lang text, p_voice text default null)
    returns table
            (
                reason  varchar,
                q       text,
                lang    varchar,
                voice   varchar,
                rsv_url text,
                tts_url text,
                rsv_key text
            )
    language plpgsql
as
$$
declare
    v_text  text    := btrim(coalesce(p_text, ''), E' \t\r\n');
    v_lang  varchar := lower(btrim(coalesce(p_lang, '')));
    v_total bigint;
begin
    if p_user is null then
        reason := 'NO_USER';
        return next;
        return;
    end if;
    if project.ti_translator_setting('rsvoice_api_key') is null
        or not project.ti_translator_flag(project.ti_translator_setting('tts_enabled')) then
        reason := 'TTS_OFF';
        return next;
        return;
    end if;
    if not exists (select 1
                   from project.ti_translator_languages l
                   where l.code = v_lang
                     and l.state = 1
                     and l.tts) then
        reason := 'TTS_LANG';
        return next;
        return;
    end if;
    if v_text = '' then
        reason := 'EMPTY';
        return next;
        return;
    end if;
    if length(v_text) > project.ti_translator_setting_int('tts_max_length', 1500) then
        reason := 'TOO_LONG';
        return next;
        return;
    end if;

    select coalesce(sum(u.chars), 0)
    into v_total
    from project.ti_translator_usage u
    where u.day = (now() at time zone 'Asia/Tashkent')::date
      and u.kind = 'tts';
    if v_total >= project.ti_translator_setting_int('tts_total_chars_per_day', 50000) then
        reason := 'TTS_BUSY';
        return next;
        return;
    end if;

    reason := project.ti_translator_usage_hit(p_user, 'tts', length(v_text),
                                              project.ti_translator_setting_int('tts_per_minute', 20),
                                              project.ti_translator_setting_int('tts_per_day', 200));
    if reason is not null then
        return next;
        return;
    end if;

    q := v_text;
    lang := v_lang;
    voice := coalesce(case when lower(btrim(p_voice)) = 'female' then project.ti_translator_setting('tts_voice_female') end,
                      project.ti_translator_setting('tts_voice'), 'otabek');
    rsv_url := project.ti_translator_setting('rsvoice_url');
    tts_url := coalesce(project.ti_translator_setting('rsvoice_tts_url'), rsv_url || '/tts');
    rsv_key := project.ti_translator_setting('rsvoice_api_key');
    return next;
end
$$;


-- =====================================================================================
-- 6. Фото: POST v1/ti/translator/image
-- =====================================================================================
-- Приложение кладёт фото в хранилище (категория translator_image) и присылает его id. Стадии:
-- prep (проверки) → ocr (JS: OCR.space) → txt (строки, язык) → tr (JS: перевод) → r (история, ответ).

-- Стадия 10. ready — это фото на этот язык уже переводили: внешние сервисы не нужны.
-- lines — строки с этого фото, если его уже читали (переводят на другой язык): OCR не нужен.
create or replace function project.ti_translator_image_prepare(p_user uuid, p_file_id text, p_source text, p_target text)
    returns table
            (
                reason    varchar,
                src       varchar,
                dst       varchar,
                fid       varchar,
                ready     varchar,
                lines     text,
                image_url text,
                filetype  varchar,
                engine    smallint,
                ocr_url   text,
                ocr_key   text
            )
    language plpgsql
as
$$
declare
    v_src varchar := lower(btrim(coalesce(p_source, '')));
    v_dst varchar := lower(btrim(coalesce(p_target, '')));
    f     project.files;
begin
    if p_user is null then
        reason := 'NO_USER';
        return next;
        return;
    end if;
    if exists (select 1
               from (values (case when v_src = 'auto' then v_dst else v_src end), (v_dst)) v(code)
                        left join project.ti_translator_languages l on l.code = v.code and l.state = 1
               where l.code is null) then
        reason := 'BAD_LANG';
        return next;
        return;
    end if;
    if v_src = v_dst then
        reason := 'SAME_LANG';
        return next;
        return;
    end if;
    if project.ti_translator_setting('ocr_api_key') is null
        or not project.ti_translator_flag(project.ti_translator_setting('image_enabled')) then
        reason := 'IMAGE_OFF';
        return next;
        return;
    end if;

    -- Своё фото из папки переводчика. state не смотрим: хранилище создаёт файл с state = 0
    select x.*
    into f
    from project.files x
    where x.id = btrim(p_file_id)
      and x.created_by = p_user
      and lower(x.extension) in ('jpg', 'jpeg', 'png')
      and (project.ti_translator_setting('image_path_part') is null
        or strpos(x.path, project.ti_translator_setting('image_path_part')) > 0);
    if f.id is null then
        reason := 'IMAGE_FILE';
        return next;
        return;
    end if;
    if coalesce(f.size, 0) > project.ti_translator_setting_int('image_max_bytes', 1048576) then
        reason := 'IMAGE_TOO_BIG';
        return next;
        return;
    end if;

    src := v_src;
    dst := v_dst;
    fid := f.id;
    select h.id::text
    into ready
    from project.ti_translator_history h
    where h.user_id = p_user
      and h.image_id = f.id
      and h.target_lang = v_dst
      and (v_src = 'auto' or h.source_lang = v_src)
    order by h.updated_at desc
    limit 1;
    if ready is not null then
        return next;
        return;
    end if;

    if (select coalesce(sum(u.requests), 0)
        from project.ti_translator_usage u
        where u.day = (now() at time zone 'Asia/Tashkent')::date
          and u.kind = 'image') >= project.ti_translator_setting_int('image_total_per_day', 450) then
        reason := 'IMAGE_BUSY';
        return next;
        return;
    end if;
    reason := project.ti_translator_usage_hit(p_user, 'image', 0,
                                              project.ti_translator_setting_int('image_per_minute', 6),
                                              project.ti_translator_setting_int('image_per_day', 50));
    if reason is not null then
        return next;
        return;
    end if;

    select (select jsonb_agg(l.v - 'translation' order by l.n) from jsonb_array_elements(h.image_lines) with ordinality l(v, n))::text
    into lines
    from project.ti_translator_history h
    where h.user_id = p_user
      and h.image_id = f.id
    limit 1;
    image_url := coalesce(project.ti_translator_setting('file_public_url'), '') || f.id;
    filetype := case when lower(f.extension) = 'png' then 'PNG' else 'JPG' end;
    engine := coalesce((select l.ocr_engine from project.ti_translator_languages l where l.code = v_src), 2);
    ocr_url := project.ti_translator_setting('ocr_url');
    ocr_key := project.ti_translator_setting('ocr_api_key');
    return next;
end
$$;

-- Стадия 30. Строки с фото — без мусора и не длиннее image_max_chars вместе, язык текста, переводчики.
-- p_ocr — ответ JS-стадии: {lines: [{text, x, y, w, h}], errors} или {reason, errors}.
create or replace function project.ti_translator_image_text(p_user uuid, p_reason text, p_ready text, p_source text,
                                                           p_target text, p_ocr text)
    returns table
            (
                reason    varchar,
                ready     varchar,
                src       varchar,
                dst       varchar,
                lines     text,
                providers text,
                mm_url    text,
                mm_email  text,
                mm_query  text,
                rsv_url   text,
                rsv_key   text
            )
    language plpgsql
as
$$
declare
    v       jsonb;
    v_lines jsonb;
    v_text  text;
begin
    if p_reason is not null or p_ready is not null then
        reason := p_reason;
        ready := p_ready;
        return next;
        return;
    end if;

    begin
        v := p_ocr::jsonb;
    exception
        when others then
            v := null;
    end;
    if v is null or jsonb_typeof(v) <> 'object' then
        insert into project.ti_translator_errors (user_id, kind, provider, detail)
        values (p_user, 'image', 'platon', 'ответ JS-стадии ocr не объект: ' || left(coalesce(p_ocr, 'null'), 1900));
        reason := 'IMAGE_FAILED';
        return next;
        return;
    end if;
    perform project.ti_translator_log_errors(p_user, 'image', v -> 'errors');
    if v ->> 'reason' is not null then
        reason := left(v ->> 'reason', 30);
        return next;
        return;
    end if;

    -- Точки между блюдом и ценой — в тире; строки без букв и цифр не нужны
    select jsonb_agg(s.v || jsonb_build_object('text', s.txt) order by s.n), string_agg(s.txt, E'\n' order by s.n)
    into v_lines, v_text
    from (select c.*, sum(length(c.txt) + 1) over (order by c.n) as total
          from (select l.n, l.v, btrim(regexp_replace(l.v ->> 'text', '\s*[.·•…_]{3,}\s*', ' — ', 'g'), E' —\t\r\n') as txt
                from jsonb_array_elements(case when jsonb_typeof(v -> 'lines') = 'array' then v -> 'lines' else '[]'::jsonb end)
                         with ordinality l(v, n)) c
          where project.ti_translator_norm(c.txt) <> '') s
    where s.total <= project.ti_translator_setting_int('image_max_chars', 1500) + 1;
    if v_lines is null or v_text collate pg_catalog.pg_c_utf8 !~ '[[:alpha:]]' then
        reason := 'IMAGE_EMPTY';
        return next;
        return;
    end if;

    src := p_source;
    dst := p_target;
    if p_source = 'auto' then
        src := coalesce(project.ti_translator_guess_lang(v_text), 'auto');
        if src = dst then
            reason := 'SAME_LANG';
            return next;
            return;
        end if;
    end if;
    update project.ti_translator_usage u
    set chars = u.chars + length(v_text)
    where u.user_id = p_user
      and u.kind = 'image'
      and u.day = (now() at time zone 'Asia/Tashkent')::date;

    lines := v_lines::text;
    providers := project.ti_translator_providers(src, dst);
    mm_url := project.ti_translator_setting('mymemory_url');
    mm_email := project.ti_translator_setting('mymemory_email');
    mm_query := coalesce(project.ti_translator_setting('mymemory_query'), 'auto');
    rsv_url := project.ti_translator_setting('rsvoice_url');
    rsv_key := project.ti_translator_setting('rsvoice_api_key');
    return next;
end
$$;

-- Стадия 50. Сохранить перевод с фото и собрать ответ: строка истории + lines.
-- p_tr — ответ JS-стадии: {lines: [{text, translation, x, y, w, h}], text, provider, source, errors} или {reason, errors}.
create or replace function project.ti_translator_image_save(p_user uuid, p_reason text, p_ready text, p_file_id text,
                                                           p_source text, p_target text, p_tr text, p_save text default null)
    returns jsonb
    language plpgsql
as
$$
declare
    v_tr   jsonb;
    v_text text;
    v_src  varchar(10) := p_source;
    h      project.ti_translator_history;
begin
    if p_reason is not null then
        return jsonb_build_object('reason', p_reason)
                   || case when p_source is null then '{}'::jsonb else jsonb_build_object('source', p_source) end;
    end if;

    if p_ready is not null then
        update project.ti_translator_history t
        set updated_at = case when project.ti_translator_save_flag(p_save) then now() else t.updated_at end,
            hidden     = t.hidden and not project.ti_translator_save_flag(p_save)
        where t.id = p_ready::uuid
          and t.user_id = p_user
        returning * into h;
        if h.id is null then
            return jsonb_build_object('reason', 'FAILED');
        end if;
        return jsonb_build_object('reason', null, 'lines', h.image_lines) || project.ti_translator_history_json(h);
    end if;

    begin
        v_tr := p_tr::jsonb;
    exception
        when others then
            v_tr := null;
    end;
    if v_tr is null or jsonb_typeof(v_tr) <> 'object' then
        insert into project.ti_translator_errors (user_id, kind, provider, detail)
        values (p_user, 'image', 'platon', 'ответ JS-стадии tr не объект: ' || left(coalesce(p_tr, 'null'), 1900));
        return jsonb_build_object('reason', 'FAILED');
    end if;
    perform project.ti_translator_log_errors(p_user, 'image', v_tr -> 'errors');
    if v_tr ->> 'reason' is not null then
        return jsonb_build_object('reason', left(v_tr ->> 'reason', 30))
                   || case when v_tr ->> 'reason' = 'SAME_LANG' then jsonb_build_object('source', p_target) else '{}'::jsonb end;
    end if;

    select string_agg(l.v ->> 'text', E'\n' order by l.n)
    into v_text
    from jsonb_array_elements(v_tr -> 'lines') with ordinality l(v, n);
    if p_source = 'auto' then
        v_src := coalesce(project.ti_translator_detected_lang(v_text, v_tr ->> 'source'),
                          left(lower(nullif(btrim(v_tr ->> 'source'), '')), 10), 'auto');
        if v_src = p_target then
            return jsonb_build_object('reason', 'SAME_LANG', 'source', v_src);
        end if;
    end if;

    h.kind := 'image';
    h.source_lang := v_src;
    h.target_lang := p_target;
    h.source_text := v_text;
    h.translated_text := left(btrim(coalesce(v_tr ->> 'text', ''), E' \t\r\n'), 5000);
    h.provider := left(coalesce(v_tr ->> 'provider', 'unknown'), 20);
    h.image_id := p_file_id;
    h.image_lines := v_tr -> 'lines';
    h.is_liked := false;
    h.updated_at := now();
    if h.translated_text = '' then
        return jsonb_build_object('reason', 'FAILED');
    end if;
    if project.ti_translator_save_flag(p_save) then
        insert into project.ti_translator_history (user_id, kind, source_lang, target_lang, source_text, translated_text, provider,
                                                   image_id, image_lines)
        values (p_user, h.kind, h.source_lang, h.target_lang, h.source_text, h.translated_text, h.provider, h.image_id, h.image_lines)
        on conflict (user_id, kind, source_lang, target_lang, md5(source_text)) do update
            set translated_text = excluded.translated_text,
                provider        = excluded.provider,
                image_id        = excluded.image_id,
                image_lines     = excluded.image_lines,
                hidden          = false,
                updated_at      = now()
        returning * into h;
        perform project.ti_translator_history_trim(p_user);
    end if;
    return jsonb_build_object('reason', null, 'lines', h.image_lines) || project.ti_translator_history_json(h);
end
$$;


-- =====================================================================================
-- 7. Фразы и настройки: GET v1/ti/translator/phrases
-- =====================================================================================

-- Отличие от 06 — image и image_max_bytes: есть ли перевод с фото и какого размера фото присылать.
create or replace function project.ti_translator_phrases()
    returns jsonb
    language sql
    stable
as
$$
select jsonb_build_object(
               'langs', coalesce((select jsonb_agg(jsonb_build_object('code', l.code, 'name', l.native_name, 'names', l.names,
                                                                      'stt', l.stt, 'tts', l.tts,
                                                                      'popular', l.popular_order is not null)
                                                   order by l.popular_order, l.code)
                                  from project.ti_translator_languages l
                                  where l.state = 1), '[]'::jsonb),
               'max_text_length', project.ti_translator_setting_int('max_text_length', 500),
               'voice_max_bytes', project.ti_translator_setting_int('stt_max_bytes', 1048576),
               'image_max_bytes', project.ti_translator_setting_int('image_max_bytes', 1048576),
               'stt', project.ti_translator_setting('rsvoice_api_key') is not null
                   and project.ti_translator_flag(project.ti_translator_setting('stt_enabled')),
               'tts', project.ti_translator_setting('rsvoice_api_key') is not null
                   and project.ti_translator_flag(project.ti_translator_setting('tts_enabled')),
               'image', project.ti_translator_setting('ocr_api_key') is not null
                   and project.ti_translator_flag(project.ti_translator_setting('image_enabled')),
               'categories', coalesce((select jsonb_agg(jsonb_build_object('code', c.code, 'names', c.names, 'phrases', c.phrases)
                                                        order by c.sort_order, c.code)
                                       from (select pc.code, pc.sort_order, pc.names,
                                                    (select jsonb_agg(jsonb_build_object('code', p.code, 'texts', p.texts)
                                                                      order by p.sort_order, p.code)
                                                     from project.ti_translator_phrases p
                                                     where p.category_code = pc.code
                                                       and p.state = 1) as phrases
                                             from project.ti_translator_phrase_categories pc
                                             where pc.state = 1) c
                                       where c.phrases is not null), '[]'::jsonb))
$$;

commit;

-- Проверка. Ждём: 27 функций; узбекский, русский и пусто (этот язык определит MyMemory); 10 новых настроек; false —
-- пока не вписан ключ OCR.space, после него true
select (select count(*)
        from pg_proc p
                 join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'project'
          and p.proname like 'ti\_translator\_%')                                             as functions,
       project.ti_translator_guess_lang('Рахмат, нархи қанча')                                as uz,
       project.ti_translator_guess_lang('Сколько стоит билет?')                               as ru,
       project.ti_translator_guess_lang('Wo ist der Bahnhof?')                                as other,
       (select count(*)
        from project.ti_translator_settings s
        where s.code in ('tts_voice_female', 'image_enabled', 'ocr_api_key', 'ocr_url', 'image_path_part', 'image_max_bytes',
                         'image_max_chars', 'image_per_minute', 'image_per_day', 'image_total_per_day')) as new_settings,
       (project.ti_translator_phrases() ->> 'image')::boolean                                 as camera;
