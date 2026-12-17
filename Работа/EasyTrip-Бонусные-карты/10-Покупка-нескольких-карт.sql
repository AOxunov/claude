-- =====================================================================================
-- Миграция 10 (14.12.2026, дополнена 17.12.2026 под экран корзины): покупка нескольких карт одним платежом.
--
-- До неё заказ (POST v1/ti/bonus/card/buy, P04) — одна карта на платёж: payment_id в ti_bonus_cards был
-- уникальным. Теперь один платёж может оплатить несколько карт — разных типов и по нескольку штук.
--
-- Добавляет:
--   - снимает уникальность ti_bonus_cards.payment_id (вместо неё обычный индекс);
--   - настройки card_order_max_count — сколько карт в одном заказе (10) и card_order_max_amount —
--     наибольшая сумма заказа в тийинах (150 000 000 — столько касса Realsoft обязана принимать по
--     00-Обзор.md; касса принимает больше — поднять и настройку). Пусто: 10 карт, сумма без предела;
--   - ti_bonus_cards_limits — пределы заказа из этих настроек: их проверяет cards/buy и показывает card-types;
--   - ti_bonus_cards_order — карты к платежу по составу заказа;
--   - ti_bonus_app_cards_buy — заказ нескольких карт из приложения (POST v1/ti/bonus/cards/buy, P05). Строка
--     с количеством 0 пропускается: приложение может прислать корзину целиком, с невыбранными картами.
-- Меняет — теперь со всеми картами платежа; для платежа с одной картой всё как раньше:
--   - ti_bonus_on_payment_status — оплата активирует, отказ отменяет, возврат отзывает все карты платежа;
--   - ti_bonus_rp_info — в чеке строка на каждую карту, проверки — по всем картам заказа;
--   - ti_bonus_rp_cancel — возврат, только если ни одной картой заказа не пользовались.
-- Меняет из 08:
--   - ti_bonus_app_card_types (GET v1/ti/bonus/card-types) — у каждого типа ещё order_max_count и
--     order_max_uzs: пределы заказа, чтобы приложение не давало набрать в корзину больше. Поля новые, поэтому
--     функция пересоздаётся; стадия P03 берёт select *, в platon ничего менять не нужно.
-- card/buy (одна карта) не меняется. Повторный запуск ничего не ломает.
--
-- Запуск: база microservice, весь файл одним прогоном (DataGrip: консоль на microservice,
-- Ctrl+A, Ctrl+Enter). Скрипт сам переходит на роль project. Нужны 01, 07, 08, 09.
-- =====================================================================================

begin;
set local lock_timeout = '5s';
set local role project;


-- =====================================================================================
-- 1. Один платёж — несколько карт
-- =====================================================================================

alter table project.ti_bonus_cards
    drop constraint if exists ti_bonus_cards_payment_id_key;
create index if not exists ti_bonus_cards_payment_idx on project.ti_bonus_cards (payment_id);
comment on column project.ti_bonus_cards.payment_id is
    'Платёж RealPay за карту. Один платёж может оплатить несколько карт (заказ cards/buy, миграция 10)';


-- =====================================================================================
-- 2. Настройки заказа
-- =====================================================================================

insert into project.ti_bonus_settings (code, value, comment)
values ('card_order_max_count', '10',
        'Сколько карт можно купить одним заказом (POST v1/ti/bonus/cards/buy). Пусто — 10'),
       ('card_order_max_amount', '150000000',
        'Наибольшая сумма одного заказа карт в тийинах (POST v1/ti/bonus/cards/buy): не больше max_amount '
            || 'кассы Realsoft в RealPay, иначе оплату не примет касса. Пусто — без предела')
on conflict (code) do nothing;

-- Пределы заказа карт из настроек — одни и те же для проверки в cards/buy и для card-types:
-- max_count — сколько карт можно в одном заказе (пусто или не число — 10), max_amount — наибольшая сумма
-- заказа в тийинах (пусто или не число — null, без предела).
create or replace function project.ti_bonus_cards_limits()
    returns table
            (
                max_count  integer,
                max_amount numeric
            )
    language sql
    stable
as
$$
select case when s.c ~ '^[0-9]{1,6}$' then s.c::integer else 10 end,
       case when s.a ~ '^[0-9]{1,15}$' then s.a::numeric end
