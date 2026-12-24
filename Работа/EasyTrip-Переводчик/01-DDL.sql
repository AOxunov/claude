-- =====================================================================================
-- Переводчик easy-trip («Tarjimon»), миграция 01 (23.12.2026): таблицы и функции в microservice.
--
-- Добавляет:
--   - ti_translator_settings — настройки: ключ rs-voice, почта MyMemory, порядок переводчиков, лимиты;
--   - ti_translator_history — недавние переводы пользователя; is_liked — сохранённые («Saqlash»);
--   - ti_translator_usage — счётчики запросов пользователя за день и минуту (лимиты);
--   - ti_translator_errors — сбои MyMemory и rs-voice, чтобы разбирать их без логов платформы;
--   - ti_translator_phrase_categories, ti_translator_phrases — «Sayohatchi iboralari»
--     (сами фразы — 02-Фразы.sql);
--   - функции для эндпоинтов P01: перевод (подготовка, сохранение), история, лайк, фразы,
--     распознавание речи (подготовка, завершение).
-- Озвучки (TTS) здесь нет: rs-voice отдаёт mp3 двоичным файлом, а стадии Платона двоичное не
-- передают. Пока озвучивает голос браузера; серверная озвучка — отдельной миграцией, когда rs-voice
-- научится отдавать звук в JSON. Компонент к ней уже готов: включит её настройка tts_enabled.
-- Существующие таблицы не меняются. Повторный запуск ничего не задвоит и настройки не сбросит, но
-- вернёт первые версии функций: после него заново запустите 04, 05 и 06.
--
-- Запуск: база microservice, весь файл одним прогоном (DataGrip: консоль на microservice,
-- Ctrl+A, Ctrl+Enter; psql: -v ON_ERROR_STOP=1 -f). Скрипт сам переходит на роль project.
-- Потом — 02-Фразы.sql и проверочные запросы в конце этого файла.
--
-- После накатки, по одному запросу со своими значениями (в заметки и git не писать):
--   1. Ключ rs-voice (личный кабинет rs-voice.uz, scope stt; tts — на будущее):
--        update project.ti_translator_settings set value = '<ключ>', updated_at = now()
--        where code = 'rsvoice_api_key';
--   2. Служебная почта для MyMemory — 50 000 символов в день вместо 5 000:
--        update project.ti_translator_settings set value = '<почта>', updated_at = now()
--        where code = 'mymemory_email';
-- =====================================================================================

begin;
set local lock_timeout = '5s';
set local role project;


-- =====================================================================================
-- 1. Настройки
-- =====================================================================================

create table if not exists project.ti_translator_settings
(
    code       varchar(50) not null primary key,
    value      text,
    comment    varchar(255),
    updated_at timestamptz,
    updated_by uuid
);
comment on table project.ti_translator_settings is 'Настройки переводчика, меняются update-ом. Значения-секреты (ключ rs-voice) в заметки и git не писать';

insert into project.ti_translator_settings (code, value, comment)
values ('rsvoice_api_key', null,
        'Ключ API rs-voice.uz (rsv_live_…): распознавание речи и запасной перевод. Пусто — rs-voice не вызывается'),
       ('rsvoice_url', 'https://rs-voice.uz/v1', 'Адрес API rs-voice, без / в конце'),
       ('mymemory_url', 'https://api.mymemory.translated.net/get', 'Адрес перевода MyMemory'),
       ('mymemory_email', null,
        'Почта для MyMemory (параметр de): 50 000 символов в день вместо 5 000 на весь сервер'),
       ('mymemory_query', 'auto',
        'Как класть текст в адрес MyMemory: encoded, raw или auto (сначала encoded, при сбое кодировки — raw)'),
       ('providers', 'mymemory,rsvoice',
        'Порядок переводчиков через запятую: mymemory, rsvoice. Переводит первый, кто ответил'),
       ('file_public_url', 'https://easy-trip.com/file/api/v1/public/download/',
        'Открытая ссылка на файл хранилища, к ней дописывается id. По ней rs-voice забирает запись'),
       ('voice_path_part', '/translator_voice/',
        'Кусок пути files.path у записей с микрофона (папка категории translator_voice). Пусто — не проверять'),
       ('max_text_length', '500', 'Длина текста для перевода, символов'),
       ('translate_per_minute', '30', 'Переводов в минуту на пользователя'),
       ('translate_per_day', '500', 'Переводов в день на пользователя (сутки по Ташкенту)'),
       ('stt_per_minute', '6', 'Распознаваний речи в минуту на пользователя'),
       ('stt_per_day', '60', 'Распознаваний речи в день на пользователя'),
       ('stt_user_seconds_per_day', '600', 'Секунд речи в день на пользователя'),
       ('stt_total_seconds_per_day', '7200', 'Секунд речи в день на всех: бережёт месячный лимит часов rs-voice'),
       ('stt_max_bytes', '1048576', 'Наибольший размер записи для распознавания, байт'),
       ('stt_enabled', 'true',
        'Голосовой ввод (микрофон): true / false. Работает только с ключом rsvoice_api_key'),
       ('tts_enabled', 'false',
        'Озвучка через сервер (rs-voice): true / false. Пока false — эндпоинта озвучки нет, читает голос браузера'),
       ('history_keep', '50', 'Сколько обычных (не сохранённых) переводов хранить на пользователя'),
       ('liked_max', '200', 'Сколько переводов пользователь может сохранить')
