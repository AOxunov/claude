-- =====================================================================================
-- Аптеки easy-trip («Dorixonalar»), миграция 01 (25.12.2026): таблицы и функции в microservice.
--
-- Добавляет:
--   - ti_pharmacy_areas   — районы и города, к которым привязаны аптеки (названия на 4 языках);
--   - ti_pharmacies       — аптеки: из OpenStreetMap (source = 'osm') и вписанные вручную ('manual');
--   - ti_pharmacy_hours   — часы работы по дням недели, как place_working_hours у объектов;
--   - ti_medicines        — лекарства из реестра Минздрава: вещество, форма, нужен ли рецепт;
--   - ti_medicine_prices  — цены: предельные розничные (kind = 'limit') и цены сетей ('shop');
--   - функции для эндпоинтов P01: ti_pharmacy_nearest, ti_pharmacy_medicines и общая для поиска
--     ti_pharmacy_norm.
-- Почему не places: записи OpenStreetMap должны лежать отдельно от своих (лицензия ODbL), а многие
-- эндпоинты показывают places без фильтра по типу — аптеки попали бы в рекомендации и на карту.
-- Так же сделаны обменники (ti_exchange_points).
--
-- Существующие таблицы не меняются. Повторный запуск ничего не задвоит и данные не тронет.
--
-- Запуск: база microservice, весь файл одним прогоном (DataGrip: консоль на microservice,
-- Ctrl+A, Ctrl+Enter; psql: -v ON_ERROR_STOP=1 -f). Скрипт сам переходит на роль project.
-- Потом — 02-Аптеки.sql и 03-Лекарства.sql: это данные, без них функции отвечают пустым списком.
-- =====================================================================================

begin;
set local lock_timeout = '5s';
set local role project;


-- =====================================================================================
-- 1. Поиск: кириллица, латиница и английский приводятся к одной записи
-- =====================================================================================

-- «Парацетамол», «Paratsetamol» и «Paracetamol» дают одно и то же: paratsetamol. Регистр, апострофы и
-- удвоенные буквы не важны. p_x — чем считать латинскую x: 'ks' (Oxymed) или 'h' (узбекская x: Xorazm);
-- запрос ищется в обоих вариантах. Функция immutable: от неё зависят вычисляемые колонки search_text.
-- Поменяли правила — пересчитайте колонки: update … set name = name.
-- pg_c_utf8 (есть в любой базе PostgreSQL 17) — чтобы заглавная кириллица стала строчной при любой локали базы.
create or replace function project.ti_pharmacy_norm(p text, p_x text default 'ks')
    returns text
    language sql
    immutable
    parallel safe
as
$$
select btrim(regexp_replace(regexp_replace(c.s, '([a-z])\1+', '\1', 'g'), '[^a-z0-9]+', ' ', 'g'))
from (select translate(lower(p collate pg_catalog.pg_c_utf8),
                       'абвгдежзийклмнопрстуфхыэўқғҳіáıńóúǵéöüğъьʻʼ''’‘`´ʹ®™©',
                       'abvgdejziyklmnoprstufhieokghiainougeoug') as s) a
         cross join lateral (select replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(
                       replace(replace(a.s, 'щ', 'sh'), 'ш', 'sh'), 'ч', 'ch'), 'ц', 'ts'), 'ю', 'yu'), 'я', 'ya'), 'ё', 'yo'),
                       'ş', 'sh'), 'ç', 'ch'), 'kh', 'h'), 'zh', 'j'), 'ph', 'f'), 'th', 't') as s) b
         -- c перед e, i, y — «ц», иначе «к»; ch остаётся
         cross join lateral (select replace(replace(replace(replace(translate(
                       replace(replace(replace(replace(b.s, 'ce', 'tse'), 'ci', 'tsi'), 'cy', 'tsy'), 'ch', '~'),
                       'cqw', 'kkv'), '~', 'ch'), 'x', p_x), 'y', 'i'), '_', ' ') as s) c