from (select project.ti_bonus_setting('card_order_max_count') as c,
             project.ti_bonus_setting('card_order_max_amount') as a) s
$$;


-- =====================================================================================
-- 3. Заказ нескольких карт
-- =====================================================================================

-- Карты к платежу по составу заказа p_items — объект «код карты: сколько штук», например
-- {"X2": 2, "X5": 1}. Цена каждой карты — по курсу ЦБ на сегодня, сумма платежа должна быть равна сумме
-- цен. Карты у платежа уже есть — возвращает их, новых не создаёт. Возвращает id карт.
create or replace function project.ti_bonus_cards_order(p_payment_id uuid, p_items jsonb,
                                                        p_referrer_user_id uuid default null)
    returns uuid[]
    language plpgsql
as
$$
declare
    t       project.realpay_transaction%rowtype;
    v_ids   uuid[];
    v_bad   text;
    v_total numeric;
begin
    select * into t from project.realpay_transaction rt where rt.id = p_payment_id for update;
    if not found or t.state is distinct from 1 then
        raise exception 'Платёж % не найден', p_payment_id;
    end if;

    select array_agg(c.id order by c.id) into v_ids from project.ti_bonus_cards c where c.payment_id = p_payment_id;
    if v_ids is not null then
        return v_ids;
    end if;
    if t.status <> 'NEW' then
        raise exception 'Платёж % уже в статусе %', p_payment_id, t.status;
    end if;
    if exists (select 1 from project.ti_bonus_discounts d where d.payment_id = p_payment_id) then
        raise exception 'Платёж % — оплата объекту, а не покупка карты', p_payment_id;
    end if;
    if jsonb_typeof(p_items) is distinct from 'object' or p_items = '{}'::jsonb then
        raise exception 'Состав заказа пуст или не объект: %', p_items;
    end if;

    select x.key
    into v_bad
    from jsonb_each(p_items) x
    where x.value::text !~ '^[1-9][0-9]{0,5}$'
       or not exists (select 1
                      from project.ti_bonus_card_types ct
                      where ct.code = x.key
                        and ct.state = 1
                        and ct.is_on_sale)
    limit 1;
    if found then
        raise exception 'Заказ %: карта % не продаётся или количество не целое положительное', p_items, v_bad;
    end if;

    select sum(x.value::integer * project.ti_bonus_to_tiyin(q.pay_amount))
    into v_total
    from jsonb_each(p_items) x
             cross join lateral project.ti_bonus_card_quote(x.key) q;
    if t.amount is distinct from v_total then
        raise exception 'Сумма платежа % тийинов не равна цене заказа %: % тийинов по курсу ЦБ на сегодня',
            t.amount, p_items, v_total;
    end if;

    with ins as (
        insert into project.ti_bonus_cards (card_type_id, user_id, referrer_user_id, price_usd, total_usd, initial_usd,
                                            accrual_usd, accrual_interval, burn_usd, burn_interval,
                                            payment_id, pay_amount, pay_currency, rate, rate_date)
            select ct.id, t.user_id, nullif(p_referrer_user_id, t.user_id), ct.price_usd, ct.total_usd, ct.initial_usd,
                   ct.accrual_usd, ct.accrual_interval, ct.burn_usd, ct.burn_interval,
                   t.id, q.pay_amount, 'UZS', q.rate, q.rate_date
            from jsonb_each(p_items) x
                     cross join lateral project.ti_bonus_card_quote(x.key) q
                     join project.ti_bonus_card_types ct on ct.id = q.card_type_id
                     cross join generate_series(1, x.value::integer) g
            returning id)
    select array_agg(ins.id order by ins.id)
    into v_ids
    from ins;
    return v_ids;
end;
$$;


-- Ответ cards/buy без заказа: поля те же, все пустые, reason — причина.
create or replace function project.ti_bonus_cards_buy_fail(p_reason varchar)
    returns jsonb
    language sql
    immutable
as
$$
select jsonb_build_object('payment_id', null, 'kassa_id', null, 'amount', null, 'count', null, 'price_usd', null,
                          'price_uzs', null, 'rate', null, 'rate_date', null, 'items', null, 'reason', p_reason)
$$;