on conflict (code) do nothing;


-- =====================================================================================
-- 2. Таблицы
-- =====================================================================================

-- Недавние переводы. Одна строка на текст и пару языков: повтор того же текста поднимает строку
-- наверх. Пока человек дописывает фразу, строка-черновик переписывается (ti_translator_translate_save).
create table if not exists project.ti_translator_history
(
    id              uuid        not null default gen_random_uuid() primary key,
    user_id         uuid        not null,
    source_lang     varchar(10) not null,
    target_lang     varchar(10) not null,
    source_text     text        not null,
    translated_text text        not null,
    provider        varchar(20) not null,
    is_liked        boolean     not null default false,
    liked_at        timestamptz,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now(),
    constraint ti_translator_history_text_chk
        check (length(source_text) between 1 and 2000 and length(translated_text) between 1 and 5000),
    constraint ti_translator_history_liked_chk check (is_liked = (liked_at is not null))
);
comment on table project.ti_translator_history is 'Переводы пользователя (вкладка «Oxirgi tarjimalar»); is_liked — сохранённые кнопкой «Saqlash». Озвучка не хранится';
comment on column project.ti_translator_history.provider is 'Кто перевёл: mymemory, mymemory_raw, rsvoice';
comment on column project.ti_translator_history.updated_at is 'Когда переводили последний раз: по нему порядок «недавних»';

create unique index if not exists ti_translator_history_text_uq
    on project.ti_translator_history (user_id, source_lang, target_lang, md5(source_text));
create index if not exists ti_translator_history_recent_idx
    on project.ti_translator_history (user_id, updated_at desc);
create index if not exists ti_translator_history_liked_idx
    on project.ti_translator_history (user_id, liked_at desc) where is_liked;


create table if not exists project.ti_translator_usage
(
    user_id         uuid           not null,
    kind            varchar(10)    not null,
    day             date           not null,
    requests        integer        not null default 0,
    chars           integer        not null default 0,
    seconds         numeric(10, 1) not null default 0,
    minute_at       timestamptz,
    minute_requests integer        not null default 0,
    primary key (user_id, kind, day),
    constraint ti_translator_usage_kind_chk check (kind in ('translate', 'stt'))
);
comment on table project.ti_translator_usage is 'Счётчики для лимитов: запросы, символы и секунды речи пользователя за сутки (по Ташкенту) и за текущую минуту';
create index if not exists ti_translator_usage_day_idx on project.ti_translator_usage (day, kind);


create table if not exists project.ti_translator_errors
(
    id         bigint generated always as identity primary key,
    created_at timestamptz not null default now(),
    user_id    uuid,
    kind       varchar(20) not null,
    provider   varchar(20),
    detail     text
);
comment on table project.ti_translator_errors is 'Сбои внешних сервисов переводчика (MyMemory, rs-voice) — для разбора. Пишется и тогда, когда выручил запасной';
create index if not exists ti_translator_errors_created_idx on project.ti_translator_errors (created_at desc);


