-- =====================================================================================
-- Переводчик easy-trip, миграция 04 (24.12.2026): распознавание записи с микрофона на сервере.
--
-- Что было: 24.12.2026 на сервере stt отвечал STT_FILE на любую свежую запись. Файловое
-- хранилище создаёт загрузку с state = 0, а в 1 файл переводит платформа позже, когда сохраняет
-- запись-владельца. В копии от 02.12 все 300 последних загрузок — state 0. Функция
-- ti_translator_voice_file требовала state = 1 и свежую запись не находила.
--
-- Что меняется:
--   - ti_translator_voice_file — state не проверяется. Остальные условия прежние: своя запись,
--     звук, из папки записей;
--   - новая таблица ti_translator_stt_log — журнал распознаваний. Он следит, чтобы одну запись
--     распознавали один раз (раньше это держалось на state = 0 после распознавания);
--   - ti_translator_stt_prepare занимает запись в журнале, ti_translator_stt_finish пишет туда
--     итог и секунды речи;
--   - mymemory_query = raw. На сервере платформа кодирует адрес сама: 24.12 все переводы шли
--     через mymemory_raw. В режиме auto каждый перевод тратил лишний запрос и строку в сбоях.
--
-- Открытое скачивание отдаёт файл при любом state, поэтому state = 0 запись не прячет. Запись
-- остаётся на диске и открывается по ссылке, если знать её id.
--
-- Запуск: база microservice, после 01 и 02, весь файл одним прогоном (DataGrip: консоль на
-- microservice, Ctrl+A, Ctrl+Enter). Скрипт сам переходит на роль project. Повторный запуск
-- ничего не задвоит, но вернёт прежнюю ti_translator_stt_prepare: после него заново запустите 05 и 06.
-- =====================================================================================

begin;
set local lock_timeout = '5s';
set local role project;

create table if not exists project.ti_translator_stt_log
(
    file_id     varchar(64)   not null primary key,
    user_id     uuid          not null,
    lang        varchar(5)    not null,
    created_at  timestamptz   not null default now(),
    finished_at timestamptz,
    reason      varchar(30),
    seconds     numeric(8, 1) not null default 0
);
comment on table project.ti_translator_stt_log is 'Журнал распознаваний записей с микрофона. Одна запись распознаётся один раз. reason пуст и finished_at есть — текст получен';
comment on column project.ti_translator_stt_log.reason is 'Итог: пусто — распознано; STT_EMPTY, STT_FAILED и др. Пусто при пустом finished_at — запрос не дошёл до конца';


-- Своя запись с микрофона: звук из папки записей. state не смотрим: хранилище создаёт файл с
-- state = 0, а в 1 его переводит платформа, когда сохраняет запись-владельца.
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
  and lower(f.extension) in ('webm', 'ogg', 'oga', 'opus', 'm4a', 'mp4', 'aac', 'wav', 'mp3')
  and (project.ti_translator_setting('voice_path_part') is null
    or strpos(f.path, project.ti_translator_setting('voice_path_part')) > 0)
$$;


-- Стадия 10. Проверки, лимиты (запросы и секунды речи), запись занимается в журнале. Отдаёт
-- ссылку на запись и ключ для JS-стадии.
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


-- Стадия 30. Учесть секунды речи, записать итог в журнал, собрать ответ {reason, text}.
-- p_reason — отказ стадии 10. Тогда журнал не трогаем: этот запрос запись не занимал.
-- p_stt — ответ JS-стадии: {text, duration} или {reason, error}.
create or replace function project.ti_translator_stt_finish(p_user uuid, p_file_id text, p_reason text, p_stt text)
    returns jsonb
    language plpgsql
as
$$
declare
    v        jsonb;
    v_text   text    := '';
    v_sec    numeric := 0;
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
      and l.finished_at is null;

    if v_reason is not null then
        return jsonb_build_object('reason', v_reason);
    end if;
    return jsonb_build_object('reason', null,
                              'text', left(v_text, project.ti_translator_setting_int('max_text_length', 500)));
end
$$;


-- Платформа на сервере кодирует адрес MyMemory сама. Выбранное вручную не трогаем
update project.ti_translator_settings
set value      = 'raw',
    updated_at = now()
where code = 'mymemory_query'
  and value = 'auto';

commit;


-- =====================================================================================
-- Проверка после накатки (по одному запросу)
-- =====================================================================================
-- Журнал есть, функций по-прежнему 15: ждём 1 и 15.
-- select count(*) from pg_tables where schemaname = 'project' and tablename = 'ti_translator_stt_log';
-- select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
-- where n.nspname = 'project' and p.proname like 'ti\_translator\_%';
--
-- Режим MyMemory: ждём raw.
-- select value from project.ti_translator_settings where code = 'mymemory_query';
--
-- После записи с микрофона на странице — итог последних распознаваний (reason пуст — текст получен):
-- select file_id, lang, reason, seconds, created_at, finished_at from project.ti_translator_stt_log order by created_at desc limit 5;