-- Заказ нескольких карт: один платёж на кассу Realsoft в тийинах по курсу ЦБ на сегодня и по карте PENDING
-- на каждую купленную. Дальше — как у card/buy: приложение платит через RealPay ровно amount, оплата
-- активирует все карты заказа.
-- Состав — p_items: JSON-массив, элемент — {"code": "X2", "quantity": 2} (quantity по умолчанию 1) или
-- просто код "X2". Без p_items — одна позиция p_code и p_quantity (по умолчанию 1); p_items есть —
-- p_code и p_quantity не смотрим. Одинаковые коды складываются. Количество 0 — невыбранная карта корзины:
-- строка пропускается (и её код не проверяется), так что приложение может прислать корзину целиком.
-- Тот же незавершённый заказ (тот же состав и та же сумма) за последние 25 минут возвращается снова:
-- двойное нажатие не плодит платежи. Одновременные запросы одного пользователя идут по очереди.
-- reason, если заказа нет: NO_USER; NO_ITEMS — состав пуст или у всех строк 0; BAD_ITEMS — items не массив,
-- элемент не код и не объект с code; BAD_QUANTITY — количество не целое от 0; BAD_TYPE — такой карты нет в
-- продаже; TOO_MANY — карт больше max_count (ti_bonus_cards_limits); NO_KASSA, NO_OWNER, NO_RATE — как у
-- card/buy; TOO_MUCH — сумма больше max_amount.
create or replace function project.ti_bonus_app_cards_buy(p_user_id uuid, p_items text, p_code text default null,
                                                          p_quantity text default null, p_referrer text default null)
    returns jsonb
    language plpgsql
as
$$
declare
    v_raw    text    := nullif(btrim(coalesce(p_items, '')), '');
    v_items  jsonb;
    v_comp   jsonb   := '{}'; -- состав: код карты -> сколько штук
    v_count  integer := 0;
    v_el     jsonb;
    v_c      text;
    v_q      text;
    v_n      integer;
    v_max_n  integer; -- пределы заказа из ti_bonus_cards_limits
    v_max_a  numeric;
    v_kassa  varchar := project.ti_bonus_setting('card_kassa_id');
    v_place  uuid;
    v_owner  uuid;
    v_mid    uuid;
    v_lines  jsonb;
    v_amount numeric;
    v_usd    numeric;
    v_uzs    numeric;
    v_rate   numeric;
    v_rdate  date;
    v_pay    uuid;