create table if not exists project.ti_translator_phrase_categories
(
    code       varchar(30) not null primary key,
    sort_order integer     not null,
    names      jsonb       not null,
    state      smallint    not null default 1,
    updated_at timestamptz not null default now(),
    constraint ti_translator_phrase_categories_state_chk check (state in (0, 1)),
    constraint ti_translator_phrase_categories_names_chk check (jsonb_typeof(names) = 'object')
);
comment on table project.ti_translator_phrase_categories is 'Разделы «Sayohatchi iboralari». names — подписи по локали сайта: uz (кириллица), la, ru, en. state = 0 — скрыт';

create table if not exists project.ti_translator_phrases
(
    code          varchar(40) not null primary key,
    category_code varchar(30) not null references project.ti_translator_phrase_categories (code),
    sort_order    integer     not null,
    texts         jsonb       not null,
    state         smallint    not null default 1,
    updated_at    timestamptz not null default now(),
    constraint ti_translator_phrases_state_chk check (state in (0, 1)),
    constraint ti_translator_phrases_texts_chk check (jsonb_typeof(texts) = 'object')
);
comment on table project.ti_translator_phrases is 'Фразы путешественника. texts — фраза на каждом языке переводчика: uz (латиница), ru, en. state = 0 — скрыта';
create index if not exists ti_translator_phrases_category_idx
    on project.ti_translator_phrases (category_code, sort_order);


-- =====================================================================================
-- 3. Вспомогательные функции
-- =====================================================================================

-- Языки переводчика. Новый язык — сюда, во фразы (texts) и в компонент.
create or replace function project.ti_translator_langs()
    returns text[]
    language sql
    immutable
as
$$
select array ['uz', 'ru', 'en']
$$;

-- Значение настройки; пустая строка — как null.
create or replace function project.ti_translator_setting(p_code varchar)
    returns text
    language sql
    stable
as
$$
select nullif(btrim(s.value), '')
from project.ti_translator_settings s
where s.code = p_code
$$;

-- Целое из настройки; не число — значение по умолчанию.
create or replace function project.ti_translator_setting_int(p_code varchar, p_default integer)
    returns integer
    language plpgsql
    stable
as
$$
declare
    v text := project.ti_translator_setting(p_code);
begin
    if v ~ '^\d{1,9}$' then
        return v::integer;
    end if;
    return p_default;
end
$$;

-- Да / нет из параметра запроса: из JSON приходит boolean, из адреса — строка.
create or replace function project.ti_translator_flag(p_value text)
    returns boolean
    language sql
    immutable
as
$$
select lower(btrim(coalesce(p_value, ''))) in ('true', 't', '1', 'yes', 'on')
$$;

-- Учесть запрос пользователя и проверить лимиты. null — можно, иначе код отказа.
-- Отказ не считается: упёршийся в лимит не продлевает его себе.
create or replace function project.ti_translator_usage_hit(p_user uuid, p_kind varchar, p_chars integer,
                                                          p_per_minute integer, p_per_day integer)
    returns varchar
    language plpgsql
as
$$
declare
    v_day    date        := (now() at time zone 'Asia/Tashkent')::date;
    v_minute timestamptz := date_trunc('minute', now());
    u        project.ti_translator_usage;
begin
    insert into project.ti_translator_usage (user_id, kind, day)
    values (p_user, p_kind, v_day)
    on conflict (user_id, kind, day) do nothing;

    select *
    into u
    from project.ti_translator_usage t
    where t.user_id = p_user
      and t.kind = p_kind
      and t.day = v_day
        for update;

    if u.requests >= p_per_day then
        return 'RATE_DAY';
    end if;
    if u.minute_at = v_minute and u.minute_requests >= p_per_minute then
        return 'RATE_MINUTE';
    end if;

    update project.ti_translator_usage t
    set requests        = t.requests + 1,
        chars           = t.chars + coalesce(p_chars, 0),
        minute_requests = case when t.minute_at = v_minute then t.minute_requests + 1 else 1 end,
        minute_at       = v_minute
    where t.user_id = p_user
      and t.kind = p_kind
      and t.day = v_day;
    return null;
end
$$;

-- Записать сбои из ответа JS-стадии: errors — [{provider, detail}].
create or replace function project.ti_translator_log_errors(p_user uuid, p_kind varchar, p_errors jsonb)
    returns void
    language sql