$$;
comment on function project.ti_pharmacy_norm(text, text) is 'Ключ поиска по аптекам и лекарствам: общая запись для кириллицы, латиницы и английского';


-- =====================================================================================
-- 2. Аптеки
-- =====================================================================================

create table if not exists project.ti_pharmacy_areas
(
    id          integer      not null primary key,
    name_uz     varchar(150) not null,
    name_la     varchar(150) not null,
    name_ru     varchar(150) not null,
    name_en     varchar(150) not null,
    region_id   integer,
    search_text text generated always as (project.ti_pharmacy_norm(name_uz || ' ' || name_la || ' ' || name_ru || ' ' || name_en)) stored
);
comment on table project.ti_pharmacy_areas is 'Районы и города аптек. id — номер границы в OpenStreetMap, region_id — область из lists (type_id = 1)';
comment on column project.ti_pharmacy_areas.name_uz is 'Узбекский, кириллица; name_la — латиница';

create table if not exists project.ti_pharmacies
(
    id           bigint generated always as identity primary key,
    source       varchar(20)      not null default 'manual',
    ext_id       varchar(100)     not null,
    name         varchar(200),
    name_la      varchar(200),
    name_ru      varchar(200),
    chain        varchar(30),
    area_id      integer references project.ti_pharmacy_areas (id),
    address_uz   varchar(300),
    address_la   varchar(300),
    address_ru   varchar(300),
    address_en   varchar(300),
    lat          double precision not null,
    lng          double precision not null,
    phone        varchar(20),
    is_24_7      boolean          not null default false,
    has_delivery boolean          not null default false,
    rating       numeric(2, 1),
    is_active    boolean          not null default true,
    is_locked    boolean          not null default false,
    created_at   timestamptz      not null default now(),
    updated_at   timestamptz      not null default now(),
    search_text  text generated always as (project.ti_pharmacy_norm(
            coalesce(name, '') || ' ' || replace(replace(coalesce(name, ''), ' ', ''), '-', '') || ' ' || coalesce(name_la, '') || ' ' ||
            coalesce(name_ru, '') || ' ' || coalesce(chain, '') || ' ' || coalesce(address_uz, '') || ' ' || coalesce(address_la, '') || ' ' || coalesce(address_ru, '') || ' ' ||
            coalesce(address_en, ''))) stored,
    constraint ti_pharmacies_source_ext_id_key unique (source, ext_id),
    constraint ti_pharmacies_lat_check check (lat between 37 and 46),
    constraint ti_pharmacies_lng_check check (lng between 55.5 and 73.5),
    constraint ti_pharmacies_phone_check check (phone ~ '^\+998[0-9]{9}$'),
    constraint ti_pharmacies_rating_check check (rating between 1 and 5)
);
comment on table project.ti_pharmacies is 'Аптеки раздела «Dorixonalar». osm — из OpenStreetMap (02-Аптеки.sql), manual — вписанные вручную';
comment on column project.ti_pharmacies.ext_id is 'Ключ в источнике: node/123 у osm, любой уникальный код у manual';
comment on column project.ti_pharmacies.name is 'Как на вывеске. Пусто — страница пишет «Dorixona» на своём языке';
comment on column project.ti_pharmacies.name_la is 'Латиницей, если вывеска кириллицей; name_ru — по-русски. Пусто — берётся name';
comment on column project.ti_pharmacies.chain is 'Код сети: oxymed, 999, dori-darmon. По нему подбираются цены сети (ti_medicine_prices.chain)';
comment on column project.ti_pharmacies.address_la is 'Улица и дом. Если дома нет, это ближайшая к точке улица по карте';
comment on column project.ti_pharmacies.is_24_7 is 'Круглосуточно: строки в ti_pharmacy_hours тогда не нужны';
comment on column project.ti_pharmacies.has_delivery is 'Доставка. Кнопка «Yetkazib berish» появится на странице, когда true станет хотя бы у одной аптеки';
comment on column project.ti_pharmacies.rating is 'Оценка от 1 до 5. Пусто — звезда не показывается';
comment on column project.ti_pharmacies.is_locked is 'Строку правили руками: обновление из источника её не трогает';