begin
    if p_user_id is null then
        return project.ti_bonus_cards_buy_fail('NO_USER');
    end if;

    if v_raw is not null then
        v_items := project.ti_bonus_try_jsonb(v_raw);
        if v_items is null or jsonb_typeof(v_items) not in ('array', 'null') then
            return project.ti_bonus_cards_buy_fail('BAD_ITEMS');
        end if;
        if jsonb_typeof(v_items) = 'null' then
            v_items := null;
        end if;
    end if;

    if v_items is not null then
        for v_el in select x.value from jsonb_array_elements(v_items) x
            loop
                case jsonb_typeof(v_el)
                    when 'string' then v_c := jsonb_build_array(v_el) ->> 0;
                                       v_q := '1';
                    when 'object' then v_c := v_el ->> 'code';
                                       v_q := coalesce(v_el ->> 'quantity', '1');
                    else return project.ti_bonus_cards_buy_fail('BAD_ITEMS');
                    end case;
                v_c := upper(btrim(coalesce(v_c, '')));
                if v_c = '' then
                    return project.ti_bonus_cards_buy_fail('BAD_ITEMS');
                end if;
                v_n := case when btrim(v_q) ~ '^[0-9]{1,6}$' then btrim(v_q)::integer end;
                if v_n is null then
                    return project.ti_bonus_cards_buy_fail('BAD_QUANTITY');
                end if;
                -- 0 — невыбранная карта корзины: строку пропускаем
                if v_n > 0 then
                    v_comp := jsonb_set(v_comp, array [v_c], to_jsonb(coalesce((v_comp ->> v_c)::integer, 0) + v_n));
                    v_count := v_count + v_n;
                end if;
            end loop;
    elsif btrim(coalesce(p_code, '')) <> '' then
        v_q := coalesce(nullif(btrim(p_quantity), ''), '1');
        v_n := case when v_q ~ '^[0-9]{1,6}$' then v_q::integer end;
        if v_n is null then
            return project.ti_bonus_cards_buy_fail('BAD_QUANTITY');
        end if;
        if v_n > 0 then
            v_comp := jsonb_build_object(upper(btrim(p_code)), v_n);
            v_count := v_n;
        end if;
    end if;

    if v_comp = '{}'::jsonb then
        return project.ti_bonus_cards_buy_fail('NO_ITEMS');
    end if;
    if exists (select 1
               from jsonb_object_keys(v_comp) k(code)
               where not exists (select 1
                                 from project.ti_bonus_card_types ct
                                 where ct.code = k.code
                                   and ct.state = 1
                                   and ct.is_on_sale)) then
        return project.ti_bonus_cards_buy_fail('BAD_TYPE');
    end if;
    select l.max_count, l.max_amount into v_max_n, v_max_a from project.ti_bonus_cards_limits() l;
    if v_count > v_max_n then
        return project.ti_bonus_cards_buy_fail('TOO_MANY');
    end if;

    select m.id, m.place_id, p.user_id
    into v_mid, v_place, v_owner
    from project.merchant m
             join project.places p on p.id = m.place_id
    where m.kassa_id = v_kassa
      and m.state = 1
    order by m.created_at desc nulls last, m.id
    limit 1;
    if v_mid is null then
        return project.ti_bonus_cards_buy_fail('NO_KASSA');
    end if;
    -- как в card/buy: без владельца объекта кассы оплата может упасть уже после списания денег
    if v_owner is null then
        return project.ti_bonus_cards_buy_fail('NO_OWNER');
    end if;

    begin
        select jsonb_agg(jsonb_build_object('code', q.code, 'quantity', x.value::integer, 'price_usd', q.price_usd,
                                            'price_uzs', q.pay_amount) order by q.price_usd, q.code),
               sum(x.value::integer * project.ti_bonus_to_tiyin(q.pay_amount)),
               sum(x.value::integer * q.price_usd),
               sum(x.value::integer * q.pay_amount),
               max(q.rate),
               max(q.rate_date)
        into v_lines, v_amount, v_usd, v_uzs, v_rate, v_rdate
        from jsonb_each(v_comp) x
                 cross join lateral project.ti_bonus_card_quote(x.key) q;
    exception
        when raise_exception then
            return project.ti_bonus_cards_buy_fail('NO_RATE');
    end;
    -- v_max_a пусто — сумма без предела: сравнение даёт null, и отказа нет
    if v_amount > v_max_a then
        return project.ti_bonus_cards_buy_fail('TOO_MUCH');
    end if;

    -- двойное нажатие: второй запрос ждёт конца первого и находит его заказ
    perform pg_advisory_xact_lock(hashtext('ti_bonus_cards_buy'), hashtext(p_user_id::text));

    select o.payment_id
    into v_pay
    from (select c.payment_id, jsonb_object_agg(ct.code, c.n) as comp, max(c.created_at) as created_at
          from (select bc.payment_id, bc.card_type_id, count(*) as n, max(bc.created_at) as created_at
                from project.ti_bonus_cards bc
                where bc.user_id = p_user_id
                  and bc.status = 'PENDING'
                  and bc.created_at > now() - interval '25 minutes'
                group by bc.payment_id, bc.card_type_id) c
                   join project.ti_bonus_card_types ct on ct.id = c.card_type_id
          group by c.payment_id) o
             join project.realpay_transaction rt on rt.id = o.payment_id
    where o.comp = v_comp
      and rt.state = 1
      and rt.status = 'NEW'
      and rt.kassa_id = v_kassa
      and rt.amount = v_amount
      and not exists (select 1
                      from project.ti_bonus_cards bc
                      where bc.payment_id = rt.id
                        and (bc.status <> 'PENDING' or bc.created_at <= now() - interval '25 minutes'))
    order by o.created_at desc
    limit 1;

    if v_pay is null then
        insert into project.realpay_transaction (user_id, place_id, merchant_id, kassa_id, amount, state)
        values (p_user_id, v_place, v_mid, v_kassa, v_amount, 1)
        returning id into v_pay;
        perform project.ti_bonus_cards_order(v_pay, v_comp, project.ti_bonus_try_uuid(p_referrer));
    end if;

    return jsonb_build_object(
            'payment_id', v_pay,
            'kassa_id', v_kassa,
            'amount', v_amount::bigint,
            'count', v_count,
            'price_usd', v_usd,
            'price_uzs', v_uzs,
            'rate', v_rate,
            'rate_date', to_char(v_rdate, 'YYYY-MM-DD'),
            'items', (select jsonb_agg(l.value || jsonb_build_object(
                    'card_ids', (select jsonb_agg(bc.id order by bc.id)
                                 from project.ti_bonus_cards bc
                                          join project.ti_bonus_card_types ct on ct.id = bc.card_type_id
                                 where bc.payment_id = v_pay
                                   and ct.code = l.value ->> 'code')) order by l.n)
                      from jsonb_array_elements(v_lines) with ordinality l(value, n)),
            'reason', null);