as
$$
insert into project.ti_translator_errors (user_id, kind, provider, detail)
select p_user, p_kind, left(e ->> 'provider', 20), left(coalesce(e ->> 'detail', e::text), 2000)
from jsonb_array_elements(case when jsonb_typeof(p_errors) = 'array' then p_errors else '[]'::jsonb end) e
$$;

-- Строка истории для ответа.
create or replace function project.ti_translator_history_json(h project.ti_translator_history)
    returns jsonb
    language sql
    immutable
as
$$
select jsonb_build_object('id', h.id, 'source', h.source_lang, 'target', h.target_lang,
                          'source_text', h.source_text, 'translated_text', h.translated_text,
                          'provider', h.provider, 'is_liked', h.is_liked)
$$;


-- =====================================================================================
-- 4. Перевод: POST v1/ti/translator/translate
-- =====================================================================================

-- Стадия 10. Проверки, лимиты и всё, что нужно JS-стадии: адреса, ключи, порядок переводчиков.
-- cached — перевод этого же текста из истории пользователя: тогда внешние сервисы не нужны.
-- Ключи уходят только в JS-стадию, в ответ клиенту не попадают (ответ собирает стадия 30).
create or replace function project.ti_translator_translate_prepare(p_user uuid, p_text text,
                                                                  p_source text, p_target text)
    returns table
            (
                reason    varchar,
                q         text,
                src       varchar,
                dst       varchar,
                cached    text,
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
    if not (v_src = any (project.ti_translator_langs())) or not (v_dst = any (project.ti_translator_langs())) then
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

    reason := project.ti_translator_usage_hit(p_user, 'translate', length(v_text),
                                              project.ti_translator_setting_int('translate_per_minute', 30),
                                              project.ti_translator_setting_int('translate_per_day', 500));
    if reason is not null then
        return next;
        return;
    end if;

    q := v_text;
    src := v_src;
    dst := v_dst;
    select h.translated_text
    into cached
    from project.ti_translator_history h
    where h.user_id = p_user
      and h.source_lang = v_src
      and h.target_lang = v_dst
      and md5(h.source_text) = md5(v_text)
      and h.source_text = v_text;

    providers := coalesce(project.ti_translator_setting('providers'), 'mymemory,rsvoice');
    mm_url := project.ti_translator_setting('mymemory_url');
    mm_email := project.ti_translator_setting('mymemory_email');
    mm_query := coalesce(project.ti_translator_setting('mymemory_query'), 'auto');
    rsv_url := project.ti_translator_setting('rsvoice_url');
    rsv_key := project.ti_translator_setting('rsvoice_api_key');
    return next;
end
$$;

-- Стадия 30. Сохранить перевод в историю и собрать ответ.
-- p_tr — ответ JS-стадии: {text, provider, errors} или {reason, errors}.
-- Строка истории одна на текст и пару языков. Пока человек дописывает фразу (новый текст
-- продолжает прежний или наоборот, прошло меньше 2 минут), переписывается последняя строка, а
-- не добавляется новая: иначе «Regis», «Registon», «Registon maydoniga…» легли бы тремя строками.
-- Сохранённые строки не переписываются и не удаляются; обычных держим history_keep последних.
create or replace function project.ti_translator_translate_save(p_user uuid, p_reason text, p_text text,
                                                               p_source text, p_target text, p_tr text)
    returns jsonb
    language plpgsql
as
$$
declare
    v_tr       jsonb;
    v_out      text;
    v_provider varchar(20);
    h          project.ti_translator_history;
begin
    if p_reason is not null then
        return jsonb_build_object('reason', p_reason);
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
        return jsonb_build_object('reason', left(v_tr ->> 'reason', 30));
    end if;

    v_out := left(btrim(coalesce(v_tr ->> 'text', ''), E' \t\r\n'), 5000);
    v_provider := left(coalesce(v_tr ->> 'provider', 'unknown'), 20);
    if v_out = '' then
        return jsonb_build_object('reason', 'FAILED');
    end if;

    -- 1. Тот же текст той же парой — поднять наверх (перевод из истории не переписываем)
    update project.ti_translator_history t
    set updated_at      = now(),
        translated_text = case when v_provider = 'history' then t.translated_text else v_out end,
        provider        = case when v_provider = 'history' then t.provider else v_provider end
    where t.user_id = p_user
      and t.source_lang = p_source
      and t.target_lang = p_target
      and md5(t.source_text) = md5(p_text)
      and t.source_text = p_text
    returning * into h;

    -- 2. Черновик: последняя строка пользователя, если фраза её продолжает
    if h.id is null and v_provider <> 'history' then
        update project.ti_translator_history t
        set source_text     = p_text,
            translated_text = v_out,
            provider        = v_provider,
            updated_at      = now()
        where t.id = (select x.id
                      from project.ti_translator_history x
                      where x.user_id = p_user
                      order by x.updated_at desc
                      limit 1)
          and t.source_lang = p_source
          and t.target_lang = p_target
          and not t.is_liked
          and t.updated_at > now() - interval '2 minutes'
          and (left(p_text, length(t.source_text)) = t.source_text or left(t.source_text, length(p_text)) = p_text)
        returning * into h;
    end if;

    -- 3. Новая строка
    if h.id is null then
        insert into project.ti_translator_history (user_id, source_lang, target_lang, source_text, translated_text, provider)
        values (p_user, p_source, p_target, p_text, v_out, v_provider)
        on conflict (user_id, source_lang, target_lang, md5(source_text)) do update
            set translated_text = excluded.translated_text,
                provider        = excluded.provider,
                updated_at      = now()
        returning * into h;
    end if;

    delete
    from project.ti_translator_history t
    where t.id in (select x.id
                   from project.ti_translator_history x
                   where x.user_id = p_user
                     and not x.is_liked
                   order by x.updated_at desc
                   offset project.ti_translator_setting_int('history_keep', 50));

    return jsonb_build_object('reason', null) || project.ti_translator_history_json(h);
end
$$;


-- =====================================================================================
-- 5. История и лайк: GET v1/ti/translator/history, POST v1/ti/translator/like
-- =====================================================================================

-- {items: [...], has_more}. p_liked — только сохранённые (порядок — когда сохранили).
create or replace function project.ti_translator_history_list(p_user uuid, p_liked text, p_limit text, p_offset text)
    returns jsonb
    language plpgsql
    stable
as
$$
declare
    v_liked  boolean := project.ti_translator_flag(p_liked);
    v_limit  integer := case when btrim(coalesce(p_limit, '')) ~ '^\d{1,3}$' then least(greatest(btrim(p_limit)::integer, 1), 50) else 10 end;
    v_offset integer := case when btrim(coalesce(p_offset, '')) ~ '^\d{1,5}$' then btrim(p_offset)::integer else 0 end;
    v_items  jsonb;
begin
    if p_user is null then
        return jsonb_build_object('reason', 'NO_USER', 'items', '[]'::jsonb, 'has_more', false);
    end if;

    select coalesce(jsonb_agg(project.ti_translator_history_json(t.h) order by t.n), '[]'::jsonb)
    into v_items
    from (select h,
                 row_number() over (order by case when v_liked then h.liked_at else h.updated_at end desc, h.id) as n
          from project.ti_translator_history h
          where h.user_id = p_user
            and (not v_liked or h.is_liked)
          order by case when v_liked then h.liked_at else h.updated_at end desc, h.id
          limit v_limit + 1 offset v_offset) t;

    return jsonb_build_object('reason', null,
                              'items', case when jsonb_array_length(v_items) > v_limit then v_items - v_limit else v_items end,
                              'has_more', jsonb_array_length(v_items) > v_limit);
end
$$;

-- Сохранить («Saqlash») или убрать из сохранённых. Чужую строку не найдёт.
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

    update project.ti_translator_history t
    set is_liked = v_liked,
        liked_at = case when v_liked then coalesce(t.liked_at, now()) end
    where t.id = h.id
    returning * into h;

    return jsonb_build_object('reason', null, 'id', h.id, 'is_liked', h.is_liked);
end
$$;


-- =====================================================================================
-- 6. Фразы: GET v1/ti/translator/phrases (открытый)
-- =====================================================================================

-- {langs, max_text_length, voice_max_bytes, stt, tts, categories: [{code, names, phrases: [{code, texts}]}]}.
-- stt / tts — включены ли голосовой ввод и серверная озвучка: компонент не показывает микрофон
-- и не зовёт озвучку, которых нет. Эндпоинт кэшируется на 5 минут — переключение доходит до
-- компонента не сразу. Пустые и скрытые разделы не отдаём.
create or replace function project.ti_translator_phrases()
    returns jsonb
    language sql
    stable
as
$$
select jsonb_build_object(
               'langs', to_jsonb(project.ti_translator_langs()),
               'max_text_length', project.ti_translator_setting_int('max_text_length', 500),
               'voice_max_bytes', project.ti_translator_setting_int('stt_max_bytes', 1048576),
               'stt', project.ti_translator_setting('rsvoice_api_key') is not null
                   and project.ti_translator_flag(project.ti_translator_setting('stt_enabled')),
               'tts', project.ti_translator_setting('rsvoice_api_key') is not null
                   and project.ti_translator_flag(project.ti_translator_setting('tts_enabled')),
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


-- =====================================================================================
-- 7. Распознавание речи: POST v1/ti/translator/stt
-- =====================================================================================
-- Запись с микрофона компонент кладёт в файловое хранилище easy-trip (категория translator_voice)
-- и присылает её id. rs-voice забирает файл по открытой ссылке (audio_url): multipart стадии
-- Платона не умеют. После распознавания запись скрываем (state = 0), как v1/image/delete.

-- Запись годится для распознавания: своя, живая, звук, не больше stt_max_bytes, из папки записей.
create or replace function project.ti_translator_voice_file(p_user uuid, p_file_id text)
    returns project.files
    language sql
    stable
as
$$
select f.*
from project.files f
where f.id = btrim(p_file_id)
  and f.created_by = p_user
  and f.state = 1
  and lower(f.extension) in ('webm', 'ogg', 'oga', 'opus', 'm4a', 'mp4', 'aac', 'wav', 'mp3')
  and (project.ti_translator_setting('voice_path_part') is null
    or strpos(f.path, project.ti_translator_setting('voice_path_part')) > 0)
$$;

-- Стадия 10. Проверки, лимиты (запросы и секунды речи), ссылка на запись и ключ для JS-стадии.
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
    if not (v_lang = any (project.ti_translator_langs())) then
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

    f := project.ti_translator_voice_file(p_user, p_file_id);
    if f.id is null then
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

    lang := v_lang;
    audio_url := coalesce(project.ti_translator_setting('file_public_url'), '') || f.id;
    rsv_url := project.ti_translator_setting('rsvoice_url');
    rsv_key := project.ti_translator_setting('rsvoice_api_key');
    return next;
end
$$;

-- Стадия 30. Скрыть запись (при любом исходе, если она своя и из папки записей), учесть секунды
-- речи, собрать ответ {reason, text}. p_stt — ответ JS-стадии: {text, duration} или {reason, error}.
create or replace function project.ti_translator_stt_finish(p_user uuid, p_file_id text, p_reason text, p_stt text)
    returns jsonb
    language plpgsql
as
$$
declare
    v      jsonb;
    v_text text;
    v_sec  numeric;
    f      project.files;
begin
    if p_user is not null and btrim(coalesce(p_file_id, '')) <> '' then
        f := project.ti_translator_voice_file(p_user, p_file_id);
        if f.id is not null then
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
        return jsonb_build_object('reason', 'STT_FAILED');
    end if;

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
        return jsonb_build_object('reason', left(v ->> 'reason', 30));
    end if;

    v_text := btrim(coalesce(v ->> 'text', ''), E' \t\r\n');
    if v_text = '' then
        return jsonb_build_object('reason', 'STT_EMPTY');
    end if;
    return jsonb_build_object('reason', null,
                              'text', left(v_text, project.ti_translator_setting_int('max_text_length', 500)));
end
$$;

commit;


-- =====================================================================================
-- Проверка после накатки (по одному запросу)
-- =====================================================================================
-- Таблицы и функции: ждём 6 и 15.
-- select count(*) from pg_tables where schemaname = 'project' and tablename like 'ti\_translator\_%';
-- select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
-- where n.nspname = 'project' and p.proname like 'ti\_translator\_%';
--
-- Настройки: ключ и почта заполнены (сами значения не показываем).
-- select code, value is not null as filled, comment from project.ti_translator_settings order by code;