create index if not exists ti_pharmacies_area_id_i on project.ti_pharmacies (area_id);

create table if not exists project.ti_pharmacy_hours
(
    pharmacy_id bigint   not null references project.ti_pharmacies (id) on delete cascade,
    day_of_week smallint not null,
    open_time   time     not null,
    close_time  time     not null,
    primary key (pharmacy_id, day_of_week, open_time),
    constraint ti_pharmacy_hours_day_check check (day_of_week between 1 and 7),
    constraint ti_pharmacy_hours_time_check check (open_time <> close_time)
);
comment on table project.ti_pharmacy_hours is 'Часы работы. 1 — понедельник, 7 — воскресенье. Обед — две строки на день. Закрытие раньше открытия — работают за полночь. Нет строк и is_24_7 = false — часы неизвестны';


-- =====================================================================================
-- 3. Лекарства
-- =====================================================================================

create table if not exists project.ti_medicines
(
    id           integer      not null primary key,
    name         varchar(300) not null,
    name_la      varchar(300),
    dispensing   varchar(4)   not null,
    substance    varchar(500),
    substance_en varchar(500),
    aliases      text,
    forms        varchar(12)[] not null,
    name_key     text generated always as (project.ti_pharmacy_norm(name)) stored,
    search_text  text generated always as (project.ti_pharmacy_norm(
            name || ' ' || coalesce(name_la, '') || ' ' || coalesce(substance, '') || ' ' || coalesce(substance_en, '') || ' ' ||
            coalesce(aliases, ''))) stored,
    constraint ti_medicines_dispensing_check check (dispensing in ('otc', 'rx', 'both'))
);
comment on table project.ti_medicines is 'Лекарства из реестра Минздрава (data.egov.uz, 1-007-0085). Одна строка — торговое название и условие отпуска. Загружается целиком: 03-Лекарства.sql';
comment on column project.ti_medicines.dispensing is 'otc — без рецепта, rx — по рецепту, both — зависит от упаковки';
comment on column project.ti_medicines.substance is 'Действующее вещество по-русски, substance_en — международное название';
comment on column project.ti_medicines.aliases is 'Другие названия вещества и зарубежные марки: ищут «Tylenol», находят парацетамол';
comment on column project.ti_medicines.forms is 'Формы: tablet, capsule, syrup, liquid, cream, drops, supp, spray, powder, patch, injection, infusion, herb, other';

create table if not exists project.ti_medicine_prices
(
    id          bigint generated always as identity primary key,
    medicine_id integer        not null references project.ti_medicines (id) on delete cascade,
    kind        varchar(5)     not null,
    chain       varchar(30),
    pack        varchar(400)   not null,
    country     varchar(2),
    price       numeric(12, 2) not null,
    priced_at   date           not null,
    constraint ti_medicine_prices_kind_check check (kind in ('limit', 'shop')),
    constraint ti_medicine_prices_chain_check check ((kind = 'shop') = (chain is not null)),
    constraint ti_medicine_prices_price_check check (price > 0)
);
comment on table project.ti_medicine_prices is 'Цены, сум. limit — предельная розничная цена (mpa.uz), дороже продавать нельзя; shop — цена в сети аптек chain (сейчас «Дори-Дармон», data.egov.uz, 4-025-0007)';
comment on column project.ti_medicine_prices.country is 'Страна производителя, код ISO; есть только у цен сетей';
comment on column project.ti_medicine_prices.priced_at is 'На какую дату цена';

create index if not exists ti_medicine_prices_medicine_id_i on project.ti_medicine_prices (medicine_id, kind, price);


-- =====================================================================================
-- 4. GET v1/ti/pharmacy/nearest
-- =====================================================================================