end;
$$;


-- =====================================================================================
-- 4. Статус платежа, info и cancel — по всем картам платежа
-- =====================================================================================

-- Статус платежа (триггер ti_trg_bonus_payment_status): SUCCESS активирует, ERROR отменяет, CANCELLED
-- отзывает карты платежа — все, если их несколько; иначе — скидка, если платёж оплачивает объект.
create or replace function project.ti_bonus_on_payment_status(p_payment_id uuid, p_status character varying)
    returns void
    language plpgsql
as
$$
declare
    v_card     uuid;
    v_cards    boolean := false;
    v_discount uuid;
begin
    for v_card in
        select c.id from project.ti_bonus_cards c where c.payment_id = p_payment_id order by c.created_at, c.id
        loop
            v_cards := true;
            case p_status
                when 'SUCCESS' then perform project.ti_bonus_card_activate(v_card);
                when 'ERROR' then perform project.ti_bonus_card_cancel(v_card);
                when 'CANCELLED' then perform project.ti_bonus_card_revoke(v_card, 'платёж за карту отменён');
                else null;
                end case;
        end loop;
    if v_cards then
        return;
    end if;

    select d.id into v_discount from project.ti_bonus_discounts d where d.payment_id = p_payment_id;
    if found then
        case p_status
            when 'SUCCESS' then perform project.ti_bonus_discount_confirm(v_discount);
            when 'ERROR' then perform project.ti_bonus_discount_release(v_discount, 'оплата не прошла');
            when 'CANCELLED' then perform project.ti_bonus_discount_refund(v_discount);
            else null;
            end case;
    end if;
end;
$$;


-- info: можно ли оплатить заказ карт. Сумма — в тийинах, как прислал RealPay. В чеке строка на каждую
-- карту: цена — по курсу дня заказа, строки вместе дают сумму платежа.
create or replace function project.ti_bonus_rp_info(p_payment_id text, p_kassa_id text, p_amount text)
    returns jsonb
    language plpgsql
as
$$
declare
    r       record;
    v_items jsonb;
    v_names text;
    v_sum   numeric;
    v_phone text;
    v_res   jsonb;
    v_err   text;
