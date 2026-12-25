-- =====================================================================================
-- Аптеки easy-trip, откат: удаляет всё из 01, 02 и 03 вместе с данными, в том числе аптеки,
-- вписанные вручную. База — microservice.
--
-- Сначала — platon, чтобы страница не звала удалённые функции (запустить в консоли на platon):
--   begin;
--   delete from api_stages s using api_endpoints e where s.endpoint_id = e.id and e.path like 'v1/ti/pharmacy/%';
--   delete from api_endpoints e where e.path like 'v1/ti/pharmacy/%';
--   commit;
-- =====================================================================================

begin;
set local lock_timeout = '5s';
set local role project;

drop function if exists project.ti_pharmacy_nearest(text, text, text, text, text, text, timestamp);
drop function if exists project.ti_pharmacy_medicines(text, text, text, text);
drop function if exists project.ti_medicine_price_info(integer, text);
drop table if exists project.ti_medicine_prices;
drop table if exists project.ti_medicines;
drop table if exists project.ti_pharmacy_hours;
drop table if exists project.ti_pharmacies;
drop table if exists project.ti_pharmacy_areas;
drop function if exists project.ti_pharmacy_norm(text, text);

commit;

-- Проверка: ждём 0 и 0
select (select count(*) from pg_tables where schemaname = 'project' and (tablename like 'ti\_pharmac%' or tablename like 'ti\_medicine%')) as tables,
       (select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'project' and (p.proname like 'ti\_pharmac%' or p.proname like 'ti\_medicine%'))                                as functions;