-- Аптеки рядом. Все параметры — текст, как приходят из адреса; мусор не роняет запрос.
--   p_lat, p_lng — где посетитель. Пусто или не Узбекистан — центр Ташкента, located = false;
--   p_q          — название, улица, район или город: ищем по всей стране;
--   p_filters    — через запятую: open (сейчас открыто), all_day (24/7), delivery, near (до 1 км);
--   p_now        — время в Ташкенте, для проверок.
-- Без p_q берутся аптеки в 5 км. Их меньше пяти или при фильтре open нет ни одной открытой — в 20, 100 км,
-- потом по всей стране: ночью важна ближайшая дежурная, даже если до неё ехать.
create or replace function project.ti_pharmacy_nearest(p_lat text, p_lng text, p_q text default null,
                                                       p_filters text default null, p_limit text default null,
                                                       p_locale text default null, p_now timestamp default null)
    returns jsonb
    language plpgsql
    stable
as
$$
declare
    v_now     timestamp        := coalesce(p_now, now() at time zone 'Asia/Tashkent');
    v_dow     integer          := extract(isodow from v_now);
    v_time    time             := v_now::time;
    v_lat     double precision := case when pg_input_is_valid(p_lat, 'double precision') then p_lat::double precision end;
    v_lng     double precision := case when pg_input_is_valid(p_lng, 'double precision') then p_lng::double precision end;
    v_located boolean;
    v_lang    text             := case when p_locale in ('uz', 'la', 'ru') then p_locale when p_locale = 'qq' then 'la' else 'en' end;
    v_filters text[]           := string_to_array(coalesce(p_filters, ''), ',');
    v_limit   integer          := case when p_limit ~ '^[0-9]{1,3}$' then least(greatest(p_limit::integer, 1), 100) else 50 end;
    v_ks      text[];
    v_h       text[];
    v_result  jsonb;