begin
    select t.id, t.status, t.amount, t.kassa_id, t.user_id, m.tin_or_pinfl::text as tin_or_pinfl,
           nullif(btrim(m.spic), '') as spic, nullif(btrim(m.package_code), '') as package_code,
           coalesce(m.vat_percent, 0) as vat_percent,
           (select min(c.created_at) from project.ti_bonus_cards c where c.payment_id = t.id) as ordered_at,
           (select bool_and(c.status in ('PENDING', 'CANCELLED'))
            from project.ti_bonus_cards c
            where c.payment_id = t.id) as cards_open
    into r
    from project.realpay_transaction t
             join project.merchant m on m.id = t.merchant_id
    where t.id = project.ti_bonus_try_uuid(p_payment_id)
      and t.state = 1
      and exists (select 1 from project.ti_bonus_cards c where c.payment_id = t.id);

    -- нет такого заказа карт или он для другой кассы — причину не раскрываем
    if not found or r.kassa_id is distinct from btrim(coalesce(p_kassa_id, '')) then
        return project.ti_bonus_rp_fail(-1, 'To''lov topilmadi');
    end if;
    if r.status <> 'NEW' or not r.cards_open then
        return project.ti_bonus_rp_fail(-2, 'To''lov allaqachon amalga oshirilgan yoki bekor qilingan');
    end if;
    -- цена считалась по курсу дня заказа: старый заказ не оплачиваем
    if r.ordered_at < now() - interval '1 day' then
        return project.ti_bonus_rp_fail(-4, 'Buyurtma eskirgan, kartani qaytadan tanlang');
    end if;
    if project.ti_bonus_try_tiyin(p_amount) is distinct from r.amount then
        return project.ti_bonus_rp_fail(-3, 'To''lov summasi mos kelmadi');
    end if;

    select jsonb_agg(jsonb_build_object(
                             'name', 'Easy-trip ' || x.card_name,
                             'barcode', '',
                             'label', '',
                             -- коды ИКПУ и упаковки — у кассы в merchant; нет — те же, что у боевого callback-а info
                             'spic', coalesce(r.spic, '10899002001000000'),
                             'package_code', coalesce(r.package_code, '1165336'),
                             'good_price', x.price,
                             'price', x.price,
                             -- НДС входит в цену: цена × ставка / (100 + ставка)
                             'vat', case
                                        when r.vat_percent > 0
                                            then round(x.price * r.vat_percent / (100 + r.vat_percent))
                                        else 0 end,
                             'vat_percent', r.vat_percent,
                             'amount', 1,
                             'discount', 0,
                             'other', 0,
                             'commission_info', case
                                                    when length(coalesce(r.tin_or_pinfl, '')) = 14
                                                        then jsonb_build_object('tin', '', 'pinfl', r.tin_or_pinfl)
                                                    else jsonb_build_object('tin', coalesce(r.tin_or_pinfl, ''), 'pinfl', '') end)
                     order by x.price, x.card_name, x.id),
           sum(x.price)
    into v_items, v_sum
    from (select c.id, ct.name_uz as card_name, project.ti_bonus_to_tiyin(c.pay_amount) as price
          from project.ti_bonus_cards c
                   join project.ti_bonus_card_types ct on ct.id = c.card_type_id
          where c.payment_id = r.id) x;
    if v_sum is distinct from r.amount then
        raise exception 'Строки чека дают % тийинов, платёж — %', v_sum, r.amount;
    end if;

    -- одна карта — её название; несколько — через запятую, у повторяющихся «(N ta)»
    select string_agg(y.card_name || case when y.n > 1 then ' (' || y.n || ' ta)' else '' end, ', '
                      order by y.price, y.card_name)
    into v_names
    from (select ct.name_uz as card_name, min(c.pay_amount) as price, count(*) as n
          from project.ti_bonus_cards c
                   join project.ti_bonus_card_types ct on ct.id = c.card_type_id
          where c.payment_id = r.id
          group by ct.name_uz) y;

    v_res := jsonb_build_object(
            -- ключ — как выходное поле кассы карт в RealPay (Chiquvchi parametrlar, ответ info)
            'additional', jsonb_build_object('product_name', 'Easy-trip: ' || v_names),
            'ofd', jsonb_build_object('items', v_items),
            'response_code', 0,
            'response_message', 'Success');

    -- телефон покупателя — для налогового кешбэка
    v_phone := regexp_replace(coalesce((select u.user_phone from project.ti_bonus_user_info(r.user_id) u), ''), '[^0-9]', '', 'g');
    if length(v_phone) >= 9 then
        v_res := jsonb_set(v_res, '{ofd,extra_info}', jsonb_build_object('phone_number', '998' || right(v_phone, 9)));
    end if;
    return v_res;
exception
    when others then
        get stacked diagnostics v_err = message_text;
        insert into project.ti_bonus_errors (source, payment_id, message, detail)
        values ('rp_info', project.ti_bonus_try_uuid(p_payment_id), left(v_err, 1000), 'kassa=' || coalesce(p_kassa_id, ''));
        return project.ti_bonus_rp_fail(-1, 'Xatolik yuz berdi');
end;
$$;


-- cancel: RealPay возвращает деньги за карты. Отменяется только SUCCESS, карты отзываются (триггер).
-- Средствами хоть одной карты заказа уже пользовались (скидка в работе или оплачена, или что-то
-- сгорело) — отказ: иначе карту можно купить, потратить и вернуть деньги. Возврат — за весь заказ.
create or replace function project.ti_bonus_rp_cancel(p_transaction_id text)
    returns jsonb
    language plpgsql
as
$$
declare
    r     record;
    v_id  uuid;
    v_err text;
