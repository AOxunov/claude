-- =====================================================================================
-- Переводчик easy-trip, миграция 06 (24.12.2026): озвучка голосом Отабека (rs-voice) через сервер.
--
-- Что было: tts_enabled = false, поэтому phrases отдавал tts = false и компонент всегда читал голосом
-- браузера. Узбекского голоса в браузерах почти нет — «Браузерингизда бу тил учун овоз йўқ».
--
-- Что меняется:
--   - ti_translator_languages.tts — языки, на которых читает rs-voice: uz, ru, en, de, es, it, fr, zh.
--     phrases отдаёт его в langs[].tts: остальные языки компонент сразу читает голосом браузера;
--   - ti_translator_tts_prepare — проверки и лимиты до rs-voice, ti_translator_tts_finish — итог и
--     запись сбоев. Их зовёт эндпоинт POST v1/ti/translator/tts (P03);
--   - ti_translator_usage считает и озвучки (kind = tts);
--   - новые настройки: rsvoice_tts_url, tts_voice, tts_max_length, tts_per_minute, tts_per_day,
--     tts_total_chars_per_day;
--   - tts_enabled = true (только при первом запуске этого файла).
-- Сгенерированный звук нигде не хранится.
--
-- Ключ rs-voice берётся из той же настройки rsvoice_api_key, что и для микрофона. У ключа должно
-- быть разрешение (scope) tts: rs-voice.uz → API kalitlari.
--
-- Запуск: база microservice, после 01, 02, 04 и 05, весь файл одним прогоном (DataGrip: консоль на
-- microservice, Ctrl+A, Ctrl+Enter). Скрипт сам переходит на роль project. Повторный запуск ничего
-- не задвоит и настройки не сбросит. Потом — P03 в базе platon.
-- 01, 04 и 05 возвращают прежнюю ti_translator_phrases: если запустили их снова — 06 ещё раз.
-- Эндпоинт phrases кэшируется на 5 минут: столько страница может видеть старый ответ.
-- =====================================================================================

begin;
set local lock_timeout = '5s';
set local role project;


-- =====================================================================================
-- 1. Настройки, счётчики, языки
-- =====================================================================================

-- До вставки новых настроек: по ним видно, что запуск первый. Выключенное потом вручную не трогаем
update project.ti_translator_settings
set value      = 'true',
    comment    = 'Озвучка через сервер (rs-voice, эндпоинт tts из P03): true / false. false — читает голос браузера',
    updated_at = now()
where code = 'tts_enabled'
  and not exists (select 1 from project.ti_translator_settings s where s.code = 'tts_voice');

insert into project.ti_translator_settings (code, value, comment)
values ('rsvoice_tts_url', null,
        'Адрес озвучки, если это не <rsvoice_url>/tts: конвертер mp3 → JSON (tools/tts-worker.js). Пусто — rs-voice напрямую'),
       ('tts_voice', 'otabek', 'Голос rs-voice. otabek читает на uz, ru, en, de, es, it, fr, zh'),
       ('tts_max_length', '1500', 'Длина текста для озвучки, символов. Перевод бывает длиннее исходного текста'),
       ('tts_per_minute', '20', 'Озвучек в минуту на пользователя'),
       ('tts_per_day', '200', 'Озвучек в день на пользователя (сутки по Ташкенту)'),
       ('tts_total_chars_per_day', '50000',
        'Символов озвучки в день на всех, около часа речи: бережёт месячный лимит часов rs-voice')
on conflict (code) do nothing;

alter table project.ti_translator_usage
    drop constraint if exists ti_translator_usage_kind_chk;
alter table project.ti_translator_usage
    add constraint ti_translator_usage_kind_chk check (kind in ('translate', 'stt', 'tts'));

do
$$
    begin
        if not exists (select 1
                       from information_schema.columns c
                       where c.table_schema = 'project'
                         and c.table_name = 'ti_translator_languages'
                         and c.column_name = 'tts') then
            alter table project.ti_translator_languages
                add column tts boolean not null default false;
            update project.ti_translator_languages
            set tts        = true,
                updated_at = now()
            where code in ('uz', 'ru', 'en', 'de', 'es', 'it', 'fr', 'zh');
        end if;
    end
$$;
comment on column project.ti_translator_languages.tts is 'rs-voice читает на этом языке (POST /v1/tts). false — читает голос браузера';


-- =====================================================================================
-- 2. Озвучка: POST v1/ti/translator/tts
-- =====================================================================================

-- Стадия 10. reason — отказ, остальные поля тогда пустые. Кириллицу узбекского rs-voice понимает сам.
create or replace function project.ti_translator_tts_prepare(p_user uuid, p_text text, p_lang text)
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
    voice := coalesce(project.ti_translator_setting('tts_voice'), 'otabek');
    rsv_url := project.ti_translator_setting('rsvoice_url');
    tts_url := coalesce(project.ti_translator_setting('rsvoice_tts_url'), rsv_url || '/tts');
    rsv_key := project.ti_translator_setting('rsvoice_api_key');
    return next;
end
$$;

-- Стадия 40. Итог {reason}, сбой — в ti_translator_errors. Сам звук сюда не приходит: он бывает на
-- сотни килобайт, и стадия 50 берёт его из JS-стадии напрямую.
-- p_reason — отказ стадии 10. p_info — {reason, error} из JS-стадии 30.
create or replace function project.ti_translator_tts_finish(p_user uuid, p_reason text, p_info text)
    returns jsonb
    language plpgsql
as
$$
declare
    v        jsonb;
    v_reason text := nullif(btrim(p_reason), '');
begin
    if v_reason is not null then
        return jsonb_build_object('reason', v_reason);
    end if;
    begin
        v := p_info::jsonb;
        v_reason := left(v ->> 'reason', 30);
    exception
        when others then
            v := null;
    end;
    if v is null or jsonb_typeof(v) <> 'object' then
        v_reason := 'TTS_FAILED';
        v := jsonb_build_object('error', 'ответ JS-стадии не объект: ' || left(coalesce(p_info, 'null'), 1000));
    end if;
    if v_reason is not null then
        insert into project.ti_translator_errors (user_id, kind, provider, detail)
        values (p_user, 'tts', 'rsvoice', left(v_reason || ': ' || coalesce(v ->> 'error', 'без подробностей'), 2000));
    end if;
    return jsonb_build_object('reason', v_reason);
end
$$;

-- {langs, max_text_length, voice_max_bytes, stt, tts, categories}. Отличие от 05 — langs[].tts:
-- на этих языках читает rs-voice, если tts = true.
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

commit;


-- =====================================================================================
-- Проверка после накатки (по одному запросу)
-- =====================================================================================
-- Озвучка включена и ключ есть (самого ключа запрос не показывает): ждём true и true.
-- select project.ti_translator_flag(project.ti_translator_setting('tts_enabled')) as tts_enabled,
--        project.ti_translator_setting('rsvoice_api_key') is not null as key_filled;
--
-- Языки голоса: ждём 8 — de, en, es, fr, it, ru, uz, zh.
-- select string_agg(code, ', ' order by code), count(*) from project.ti_translator_languages where tts;
--
-- Функций стало 16.
-- select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
-- where n.nspname = 'project' and p.proname like 'ti\_translator\_%';
--
-- После нажатий на динамик — почему не прочитал сервер (пусто — сбоев нет):
-- select created_at, detail from project.ti_translator_errors where kind = 'tts' order by id desc limit 5;