begin
    v_located := coalesce(v_lat between 37 and 46 and v_lng between 55.5 and 73.5, false);
    if not v_located then
        v_lat := 41.311081;
        v_lng := 69.240562;
    end if;

    -- Слова запроса; «аптека» есть у всех, она поиску мешает
    select array_agg(w.a order by w.n), array_agg(w.b order by w.n)
    into v_ks, v_h
    from unnest(string_to_array(project.ti_pharmacy_norm(left(p_q, 100)), ' '),
                string_to_array(project.ti_pharmacy_norm(left(p_q, 100), 'h'), ' ')) with ordinality as w(a, b, n)
    where length(w.a) > 1
      and w.a not in ('apteka', 'apteki', 'aptek', 'doriksona', 'dorihona', 'doriksonalar', 'dorihonalar', 'farmatsi', 'farmatsies');

    -- «zzzz» после сокращения — одна буква: это не «покажи всё», а «ничего не найдено»
    if v_ks is null and length(btrim(p_q)) > 1 and project.ti_pharmacy_norm(p_q) ~ '^[a-z]$' then
        v_ks := array ['~'];
        v_h := v_ks;
    end if;

    with regions as (select l.id, project.ti_pharmacy_norm(concat_ws(' ', l.name1, l.name2, l.name3, l.name4)) as search_text
                     from project.lists l
                     where l.type_id = 1),
         found as (select p.id, p.name, p.name_la, p.name_ru, p.rating, p.lat, p.lng, p.phone, p.is_24_7, p.has_delivery,
                          case v_lang when 'uz' then p.address_uz when 'la' then p.address_la when 'ru' then p.address_ru
                                      else p.address_en end as address,
                          case v_lang when 'uz' then a.name_uz when 'la' then a.name_la when 'ru' then a.name_ru
                                      else a.name_en end    as area,
                          ' ' || a.search_text || ' ' as area_text,
                          ' ' || r.search_text || ' ' as region_text,
                          12742000 * asin(sqrt(least(1,
                                  power(sin(radians(p.lat - v_lat) / 2), 2) +
                                  cos(radians(v_lat)) * cos(radians(p.lat)) * power(sin(radians(p.lng - v_lng) / 2), 2)))) as distance
                   from project.ti_pharmacies p
                            left join project.ti_pharmacy_areas a on a.id = p.area_id
                            left join regions r on r.id = a.region_id
                   where p.is_active
                     and (not 'delivery' = any (v_filters) or p.has_delivery)
                     and (not 'all_day' = any (v_filters) or p.is_24_7)
                     -- Каждое слово запроса — начало какого-нибудь слова в названии, адресе, районе или области.
                     -- Или запрос слитно: «Окси мед» — это Oxymed
                     and (v_ks is null
                       or ' ' || p.search_text like '% ' || array_to_string(v_ks, '') || '%'
                       or not exists (select 1
                                      from unnest(v_ks, v_h) as w(a, b)
                                      where concat_ws(' ', '', p.search_text, a.search_text, r.search_text) not like '% ' || w.a || '%'
                                        and concat_ws(' ', '', p.search_text, a.search_text, r.search_text) not like '% ' || w.b || '%'))),
         ranked as (select f.*,
                           -- «Самарканд» — сначала город, потом область, потом улица Самарканд Дарвоза в Ташкенте
                           case when v_ks is null then 0
                                when f.area_text like '% ' || array_to_string(v_ks, ' ') || ' %'
                                    or f.area_text like '% ' || array_to_string(v_h, ' ') || ' %' then 0
                                when f.region_text like '% ' || array_to_string(v_ks, ' ') || ' %'
                                    or f.region_text like '% ' || array_to_string(v_h, ' ') || ' %' then 1
                                else 2 end as rank
                    from found f),
         -- Искали другой город: считаем не от посетителя, а от середины найденного
         origin as (select case when min(r.distance) > 30000 then avg(r.lat) end as lat, avg(r.lng) as lng
                    from ranked r
                    where v_ks is not null
                      and r.rank = (select min(m.rank) from ranked m)),
         timed as (select f.*, h.span, h.opens, h.opens_in,
                          case when f.is_24_7 or h.is_open then 'open' when h.is_open is null then 'unknown' else 'closed' end as status
                   from ranked f
                            left join lateral (
                       select bool_or(x.is_now)                                    as is_open,
                              max(x.span) filter (where x.is_now)                  as span,
                              (array_agg(x.open_time order by x.wait))[1]          as opens,
                              (array_agg(x.wait_days order by x.wait))[1]          as opens_in
                       from (select left(h.open_time::text, 5) as open_time,
                                    left(h.open_time::text, 5) || '–' || left(h.close_time::text, 5) as span,
                                    (h.day_of_week = v_dow and v_time >= h.open_time
                                        and (v_time < h.close_time or h.close_time < h.open_time))
                                        or (h.day_of_week = (v_dow + 5) % 7 + 1 and h.close_time < h.open_time
                                        and v_time < h.close_time)                 as is_now,
                                    -- через сколько дней откроется: сегодняшнее время уже прошло — через неделю
                                    d.days                                         as wait_days,
                                    d.days * interval '1 day' + (h.open_time - v_time) as wait
                             from project.ti_pharmacy_hours h
                                      cross join lateral (select (h.day_of_week - v_dow + 7) % 7
                                                                     + case when h.day_of_week = v_dow and h.open_time <= v_time then 7 else 0 end as days) d
                             where h.pharmacy_id = f.id) x
                       ) h on true),
         radius as (select case
                               when 'near' = any (v_filters) then 1000
                               when v_ks is not null then 3000000
                               else (select r
                                     from unnest(array [5000, 20000, 100000, 3000000]) as r
                                     where r = 3000000
                                        or (select count(*) >= 5 and bool_or(t.status = 'open' or not 'open' = any (v_filters))
                                            from timed t
                                            where t.distance <= r)
                                     order by r
                                     limit 1) end as m),
         picked as (select t.* from timed t cross join radius where t.distance <= radius.m),
         shown as (select p.*, row_number() over (order by p.rank,
                             coalesce(power(p.lat - o.lat, 2) + power((p.lng - o.lng) * cos(radians(o.lat)), 2), p.distance), p.id) as n
                   from picked p
                            cross join origin o
                   where not 'open' = any (v_filters)
                      or p.status = 'open')
    select jsonb_build_object(
                   'located', v_located,
                   'total', (select count(*) from shown),
                   -- сколько рядом аптек с неизвестными часами: фильтр «сейчас открыто» их прячет
                   'unknown_hours', (select count(*) from picked where status = 'unknown'),
                   'has_delivery', exists (select 1 from project.ti_pharmacies d where d.is_active and d.has_delivery),
                   'items', coalesce((select jsonb_agg(jsonb_build_object(
                                                               'id', s.id,
                                                               'name', case v_lang when 'uz' then s.name when 'ru' then coalesce(s.name_ru, s.name)
                                                                                   else coalesce(s.name_la, s.name) end,
                                                               'rating', s.rating,
                                                               'address', s.address,
                                                               'area', s.area,
                                                               'lat', s.lat,
                                                               'lng', s.lng,
                                                               'distance', case when v_located then round(s.distance)::integer end,
                                                               'phone', s.phone,
                                                               'delivery', s.has_delivery,
                                                               'status', s.status,
                                                               'all_day', s.is_24_7,
                                                               'hours', s.span,
                                                               'opens', case when s.status = 'closed' then s.opens end,
                                                               'opens_in', case when s.status = 'closed' then s.opens_in end)
                                                       order by s.n)
                                      from shown s
                                      where s.n <= v_limit), '[]'::jsonb))
    into v_result;
    return v_result;