begin
    select t.id, t.status
    into r
    from project.realpay_transaction t
    where t.transaction_id = btrim(coalesce(p_transaction_id, ''))
      and t.state = 1
      and exists (select 1 from project.ti_bonus_cards c where c.payment_id = t.id)
    for update of t;
    if not found then
        return project.ti_bonus_rp_fail(-1, 'Tranzaksiya topilmadi');
    end if;
    v_id := r.id;

    if r.status = 'SUCCESS' then
        if exists (select 1
                   from project.ti_bonus_cards c
                            join project.ti_bonus_card_ledger l on l.card_id = c.id
                            left join project.ti_bonus_discounts d on d.id = l.discount_id
                   where c.payment_id = r.id
                     and (l.op_type = 'BURN' or (l.op_type = 'SPEND' and d.status in ('RESERVED', 'CONFIRMED')))) then
            return project.ti_bonus_rp_fail(-3, 'Karta mablag''idan foydalanilgan, to''lovni bekor qilib bo''lmaydi');
        end if;
        update project.realpay_transaction t
        set status       = 'CANCELLED',
            cancelled_at = now(),
            updated_at   = now()
        where t.id = r.id;
    elsif r.status <> 'CANCELLED' then
        return project.ti_bonus_rp_fail(-2, 'Faqat muvaffaqiyatli to''lovni bekor qilish mumkin');
    end if;

    -- повторная отмена — тот же успешный ответ
    return (select jsonb_build_object('time', to_char(t.updated_at, 'YYYY-MM-DD HH24:MI:SS'),
                                      'status', t.status,
                                      'transaction_id', t.transaction_id,
                                      'external_id', t.id::text,
                                      'response_code', 0,
                                      'response_message', 'Success')
            from project.realpay_transaction t
            where t.id = r.id);
exception
    when others then
        get stacked diagnostics v_err = message_text;
        insert into project.ti_bonus_errors (source, payment_id, message, detail)
        values ('rp_cancel', v_id, left(v_err, 1000), 'transaction=' || coalesce(p_transaction_id, ''));
        return project.ti_bonus_rp_fail(-1, 'Xatolik yuz berdi');
end;
$$;


-- =====================================================================================
-- 5. Типы карт — с пределами заказа (GET v1/ti/bonus/card-types, P03)
-- =====================================================================================

-- Как в 08, плюс пределы заказа cards/buy — одинаковые во всех строках: order_max_count — сколько карт можно
-- в одном заказе, order_max_uzs — наибольшая сумма заказа в сумах (null — без предела). Приложение не даёт
-- набрать в корзину больше: сумма price_uzs × количество не больше order_max_uzs — то же правило, по которому
-- cards/buy отвечает TOO_MUCH (price_uzs — та же цена, что в заказе). Поля новые — функцию пересоздаём; стадия
-- P03 берёт select *, новые поля попадут в ответ сами.
drop function if exists project.ti_bonus_app_card_types(varchar);
create function project.ti_bonus_app_card_types(p_locale varchar default null)
    returns table
            (
                id              uuid,
                code            varchar,
                name            varchar,
                price_usd       numeric,
                price_uzs       numeric,
                rate            numeric,
                rate_date       text,
                total_usd       numeric,
                initial_usd     numeric,
                accrual_usd     numeric,
                accrual_days    integer,
                burn_usd        numeric,
                burn_months     integer,
                order_max_count integer,
                order_max_uzs   numeric
            )
    language sql
    stable
as
$$
select t.id,
       t.code,
       project.ti_bonus_tr(p_locale, t.name_uz, t.name_ru, t.name_en),
       t.price_usd,
       round(t.price_usd * r.rate, 0),
       r.rate,
       to_char(r.rate_date, 'YYYY-MM-DD'),
       t.total_usd,
       t.initial_usd,
       t.accrual_usd,
       (extract(epoch from t.accrual_interval) / 86400)::integer,
       t.burn_usd,
       (extract(year from t.burn_interval) * 12 + extract(month from t.burn_interval))::integer,
       l.max_count,
       trim_scale(l.max_amount / 100)
from project.ti_bonus_card_types t
         left join lateral (select c.rate, c.rate_date
                            from project.ti_currency_rates c
                            where c.currency = 'USD'
                              and c.rate_date <= (now() at time zone 'Asia/Tashkent')::date
                              and c.rate_date >= (now() at time zone 'Asia/Tashkent')::date - 7
                            order by c.rate_date desc
                            limit 1) r on true
         cross join project.ti_bonus_cards_limits() l
