-- =====================================================================================
-- Откат 01-DDL.sql, 02-Фразы.sql, 04, 05 и 06: удаляет таблицы и функции переводчика ВМЕСТЕ С ДАННЫМИ
-- (история и сохранённые переводы пользователей, счётчики, сбои, журнал распознаваний, фразы,
-- языки, настройки с ключом).
-- Существующие таблицы не трогает. Записи с микрофона в project.files остаются (скрытые, state = 0).
-- База microservice. Сначала — эндпоинты в platon: раздел «Откат» в 00-Обзор.md, иначе
-- страница переводчика до отката будет получать ошибки функций.
-- =====================================================================================

begin;
set local lock_timeout = '5s';
set local role project;

-- Сначала функции: ti_translator_history_json принимает строку таблицы истории и держит таблицу
do
$$
    declare
        f regprocedure;
    begin
        for f in
            select p.oid::regprocedure
            from pg_proc p
                     join pg_namespace n on n.oid = p.pronamespace
            where n.nspname = 'project'
              and p.proname like 'ti\_translator\_%'
            loop
                execute format('drop function %s', f);
            end loop;
    end
$$;

drop table if exists project.ti_translator_languages;
drop table if exists project.ti_translator_stt_log;
drop table if exists project.ti_translator_phrases;
drop table if exists project.ti_translator_phrase_categories;
drop table if exists project.ti_translator_errors;
drop table if exists project.ti_translator_usage;
drop table if exists project.ti_translator_history;
drop table if exists project.ti_translator_settings;

commit;

-- Проверка: ждём 0 и 0.
-- select count(*) from pg_tables where schemaname = 'project' and tablename like 'ti\_translator\_%';
-- select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
-- where n.nspname = 'project' and p.proname like 'ti\_translator\_%';