end
$$;
comment on function project.ti_pharmacy_nearest(text, text, text, text, text, text, timestamp) is 'Аптеки рядом или по запросу, с часами на сейчас: GET v1/ti/pharmacy/nearest';


-- =====================================================================================
-- 5. GET v1/ti/pharmacy/medicines
-- =====================================================================================

-- Поиск лекарства по названию, веществу или зарубежной марке.
--   p_filters — otc: только то, что продают без рецепта.
-- Ничего не нашлось — предлагаем похожее по написанию (similar = true).
create or replace function project.ti_pharmacy_medicines(p_q text, p_filters text default null, p_limit text default null,
                                                         p_locale text default null)
    returns jsonb
    language plpgsql
    stable
    set search_path = project, public, pg_temp
as
$$
declare
    v_ru      boolean := p_locale in ('uz', 'ru');
    v_otc     boolean := 'otc' = any (string_to_array(coalesce(p_filters, ''), ','));
    v_limit   integer := case when p_limit ~ '^[0-9]{1,2}$' then least(greatest(p_limit::integer, 1), 50) else 10 end;
    v_q       text    := ti_pharmacy_norm(coalesce(left(p_q, 100), ''));
    v_h       text    := ti_pharmacy_norm(coalesce(left(p_q, 100), ''), 'h');
    v_ids     integer[];
    v_total   integer := 0;
    v_similar boolean := false;