where t.state = 1
  and t.is_on_sale
order by t.sort_order nulls last, t.price_usd
$$;

commit;


-- =====================================================================================
-- Проверка после commit (только чтение)
-- =====================================================================================

-- 1. Уникальности payment_id больше нет: ждём две строки — ti_bonus_cards_card_number_key (уникальный номер
--    карты) и индекс ti_bonus_cards_payment_idx.
select c.conname as name, 'unique' as kind
from pg_constraint c
where c.conrelid = 'project.ti_bonus_cards'::regclass
  and c.contype = 'u'
union all
select i.indexname, 'index'
from pg_indexes i
where i.schemaname = 'project'
  and i.tablename = 'ti_bonus_cards'
  and i.indexname = 'ti_bonus_cards_payment_idx';

-- 2. Настройки заказа: card_order_max_count = 10, card_order_max_amount = 150000000 (тийины). Сумму сверить
--    с max_amount кассы Realsoft в RealPay: заказ больше max_amount касса не оплатит.
select s.code, s.value, s.comment
from project.ti_bonus_settings s
where s.code in ('card_order_max_count', 'card_order_max_amount')
order by s.code;

-- 2а. Пределы в card-types: ждём три строки X2, X5, X10, у каждой order_max_count = 10 и
--     order_max_uzs = 1500000 (150 000 000 тийинов в сумах).
select c.code, c.price_uzs, c.order_max_count, c.order_max_uzs
from project.ti_bonus_app_card_types() c;

-- 3. Заказ — в транзакции с откатом: настоящий заказ здесь не нужен. Ждём: X7 — BAD_TYPE; 11 штук X2 —
--    TOO_MANY; 2 штуки X10 — TOO_MUCH (предел 150 000 000); 2 штуки X2 — reason пусто, cards 2, сумма —
--    две цены X2 в тийинах; корзина как на экране (X10 — 1, X5 и X2 — 0) — reason пусто, cards 1, сумма —
--    цена X10; все счётчики на нуле — NO_ITEMS (заказы созданы и откатаны).
begin;
select v.k as request, v.b ->> 'reason' as reason, v.b ->> 'count' as cards, v.b ->> 'amount' as amount_tiyin
from (values (1, 'X7', project.ti_bonus_app_cards_buy('00000000-0000-0000-0000-000000000000', '["X7"]')),
             (2, 'X2 x 11', project.ti_bonus_app_cards_buy('00000000-0000-0000-0000-000000000000', null, 'X2', '11')),
             (3, 'X10 x 2', project.ti_bonus_app_cards_buy('00000000-0000-0000-0000-000000000000',
                                                          '[{"code": "X10", "quantity": 2}]')),
             (4, 'X2 x 2', project.ti_bonus_app_cards_buy('00000000-0000-0000-0000-000000000000',
                                                         '[{"code": "X2", "quantity": 2}]')),
             (5, 'X10 x 1, X5 x 0, X2 x 0',
              project.ti_bonus_app_cards_buy('00000000-0000-0000-0000-000000000000',
                                             '[{"code": "X10", "quantity": 1}, {"code": "X5", "quantity": 0}, {"code": "X2", "quantity": 0}]')),
             (6, 'X10, X5, X2 x 0',
              project.ti_bonus_app_cards_buy('00000000-0000-0000-0000-000000000000',
                                             '[{"code": "X10", "quantity": 0}, {"code": "X5", "quantity": 0}, {"code": "X2", "quantity": 0}]'))) v(n, k, b)
order by v.n;
rollback;

-- 4. Функции на месте и принадлежат project (ожидается 8 строк, у всех owner = project)
select p.proname, pg_get_userbyid(p.proowner) as owner
from pg_proc p
         join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'project'
  and p.proname in ('ti_bonus_cards_limits', 'ti_bonus_cards_order', 'ti_bonus_cards_buy_fail', 'ti_bonus_app_cards_buy',
                    'ti_bonus_on_payment_status', 'ti_bonus_rp_info', 'ti_bonus_rp_cancel', 'ti_bonus_app_card_types')
order by p.proname;