begin
    if length(v_q) < 2 then
        return jsonb_build_object('total', 0, 'similar', false, 'items', '[]'::jsonb);
    end if;

    select array_agg(x.id order by x.n) filter (where x.n <= v_limit), count(*)
    into v_ids, v_total
    from (select m.id,
                 row_number() over (order by
                     case when m.name_key in (v_q, v_h) then 0
                          when m.name_key like v_q || '%' or m.name_key like v_h || '%' then 1
                          when ' ' || m.name_key like '% ' || v_q || '%' then 2
                          else 3 end,
                     case m.dispensing when 'otc' then 0 when 'both' then 1 else 2 end,
                     -- капельницы и уколы — после того, что принимают сами
                     m.forms <@ array ['injection', 'infusion']::varchar[],
                     not exists (select 1 from ti_medicine_prices p where p.medicine_id = m.id and p.kind = 'shop'),
                     length(m.name), m.name, m.id) as n
          from ti_medicines m
          where (not v_otc or m.dispensing in ('otc', 'both'))
            and not exists (select 1
                            from unnest(string_to_array(v_q, ' '), string_to_array(v_h, ' ')) as w(a, b)
                            -- одна буква или цифра ищется целым словом: «vitamin C» — не всё подряд на «к»
                            where ' ' || m.search_text || ' ' not like '% ' || w.a || case when length(w.a) = 1 then ' %' else '%' end
                              and ' ' || m.search_text || ' ' not like '% ' || w.b || case when length(w.b) = 1 then ' %' else '%' end)) x;

    if v_total = 0 and length(v_q) >= 4 then
        begin
            select array_agg(x.id order by x.s desc, x.id), count(*)
            into v_ids, v_total
            from (select m.id, similarity(m.name_key, v_q) as s
                  from ti_medicines m
                  where (not v_otc or m.dispensing in ('otc', 'both'))
                    and similarity(m.name_key, v_q) >= 0.4
                  order by s desc, m.id
                  limit 5) x;
        exception
            when undefined_function then v_total := 0;      -- нет расширения pg_trgm: просто без подсказок
        end;
        v_similar := v_total > 0;
    end if;

    return jsonb_build_object(
            'total', v_total,
            'similar', v_similar,
            'items', coalesce((select jsonb_agg(jsonb_build_object(
                                                        'id', m.id,
                                                        'name', case when v_ru then m.name else coalesce(m.name_la, m.name) end,
                                                        'dispensing', m.dispensing,
                                                        'substance', case when v_ru then coalesce(m.substance, m.substance_en)
                                                                          else coalesce(m.substance_en, m.substance) end,
                                                        'forms', to_jsonb(m.forms),
                                                        'shop', s.info,
                                                        'limit', l.info)
                                                order by array_position(v_ids, m.id))
                               from ti_medicines m
                                        left join lateral ti_medicine_price_info(m.id, 'shop') as s(info) on true
                                        left join lateral ti_medicine_price_info(m.id, 'limit') as l(info) on true
                               where m.id = any (v_ids)), '[]'::jsonb));
end
$$;
comment on function project.ti_pharmacy_medicines(text, text, text, text) is 'Поиск лекарства: GET v1/ti/pharmacy/medicines';

-- Цены одного вида: от и до, дата и до 20 упаковок. Нет цен — null
create or replace function project.ti_medicine_price_info(p_medicine integer, p_kind text)
    returns jsonb
    language sql
    stable
as
$$
select case when count(*) > 0
                then jsonb_build_object('from', min(x.price), 'to', max(x.price), 'date', max(x.priced_at), 'chain', min(x.chain),
                                        'count', count(*),
                                        'packs', jsonb_agg(jsonb_build_object('pack', x.pack, 'country', x.country, 'price', x.price)
                                                           order by x.n) filter (where x.n <= 20)) end
from (select p.*, row_number() over (order by p.price, p.pack, p.id) as n
      from project.ti_medicine_prices p
      where p.medicine_id = p_medicine
        and p.kind = p_kind) x
$$;

commit;


-- =====================================================================================
-- Проверка после накатки (по одному запросу)
-- =====================================================================================
-- Таблицы: ждём 5. Функции: ждём 4.
-- select count(*) from pg_tables where schemaname = 'project' and tablename in
--     ('ti_pharmacy_areas', 'ti_pharmacies', 'ti_pharmacy_hours', 'ti_medicines', 'ti_medicine_prices');
-- select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
-- where n.nspname = 'project' and p.proname in
--     ('ti_pharmacy_norm', 'ti_pharmacy_nearest', 'ti_pharmacy_medicines', 'ti_medicine_price_info');
--
-- Поиск не различает алфавиты: ждём одно и то же слово paratsetamol трижды.
-- select project.ti_pharmacy_norm(x) from unnest(array ['ПАРАЦЕТАМОЛ', 'Paratsetamol', 'Paracetamol']) x;
