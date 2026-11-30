-- =====================================================================================
-- Миграция 08 (30.11.2026): суммы платежей в тийинах и функции API приложения.
--
-- Зачем. realpay_transaction.amount хранит тийины (1 сум = 100), а модуль считал его сумами.
-- Скидка съедала бы карту в 100 раз быстрее, карта продавалась бы в 100 раз дешевле. Карт и
-- скидок на 30.11.2026 нет, поэтому данные править не нужно.
--
-- Меняет функции (таблицы не меняются):
--   - ti_bonus_discount_apply   — платёж в тийинах; в ti_bonus_discounts суммы по-прежнему в сумах;
--   - ti_bonus_card_order       — сумма платежа сверяется с ценой карты в тийинах;
--   - ti_bonus_discount_release — резерв неоплаченного платежа снят: платёж снова на полную сумму.
--     Иначе его можно было бы оплатить со скидкой, а те же средства потратить ещё раз;
--   - ti_bonus_discount_confirm, ti_bonus_sync — платёж со снятым резервом оплатили на полную сумму:
--     скидки не было, с карт ничего не списывается;
--   - ti_bonus_admin_draw, ti_bonus_admin_winners — имя и телефон победителя и из
--     auth.pa_auth_users, название объекта — если name_uz пуст, то name_ru или name_en.
-- Добавляет:
--   - перевод сумы / тийины, расчёт скидки, помощники;
--   - функции API приложения (стадии — P03 в platon): ti_bonus_app_*.
-- Повторный запуск ничего не ломает.
--
-- Запуск: база microservice, весь файл одним прогоном (DataGrip: консоль на microservice,
-- Ctrl+A, Ctrl+Enter; psql: -v ON_ERROR_STOP=1 -f). Скрипт сам переходит на роль project.
-- Потом — проверочные запросы в конце файла. Нужны 01 и 07.
-- =====================================================================================

begin;
set local lock_timeout = '5s';
set local role project;


-- =====================================================================================
-- 1. Единицы: сумы и тийины
-- =====================================================================================

-- В realpay_transaction.amount и в запросах RealPay — тийины, в таблицах ti_bonus_* — сумы.
create or replace function project.ti_bonus_to_sum(p_tiyin numeric)
    returns numeric
    language sql
    immutable
as
$$
select round(p_tiyin / 100, 2)
$$;


create or replace function project.ti_bonus_to_tiyin(p_sum numeric)
    returns numeric
    language sql
    immutable
as
$$
select round(p_sum * 100, 0)
$$;


-- =====================================================================================
-- 2. Помощники
-- =====================================================================================

-- Текст на языке приложения (uz, ru, en); нет перевода — первый непустой.
create or replace function project.ti_bonus_tr(p_locale varchar, p_uz varchar, p_ru varchar, p_en varchar)
    returns varchar
    language sql
    immutable
as
$$
select coalesce(nullif(btrim(case left(lower(btrim(coalesce(p_locale, ''))), 2)
                                 when 'ru' then p_ru
                                 when 'en' then p_en
                                 else p_uz end), ''),
                nullif(btrim(p_uz), ''), nullif(btrim(p_ru), ''), nullif(btrim(p_en), ''))
$$;


-- uuid из запроса; пусто или не uuid — null.
create or replace function project.ti_bonus_try_uuid(p_value text)
    returns uuid
    language sql
    immutable
as
$$
select case when pg_input_is_valid(btrim(p_value), 'uuid') then btrim(p_value)::uuid end
$$;


-- Сумма в тийинах из запроса: больше нуля, до 13 знаков (как numeric(15, 2)). Иначе — null.
create or replace function project.ti_bonus_try_tiyin(p_value text)
    returns numeric
    language sql
    immutable
as
$$
select case when btrim(p_value) ~ '^[0-9]{1,13}([.][0-9]+){0,1}$' then nullif(round(btrim(p_value)::numeric, 2), 0) end
$$;


-- Номер страницы или размер из запроса: целое от 1 до p_max, иначе p_default.
create or replace function project.ti_bonus_try_page(p_value text, p_default integer, p_max integer)
    returns integer
    language sql
    immutable
as
$$
select case
           when btrim(p_value) ~ '^[0-9]{1,6}$' then least(greatest(btrim(p_value)::integer, 1), p_max)
           else p_default end
$$;


-- Имя и телефон пользователя: сначала project.auth_users, чего нет — из auth.pa_auth_users
-- (платежи создаются по нему). Нет прав на схему auth — только первый источник.
create or replace function project.ti_bonus_user_info(p_user_id uuid, out user_name varchar, out user_phone varchar)
    language plpgsql
    stable
as
$$
declare
    v_name     varchar;
    v_phone    varchar;
    v_login    varchar;
    v_name_pa  varchar;
    v_phone_pa varchar;
    v_login_pa varchar;
begin
    select coalesce(nullif(btrim(au.full_name), ''), nullif(btrim(concat_ws(' ', au.first_name, au.second_name)), '')),
           nullif(btrim(au.mobile_phone), ''),
           nullif(btrim(au.username), '')
    into v_name, v_phone, v_login
    from project.auth_users au
    where au.user_id = p_user_id
    order by au.updated_at desc nulls last, au.created_at desc nulls last
    limit 1;

    if p_user_id is not null and (v_name is null or v_phone is null) then
        begin
            select nullif(btrim(pu.full_name), ''), nullif(btrim(pu.mobile_phone), ''), nullif(btrim(pu.username), '')
            into v_name_pa, v_phone_pa, v_login_pa
            from auth.pa_auth_users pu
            where pu.id = p_user_id;
        exception
            when undefined_table or undefined_column or invalid_schema_name or insufficient_privilege then
                null;
        end;
    end if;

    user_name := coalesce(v_name, v_name_pa, v_login, v_login_pa);
    user_phone := coalesce(v_phone, v_phone_pa, v_login, v_login_pa);
end;
$$;


-- Имя победителя для всех: первые буквы первых двух слов («A*** K***»).
create or replace function project.ti_bonus_mask_name(p_name varchar)
    returns varchar
    language sql
    immutable
as
$$
select string_agg(upper(left(w.word, 1)) || '***', ' ' order by w.ord)
from regexp_split_to_table(btrim(coalesce(p_name, '')), '\s+') with ordinality as w(word, ord)
where w.word <> ''
  and w.ord <= 2
$$;


-- =====================================================================================
-- 3. Скидка: расчёт, резерв, снятие резерва
-- =====================================================================================

-- Скидка в целых сумах: % объекта, но не больше остатка карт и потолка за чек, и к оплате
-- остаётся не меньше p_min_pay. Скидки нет — нули. Цена и p_min_pay — в сумах.
create or replace function project.ti_bonus_discount_calc(p_price numeric, p_percent integer, p_cap_usd numeric,
                                                          p_balance_usd numeric, p_rate numeric, p_min_pay numeric,
                                                          out discount_amount numeric, out discount_usd numeric)
    language plpgsql
    immutable
as
$$
declare
    v_limit_usd numeric := least(p_balance_usd, coalesce(p_cap_usd, p_balance_usd));
begin
    discount_amount := 0;
    discount_usd := 0;
    if coalesce(p_percent, 0) <= 0 or coalesce(v_limit_usd, 0) <= 0 or p_price is null or p_rate is null then
        return;
    end if;

    discount_amount := least(floor(p_price * p_percent / 100), floor(v_limit_usd * p_rate), floor(p_price - p_min_pay));
    discount_usd := least(round(discount_amount / p_rate, 2), v_limit_usd);
    if discount_amount <= 0 or discount_usd <= 0 then
        discount_amount := 0;
        discount_usd := 0;
    end if;
end;
$$;


-- Скидка к новому платежу объекту: резервирует средства карт и уменьшает realpay_transaction.amount
-- до суммы к оплате. Сумма платежа — в тийинах, результат и p_min_pay — в сумах.
-- Нет карты, остатка или скидки у объекта — возвращает discount_id = null и полную сумму.
-- p_min_pay — сколько минимум должно остаться к оплате. Резерв этого платежа уже снят — тоже null:
-- для скидки нужен новый платёж.
create or replace function project.ti_bonus_discount_apply(p_payment_id uuid, p_min_pay numeric default 1000)
    returns table
            (
                discount_id     uuid,
                price_amount    numeric,
                discount_amount numeric,
                pay_amount      numeric,
                discount_usd    numeric,
                balance_usd     numeric
            )
    language plpgsql
as
$$
declare
    t           project.realpay_transaction%rowtype;
    d           project.ti_bonus_discounts%rowtype;
    r           record;
    v_price     numeric;
    v_pct       smallint;
    v_cap       numeric;
    v_rate      numeric;
    v_rate_date date;
    v_balance   numeric;
    v_disc      numeric;
    v_disc_usd  numeric;
begin
    select * into t from project.realpay_transaction rt where rt.id = p_payment_id for update;
    if not found or t.state is distinct from 1 then
        raise exception 'Платёж % не найден', p_payment_id;
    end if;
    v_price := project.ti_bonus_to_sum(t.amount);

    -- повторный вызов: отдаём уже зафиксированную скидку
    select * into d from project.ti_bonus_discounts bd where bd.payment_id = p_payment_id;
    if found then
        select coalesce(sum(c.balance_usd), 0)
        into v_balance
        from project.ti_bonus_cards c
        where c.user_id = d.user_id
          and c.status = 'ACTIVE';
        if d.status = 'RELEASED' and t.status = 'NEW' then
            return query select null::uuid, v_price, 0::numeric, v_price, 0::numeric, v_balance;
        else
            return query select d.id, d.price_amount, d.discount_amount, d.pay_amount, d.discount_usd, v_balance;
        end if;
        return;
    end if;
    if t.status <> 'NEW' then
        raise exception 'Платёж % уже в статусе %', p_payment_id, t.status;
    end if;
    if exists (select 1 from project.ti_bonus_cards c where c.payment_id = p_payment_id) then
        raise exception 'Платёж % — покупка карты, скидка к нему не применяется', p_payment_id;
    end if;

    -- прежние неоплаченные платежи туриста со скидкой снимаем с резерва: платит он сейчас этот
    for r in
        select bd.id
        from project.ti_bonus_discounts bd
                 join project.realpay_transaction rt on rt.id = bd.payment_id
        where bd.user_id = t.user_id
          and bd.status = 'RESERVED'
          and rt.status = 'NEW'
        order by bd.reserved_at
        for update of rt
        loop
            perform project.ti_bonus_discount_release(r.id, 'новый платёж туриста');
        end loop;

    -- объект действует, прошёл модерацию и даёт скидку по карте
    select p.card_discount_percentage, p.card_discount_max_usd
    into v_pct, v_cap
    from project.places p
    where p.id = t.place_id
      and p.state = 1
      and p.moderator_status = 'ACCEPTED';

    -- карты туриста: блокируем, догоняем начисления и сгорания, берём остаток
    v_balance := project.ti_bonus_lock_user_cards(t.user_id);

    if coalesce(v_pct, 0) > 0 and v_balance > 0 then
        select cr.rate, cr.rate_date into v_rate, v_rate_date from project.ti_currency_rate('USD') cr;
        select dc.discount_amount, dc.discount_usd
        into v_disc, v_disc_usd
        from project.ti_bonus_discount_calc(v_price, v_pct::integer, v_cap, v_balance, v_rate, p_min_pay) dc;
    end if;

    if coalesce(v_disc, 0) <= 0 then
        return query select null::uuid, v_price, 0::numeric, v_price, 0::numeric, v_balance;
        return;
    end if;

    insert into project.ti_bonus_discounts (user_id, place_id, payment_id, status, currency, price_amount,
                                            discount_percent, max_discount_usd, discount_amount, pay_amount,
                                            rate, rate_date, discount_usd)
    values (t.user_id, t.place_id, t.id, 'RESERVED', 'UZS', v_price,
            v_pct, v_cap, v_disc, v_price - v_disc,
            v_rate, v_rate_date, v_disc_usd)
    returning * into d;

    perform project.ti_bonus_debit_cards(t.user_id, v_disc_usd, d.id);

    -- в RealPay уходит сумма со скидкой: её сверяют callback-и info и payment
    update project.realpay_transaction rt
    set amount     = t.amount - project.ti_bonus_to_tiyin(v_disc),
        updated_at = now()
    where rt.id = t.id;

    return query select d.id, d.price_amount, d.discount_amount, d.pay_amount, d.discount_usd, v_balance - v_disc_usd;
end;
$$;


-- Оплата не прошла или резерв истёк: средства возвращаются на карты. Платёж ещё не оплачен — его
-- сумма снова полная: оплатить со скидкой, под которую больше нет резерва, нельзя.
create or replace function project.ti_bonus_discount_release(p_discount_id uuid, p_reason varchar default null)
    returns void
    language plpgsql
as
$$
declare
    d          project.ti_bonus_discounts%rowtype;
    v_returned numeric;
begin
    select * into d from project.ti_bonus_discounts where id = p_discount_id for update;
    if not found or d.status <> 'RESERVED' then
        return;
    end if;

    perform project.ti_bonus_lock_user_cards(d.user_id, false);
    v_returned := project.ti_bonus_credit_back(d.id, 'RELEASE', p_reason);

    update project.ti_bonus_discounts
    set status       = 'RELEASED',
        released_at  = now(),
        returned_usd = v_returned,
        updated_at   = now()
    where id = d.id;

    update project.realpay_transaction rt
    set amount     = rt.amount + project.ti_bonus_to_tiyin(d.discount_amount),
        updated_at = now()
    where rt.id = d.payment_id
      and rt.status = 'NEW';
end;
$$;


-- Оплата прошла. Обычно вызывается триггером платежа.
create or replace function project.ti_bonus_discount_confirm(p_discount_id uuid)
    returns void
    language plpgsql
as
$$
declare
    d       project.ti_bonus_discounts%rowtype;
    r       record;
    v_short numeric := 0;
begin
    select * into d from project.ti_bonus_discounts where id = p_discount_id for update;
    if not found then
        raise exception 'Скидка % не найдена', p_discount_id;
    end if;
    if d.status in ('CONFIRMED', 'REFUNDED') then
        return;
    end if;
    -- резерв сняли раньше, платёж стал полным и оплачен полностью: скидки не было
    if d.status = 'RELEASED'
        and not exists (select 1
                        from project.realpay_transaction rt
                        where rt.id = d.payment_id
                          and project.ti_bonus_to_sum(rt.amount) = d.pay_amount) then
        return;
    end if;

    perform project.ti_bonus_lock_user_cards(d.user_id);

    if d.status = 'RELEASED' then
        -- оплата со скидкой пришла после снятия резерва: списываем заново, сколько есть
        v_short := d.discount_usd - project.ti_bonus_debit_cards(d.user_id, d.discount_usd, d.id);
    end if;

    update project.ti_bonus_discounts
    set status        = 'CONFIRMED',
        confirmed_at  = now(),
        shortfall_usd = v_short,
        updated_at    = now()
    where id = d.id;

    -- отметка «когда платили» на картах, с которых списано; график сгорания покупка не сдвигает
    update project.ti_bonus_cards c
    set last_spent_at = now(),
        updated_at    = now()
    where c.id in (select l.card_id
                   from project.ti_bonus_card_ledger l
                   where l.discount_id = d.id
                   group by l.card_id
                   having sum(l.amount_usd) < 0);

    -- в призовые фонды — доли от того, что фактически списано с каждой карты
    for r in
        select l.card_id, -sum(l.amount_usd) as net
        from project.ti_bonus_card_ledger l
        where l.discount_id = d.id
        group by l.card_id
        having -sum(l.amount_usd) > 0
        loop
            perform project.ti_bonus_fund_contribute('SPEND', r.card_id, r.net, now(), d.id, null);
        end loop;
end;
$$;


-- Для cron раз в 10–15 минут: сводит статусы карт и скидок со статусами платежей,
-- снимает резервы старше p_reserve_ttl у неоплаченных платежей, проводит начисления и сгорания.
-- Платежи, которые сейчас обрабатывает callback, пропускает до следующего запуска.
create or replace function project.ti_bonus_sync(p_reserve_ttl interval default '30 minutes')
    returns jsonb
    language plpgsql
as
$$
declare
    r           record;
    v_cards     integer := 0;
    v_discounts integer := 0;
    v_due       integer;
begin
    for r in
        select c.id, c.status, rt.status as pay_status, c.created_at
        from project.ti_bonus_cards c
                 join project.realpay_transaction rt on rt.id = c.payment_id
        where (c.status = 'PENDING' and (rt.status in ('SUCCESS', 'ERROR', 'CANCELLED')
            or c.created_at < now() - p_reserve_ttl))
           or (c.status = 'CANCELLED' and rt.status = 'SUCCESS')
           or (c.status = 'ACTIVE' and rt.status = 'CANCELLED')
        for update of rt skip locked
        loop
            if r.pay_status = 'SUCCESS' then
                perform project.ti_bonus_card_activate(r.id);
            elsif r.pay_status = 'CANCELLED' then
                perform project.ti_bonus_card_revoke(r.id, 'платёж за карту отменён');
            elsif r.pay_status = 'ERROR' or (r.pay_status = 'NEW' and r.created_at < now() - p_reserve_ttl) then
                perform project.ti_bonus_card_cancel(r.id);
            else
                continue; -- IN_PROGRESS: ждём RealPay
            end if;
            v_cards := v_cards + 1;
        end loop;

    for r in
        select d.id, d.status, rt.status as pay_status, d.reserved_at
        from project.ti_bonus_discounts d
                 join project.realpay_transaction rt on rt.id = d.payment_id
        where (d.status = 'RESERVED' and (rt.status in ('SUCCESS', 'ERROR', 'CANCELLED')
            or d.reserved_at < now() - p_reserve_ttl))
           or (d.status = 'RELEASED' and rt.status = 'SUCCESS' and project.ti_bonus_to_sum(rt.amount) = d.pay_amount)
           or (d.status = 'CONFIRMED' and rt.status = 'CANCELLED')
        for update of rt skip locked
        loop
            if r.pay_status = 'SUCCESS' then
                perform project.ti_bonus_discount_confirm(r.id);
            elsif r.pay_status = 'CANCELLED' then
                perform project.ti_bonus_discount_refund(r.id);
            elsif r.pay_status = 'ERROR' then
                perform project.ti_bonus_discount_release(r.id, 'оплата не прошла');
            elsif r.pay_status = 'NEW' then
                perform project.ti_bonus_discount_release(r.id, 'резерв истёк');
            else
                continue; -- IN_PROGRESS: ждём RealPay
            end if;
            v_discounts := v_discounts + 1;
        end loop;

    v_due := project.ti_bonus_cards_process_due();

    return jsonb_build_object('cards', v_cards, 'discounts', v_discounts, 'cards_processed', v_due);
end;
$$;


-- =====================================================================================
-- 4. Заказ карты: сумма платежа — в тийинах
-- =====================================================================================

-- Заказ карты к уже созданному платежу RealPay (статус NEW, сумма = цена из ti_bonus_card_quote,
-- переведённая в тийины). Владелец — пользователь платежа. Повторный вызов возвращает ту же карту.
create or replace function project.ti_bonus_card_order(p_payment_id uuid, p_type_code varchar,
                                                       p_referrer_user_id uuid default null)
    returns uuid
    language plpgsql
as
$$
declare
    t    project.realpay_transaction%rowtype;
    q    record;
    v_id uuid;
begin
    select * into t from project.realpay_transaction where id = p_payment_id for update;
    if not found or t.state is distinct from 1 then
        raise exception 'Платёж % не найден', p_payment_id;
    end if;

    select c.id into v_id from project.ti_bonus_cards c where c.payment_id = p_payment_id;
    if found then
        return v_id;
    end if;
    if t.status <> 'NEW' then
        raise exception 'Платёж % уже в статусе %', p_payment_id, t.status;
    end if;
    if exists (select 1 from project.ti_bonus_discounts d where d.payment_id = p_payment_id) then
        raise exception 'Платёж % — оплата объекту, а не покупка карты', p_payment_id;
    end if;

    select * into q from project.ti_bonus_card_quote(p_type_code);
    if not found then
        raise exception 'Карта % не найдена или не продаётся', p_type_code;
    end if;
    if t.amount <> project.ti_bonus_to_tiyin(q.pay_amount) then
        raise exception 'Сумма платежа % тийинов не равна цене карты %: % сум по курсу %, это % тийинов',
            t.amount, q.code, q.pay_amount, q.rate, project.ti_bonus_to_tiyin(q.pay_amount);
    end if;

    insert into project.ti_bonus_cards (card_type_id, user_id, referrer_user_id, price_usd, total_usd, initial_usd,
                                        accrual_usd, accrual_interval, burn_usd, burn_interval,
                                        payment_id, pay_amount, pay_currency, rate, rate_date)
    select ct.id, t.user_id, nullif(p_referrer_user_id, t.user_id), ct.price_usd, ct.total_usd, ct.initial_usd,
           ct.accrual_usd, ct.accrual_interval, ct.burn_usd, ct.burn_interval,
           t.id, q.pay_amount, 'UZS', q.rate, q.rate_date
    from project.ti_bonus_card_types ct
    where ct.id = q.card_type_id
    returning id into v_id;
    return v_id;
end;
$$;


comment on column project.ti_bonus_cards.pay_amount is 'Цена карты в сумах по курсу ЦБ на день покупки (в realpay_transaction.amount — она же в тийинах)';
comment on column project.ti_bonus_discounts.price_amount is 'Полная цена, сумы (то, что ввёл турист; в realpay_transaction.amount — тийины)';
comment on column project.ti_bonus_discounts.pay_amount is 'К оплате в RealPay = цена − скидка, сумы (в realpay_transaction.amount — она же в тийинах)';


-- =====================================================================================
-- 5. Админка: имена победителей и названия объектов
-- =====================================================================================

-- Розыгрыш целиком: призы, победители с контактами, ответ random.org с подписью.
create or replace function project.ti_bonus_admin_draw(p_admin uuid, p_draw_id uuid)
    returns jsonb
    language plpgsql
    stable
as
$$
declare
    v_out jsonb;
begin
    perform project.ti_bonus_admin_check(p_admin);

    select jsonb_build_object(
                   'id', d.id,
                   'audience', d.audience,
                   'kind', d.kind,
                   'title', d.title,
                   'status', d.status,
                   'date_from', to_char(d.period_from at time zone 'Asia/Tashkent', 'YYYY-MM-DD'),
                   'date_to', to_char((d.period_to at time zone 'Asia/Tashkent') - interval '1 second', 'YYYY-MM-DD'),
                   'period_from', to_char(d.period_from at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI'),
                   'period_to', to_char(d.period_to at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI'),
                   'entries_count', d.entries_count,
                   'total_weight_usd', round(d.total_weight_cents / 100.0, 2),
                   'prizes_count', d.prizes_count,
                   'prize_total_usd', d.prize_total_usd,
                   'frozen_at', to_char(d.frozen_at at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS'),
                   'drawn_at', to_char(d.drawn_at at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS'),
                   'entries_hash', d.entries_hash,
                   'prev_hash', d.prev_hash,
                   'hash', d.hash,
                   'error', case when d.status in ('DRAFT', 'FROZEN') then d.attributes ->> 'auto_error' end,
                   'cancel_reason', d.attributes ->> 'cancel_reason',
                   'fund_balance_usd', (select round(b.balance_usd, 2)
                                        from project.ti_bonus_prize_fund_balance b
                                        where b.fund = d.audience),
                   'random', project.ti_bonus_try_jsonb(d.random_response) #> '{result,random}',
                   'signature', project.ti_bonus_try_jsonb(d.random_response) #>> '{result,signature}',
                   'prizes', coalesce((select jsonb_agg(jsonb_build_object('place_no', p.place_no,
                                                                           'amount_usd', p.amount_usd)
                                                        order by p.place_no)
                                       from project.ti_bonus_draw_prizes p
                                       where p.draw_id = d.id
                                         and p.state = 1), '[]'::jsonb),
                   'winners', coalesce((select jsonb_agg(jsonb_build_object(
                                                                 'id', w.id,
                                                                 'round_no', w.round_no,
                                                                 'place_no', p.place_no,
                                                                 'amount_usd', w.amount_usd,
                                                                 'ticket', w.ticket,
                                                                 'user_id', w.user_id,
                                                                 'user_name', u.user_name,
                                                                 'user_phone', u.user_phone,
                                                                 'place_id', w.place_id,
                                                                 'place_name', project.ti_bonus_tr(null, pl.name_uz, pl.name_ru, pl.name_en),
                                                                 'payout_status', w.payout_status,
                                                                 'paid_at', to_char(w.paid_at at time zone 'Asia/Tashkent',
                                                                                    'YYYY-MM-DD HH24:MI'),
                                                                 'paid_amount', w.paid_amount,
                                                                 'paid_currency', w.paid_currency,
                                                                 'paid_rate', w.paid_rate,
                                                                 'payout_ref', w.payout_ref)
                                                         order by w.round_no)
                                        from project.ti_bonus_draw_winners w
                                                 join project.ti_bonus_draw_prizes p on p.id = w.prize_id
                                                 left join project.places pl on pl.id = w.place_id
                                                 left join lateral project.ti_bonus_user_info(w.user_id) u on true
                                        where w.draw_id = d.id), '[]'::jsonb))
    into v_out
    from project.ti_bonus_draws d
    where d.id = p_draw_id;

    if v_out is null then
        raise exception 'Розыгрыш % не найден', p_draw_id;
    end if;
    return v_out;
end;
$$;


-- Победители и выплаты: невыплаченные первыми; фильтры необязательные.
create or replace function project.ti_bonus_admin_winners(p_admin uuid, p_payout_status varchar default null,
                                                          p_audience varchar default null,
                                                          p_limit integer default null, p_offset integer default null)
    returns table
            (
                id            uuid,
                draw_id       uuid,
                draw_title    varchar,
                audience      varchar,
                kind          varchar,
                date_from     text,
                date_to       text,
                drawn_at      text,
                place_no      integer,
                amount_usd    numeric,
                user_id       uuid,
                user_name     varchar,
                user_phone    varchar,
                place_id      uuid,
                place_name    varchar,
                payout_status varchar,
                paid_at       text,
                paid_amount   numeric,
                paid_currency varchar,
                paid_rate     numeric,
                payout_ref    varchar
            )
    language plpgsql
    stable
as
$$
begin
    perform project.ti_bonus_admin_check(p_admin);
    return query
        select w.id,
               w.draw_id,
               d.title,
               d.audience,
               d.kind,
               to_char(d.period_from at time zone 'Asia/Tashkent', 'YYYY-MM-DD'),
               to_char((d.period_to at time zone 'Asia/Tashkent') - interval '1 second', 'YYYY-MM-DD'),
               to_char(d.drawn_at at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS'),
               p.place_no::integer,
               w.amount_usd,
               w.user_id,
               u.user_name,
               u.user_phone,
               w.place_id,
               project.ti_bonus_tr(null, pl.name_uz, pl.name_ru, pl.name_en),
               w.payout_status,
               to_char(w.paid_at at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS'),
               w.paid_amount,
               w.paid_currency,
               w.paid_rate,
               w.payout_ref
        from project.ti_bonus_draw_winners w
                 join project.ti_bonus_draws d on d.id = w.draw_id
                 join project.ti_bonus_draw_prizes p on p.id = w.prize_id
                 left join project.places pl on pl.id = w.place_id
                 left join lateral project.ti_bonus_user_info(w.user_id) u on true
        where (nullif(btrim(p_payout_status), '') is null or w.payout_status = upper(btrim(p_payout_status)))
          and (nullif(btrim(p_audience), '') is null or d.audience = upper(btrim(p_audience)))
        order by (w.payout_status = 'PENDING') desc, d.drawn_at desc, w.round_no
        limit least(greatest(coalesce(p_limit, 100), 1), 1000) offset greatest(coalesce(p_offset, 0), 0);
end;
$$;


-- =====================================================================================
-- 6. API приложения. p_user_id — пользователь из токена. Суммы *_uzs — в сумах, *_usd — в долларах,
--    amount, full_amount и discount_amount у скидки — в тийинах, как amount у payment/create.
--    Время — по Ташкенту.
-- =====================================================================================

-- Типы карт в продаже: условия и цена в сумах по курсу ЦБ на сегодня. Нет свежего курса — цена null.
create or replace function project.ti_bonus_app_card_types(p_locale varchar default null)
    returns table
            (
                id           uuid,
                code         varchar,
                name         varchar,
                price_usd    numeric,
                price_uzs    numeric,
                rate         numeric,
                rate_date    text,
                total_usd    numeric,
                initial_usd  numeric,
                accrual_usd  numeric,
                accrual_days integer,
                burn_usd     numeric,
                burn_months  integer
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
       (extract(year from t.burn_interval) * 12 + extract(month from t.burn_interval))::integer
from project.ti_bonus_card_types t
         left join lateral (select c.rate, c.rate_date
                            from project.ti_currency_rates c
                            where c.currency = 'USD'
                              and c.rate_date <= (now() at time zone 'Asia/Tashkent')::date
                              and c.rate_date >= (now() at time zone 'Asia/Tashkent')::date - 7
                            order by c.rate_date desc
                            limit 1) r on true
where t.state = 1
  and t.is_on_sale
order by t.sort_order nulls last, t.price_usd
$$;


-- Карты туриста и остатки. Подошедшие начисления и сгорания догоняет; если база в режиме «только
-- чтение», показывает остатки как есть. reserved_usd — скидки неоплаченных платежей.
create or replace function project.ti_bonus_app_my_cards(p_user_id uuid, p_locale varchar default null)
    returns jsonb
    language plpgsql
as
$$
declare
    v_out jsonb;
begin
    if exists (select 1
               from project.ti_bonus_cards c
               where c.user_id = p_user_id
                 and c.status = 'ACTIVE'
                 and c.next_event_at <= now()) then
        begin
            perform project.ti_bonus_lock_user_cards(p_user_id);
        exception
            when read_only_sql_transaction then
                null;
        end;
    end if;

    select jsonb_build_object(
                   'balance_usd', coalesce((select sum(c.balance_usd)
                                            from project.ti_bonus_cards c
                                            where c.user_id = p_user_id
                                              and c.status = 'ACTIVE'), 0),
                   'reserved_usd', coalesce((select sum(d.discount_usd)
                                             from project.ti_bonus_discounts d
                                             where d.user_id = p_user_id
                                               and d.status = 'RESERVED'), 0),
                   'items', coalesce((select jsonb_agg(jsonb_build_object(
                                                               'id', c.id,
                                                               'card_number', c.card_number,
                                                               'code', t.code,
                                                               'name', project.ti_bonus_tr(p_locale, t.name_uz, t.name_ru, t.name_en),
                                                               'status', c.status,
                                                               'price_usd', c.price_usd,
                                                               'total_usd', c.total_usd,
                                                               'accrued_usd', c.accrued_usd,
                                                               'balance_usd', c.balance_usd,
                                                               'spent_usd', l.spent,
                                                               'burned_usd', l.burned,
                                                               'activated_at', to_char(c.activated_at at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS'),
                                                               'next_accrual_at', to_char(c.next_accrual_at at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS'),
                                                               'next_accrual_usd', case when c.next_accrual_at is not null
                                                                                            then least(c.accrual_usd, c.total_usd - c.accrued_usd) end,
                                                               'fully_accrued_at', to_char(c.fully_accrued_at at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS'),
                                                               'next_burn_at', to_char(c.next_burn_at at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS'),
                                                               'next_burn_usd', case when c.next_burn_at is not null
                                                                                         then least(c.burn_usd, c.balance_usd) end,
                                                               'closed_at', to_char(c.closed_at at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS'))
                                                       order by c.activated_at, c.id)
                                      from project.ti_bonus_cards c
                                               join project.ti_bonus_card_types t on t.id = c.card_type_id
                                               left join lateral (select coalesce(-sum(x.amount_usd) filter (where x.op_type in ('SPEND', 'RELEASE', 'REFUND')), 0) as spent,
                                                                         coalesce(-sum(x.amount_usd) filter (where x.op_type = 'BURN'), 0)                          as burned
                                                                  from project.ti_bonus_card_ledger x
                                                                  where x.card_id = c.id) l on true
                                      where c.user_id = p_user_id
                                        and c.status in ('ACTIVE', 'REVOKED')), '[]'::jsonb))
    into v_out;
    return v_out;
end;
$$;


-- Движения по картам туриста, новые первыми; p_card_id — только по одной карте. Чужая карта — пусто.
create or replace function project.ti_bonus_app_card_history(p_user_id uuid, p_card_id text default null,
                                                             p_page text default null, p_size text default null,
                                                             p_locale varchar default null)
    returns jsonb
    language plpgsql
    stable
as
$$
declare
    v_page  integer := project.ti_bonus_try_page(p_page, 1, 999999);
    v_size  integer := project.ti_bonus_try_page(p_size, 20, 100);
    v_card  uuid    := project.ti_bonus_try_uuid(p_card_id);
    v_total bigint;
    v_items jsonb;
begin
    -- карту указали, но это не uuid: показывать всё подряд нельзя
    if nullif(btrim(p_card_id), '') is not null and v_card is null then
        return jsonb_build_object('total', 0, 'page', v_page, 'size', v_size, 'items', '[]'::jsonb);
    end if;

    select count(*)
    into v_total
    from project.ti_bonus_card_ledger l
             join project.ti_bonus_cards c on c.id = l.card_id and c.user_id = p_user_id
    where v_card is null or l.card_id = v_card;

    select coalesce(jsonb_agg(jsonb_build_object(
                                      'id', x.id,
                                      'occurred_at', to_char(x.occurred_at at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS'),
                                      'card_id', x.card_id,
                                      'card_number', x.card_number,
                                      'code', x.code,
                                      'op_type', x.op_type,
                                      'amount_usd', x.amount_usd,
                                      'balance_after_usd', x.balance_after_usd,
                                      'payment_id', x.payment_id,
                                      'place_id', x.place_id,
                                      'place_name', x.place_name,
                                      'discount_status', x.discount_status,
                                      'discount_percent', x.discount_percent,
                                      'price_uzs', x.price_amount,
                                      'discount_uzs', x.discount_amount,
                                      'pay_uzs', x.pay_amount,
                                      'rate', x.rate)
                              order by x.occurred_at desc, x.created_at desc, x.id), '[]'::jsonb)
    into v_items
    from (select l.id, l.occurred_at, l.created_at, l.card_id, c.card_number, t.code, l.op_type, l.amount_usd,
                 l.balance_after_usd, d.payment_id, d.place_id,
                 project.ti_bonus_tr(p_locale, p.name_uz, p.name_ru, p.name_en) as place_name,
                 d.status as discount_status, d.discount_percent, d.price_amount, d.discount_amount, d.pay_amount, d.rate
          from project.ti_bonus_card_ledger l
                   join project.ti_bonus_cards c on c.id = l.card_id and c.user_id = p_user_id
                   join project.ti_bonus_card_types t on t.id = c.card_type_id
                   left join project.ti_bonus_discounts d on d.id = l.discount_id
                   left join project.places p on p.id = d.place_id
          where v_card is null or l.card_id = v_card
          order by l.occurred_at desc, l.created_at desc, l.id
          limit v_size offset (v_page - 1)::bigint * v_size) x;

    return jsonb_build_object('total', v_total, 'page', v_page, 'size', v_size, 'items', v_items);
end;
$$;


-- Проведённые розыгрыши для всех, новые первыми. Имена победителей скрыты, my_* и is_me — про самого
-- пользователя и его объекты. p_only_winners = 'true' — только те, где есть победители. p_draw_id — один розыгрыш
-- вместе с ответом random.org и подписью: по ним результат можно проверить.
create or replace function project.ti_bonus_app_draws(p_user_id uuid, p_draw_id text default null,
                                                      p_audience varchar default null, p_kind varchar default null,
                                                      p_only_winners text default null, p_page text default null,
                                                      p_size text default null, p_locale varchar default null)
    returns jsonb
    language plpgsql
    stable
as
$$
declare
    v_page    integer := project.ti_bonus_try_page(p_page, 1, 999999);
    v_size    integer := project.ti_bonus_try_page(p_size, 20, 100);
    v_draw    uuid    := project.ti_bonus_try_uuid(p_draw_id);
    v_aud     varchar := upper(nullif(btrim(p_audience), ''));
    v_kind    varchar := upper(nullif(btrim(p_kind), ''));
    v_winners boolean := lower(btrim(coalesce(p_only_winners, ''))) in ('true', '1');
    v_total   bigint;
    v_items   jsonb;
begin
    if nullif(btrim(p_draw_id), '') is not null and v_draw is null then
        return jsonb_build_object('total', 0, 'page', v_page, 'size', v_size, 'items', '[]'::jsonb);
    end if;

    select count(*)
    into v_total
    from project.ti_bonus_draws d
    where d.status = 'DONE'
      and (v_draw is null or d.id = v_draw)
      and (v_aud is null or d.audience = v_aud)
      and (v_kind is null or d.kind = v_kind)
      and (not v_winners or d.prizes_count > 0);

    select coalesce(jsonb_agg(jsonb_build_object(
                                      'id', x.id,
                                      'audience', x.audience,
                                      'kind', x.kind,
                                      'title', x.title,
                                      'date_from', to_char(x.period_from at time zone 'Asia/Tashkent', 'YYYY-MM-DD'),
                                      'date_to', to_char((x.period_to at time zone 'Asia/Tashkent') - interval '1 second', 'YYYY-MM-DD'),
                                      'drawn_at', to_char(x.drawn_at at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS'),
                                      'entries_count', x.entries_count,
                                      'total_weight_usd', round(x.total_weight_cents / 100.0, 2),
                                      'prizes_count', x.prizes_count,
                                      'prize_total_usd', x.prize_total_usd,
                                      'entries_hash', x.entries_hash,
                                      'prev_hash', x.prev_hash,
                                      'hash', x.hash,
                                      'my_weight_usd', (select round(sum(e.weight_cents) / 100.0, 2)
                                                        from project.ti_bonus_draw_entries e
                                                                 left join project.places ep on ep.id = e.place_id
                                                        where e.draw_id = x.id
                                                          and (e.user_id = p_user_id or ep.user_id = p_user_id)),
                                      'my_prize_usd', (select sum(w.amount_usd)
                                                       from project.ti_bonus_draw_winners w
                                                                left join project.places wp on wp.id = w.place_id
                                                       where w.draw_id = x.id
                                                         and (w.user_id = p_user_id or wp.user_id = p_user_id)),
                                      'winners', coalesce((select jsonb_agg(jsonb_build_object(
                                                                                    'place_no', p.place_no,
                                                                                    'amount_usd', w.amount_usd,
                                                                                    'ticket', w.ticket,
                                                                                    'name', case when w.place_id is null
                                                                                                     then project.ti_bonus_mask_name(u.user_name)
                                                                                                 else project.ti_bonus_tr(p_locale, pl.name_uz, pl.name_ru, pl.name_en) end,
                                                                                    'place_id', w.place_id,
                                                                                    'is_me', coalesce(w.user_id = p_user_id or pl.user_id = p_user_id, false))
                                                                            order by p.place_no)
                                                           from project.ti_bonus_draw_winners w
                                                                    join project.ti_bonus_draw_prizes p on p.id = w.prize_id
                                                                    left join project.places pl on pl.id = w.place_id
                                                                    left join lateral project.ti_bonus_user_info(w.user_id) u on true
                                                           where w.draw_id = x.id), '[]'::jsonb))
                                  || case
                                         when v_draw is not null then
                                             jsonb_build_object(
                                                     'random', project.ti_bonus_try_jsonb(x.random_response) #> '{result,random}',
                                                     'signature', project.ti_bonus_try_jsonb(x.random_response) #>> '{result,signature}')
                                         else '{}'::jsonb end
                              order by x.drawn_at desc, x.id), '[]'::jsonb)
    into v_items
    from (select d.*
          from project.ti_bonus_draws d
          where d.status = 'DONE'
            and (v_draw is null or d.id = v_draw)
            and (v_aud is null or d.audience = v_aud)
            and (v_kind is null or d.kind = v_kind)
            and (not v_winners or d.prizes_count > 0)
          order by d.drawn_at desc, d.id
          limit v_size offset (v_page - 1)::bigint * v_size) x;

    return jsonb_build_object('total', v_total, 'page', v_page, 'size', v_size, 'items', v_items);
end;
$$;


-- Какая скидка будет у этого туриста в этом объекте. Ничего не резервирует и не пишет.
-- Суммы — в тийинах; без p_amount — только %, потолок и остаток. reason — почему скидки нет:
--   PLACE_NOT_FOUND, NO_DISCOUNT (объект не даёт скидку), NO_CARD, NO_BALANCE, BAD_AMOUNT,
--   NO_RATE (нет свежего курса ЦБ), TOO_SMALL (сумма мала). Скидка есть — reason = null.
create or replace function project.ti_bonus_app_discount(p_user_id uuid, p_place_id text, p_amount text default null)
    returns table
            (
                place_id         uuid,
                full_amount      bigint,
                discount_amount  bigint,
                amount           bigint,
                discount_percent integer,
                max_discount_usd numeric,
                discount_usd     numeric,
                balance_usd      numeric,
                reason           varchar
            )
    language plpgsql
    stable
as
$$
declare
    v_place   uuid    := project.ti_bonus_try_uuid(p_place_id);
    v_amount  numeric := project.ti_bonus_try_tiyin(p_amount);
    v_found   boolean := false;
    v_pct     integer;
    v_cap     numeric;
    v_cards   integer;
    v_balance numeric;
    v_rate    numeric;
    v_disc    numeric := 0;
    v_usd     numeric := 0;
    v_reason  varchar;
begin
    select true,
           case when p.state = 1 and p.moderator_status = 'ACCEPTED' then nullif(p.card_discount_percentage, 0)::integer end,
           p.card_discount_max_usd
    into v_found, v_pct, v_cap
    from project.places p
    where p.id = v_place;

    -- остаток карт и то, что лежит в резерве неоплаченных платежей: новый платёж их освободит
    select count(*), coalesce(sum(c.balance_usd), 0)
    into v_cards, v_balance
    from project.ti_bonus_cards c
    where c.user_id = p_user_id
      and c.status = 'ACTIVE';
    v_balance := v_balance + coalesce((select sum(d.discount_usd)
                                       from project.ti_bonus_discounts d
                                                join project.realpay_transaction rt on rt.id = d.payment_id
                                       where d.user_id = p_user_id
                                         and d.status = 'RESERVED'
                                         and rt.status = 'NEW'), 0);

    if v_found is not true then
        v_reason := 'PLACE_NOT_FOUND';
    elsif v_pct is null then
        v_reason := 'NO_DISCOUNT';
    elsif v_cards = 0 then
        v_reason := 'NO_CARD';
    elsif v_balance <= 0 then
        v_reason := 'NO_BALANCE';
    elsif nullif(btrim(p_amount), '') is not null then
        if v_amount is null then
            v_reason := 'BAD_AMOUNT';
        else
            begin
                select cr.rate into v_rate from project.ti_currency_rate('USD') cr;
            exception
                when raise_exception then
                    v_reason := 'NO_RATE';
            end;
            if v_reason is null then
                select dc.discount_amount, dc.discount_usd
                into v_disc, v_usd
                from project.ti_bonus_discount_calc(project.ti_bonus_to_sum(v_amount), v_pct, v_cap, v_balance, v_rate, 1000) dc;
                if v_disc <= 0 then
                    v_reason := 'TOO_SMALL';
                end if;
            end if;
        end if;
    end if;

    return query select v_place,
                        v_amount::bigint,
                        case when v_amount is not null then project.ti_bonus_to_tiyin(v_disc)::bigint end,
                        (v_amount - project.ti_bonus_to_tiyin(v_disc))::bigint,
                        v_pct,
                        v_cap,
                        v_usd,
                        v_balance,
                        v_reason;
end;
$$;


-- Применить скидку к своему новому платежу: сразу после payment/create, до открытия RealPay.
-- Всегда одна строка. amount — сколько платить, в тийинах: ровно её передать в RealPay. Сбой
-- бонусов оплату не останавливает: сумма полная, reason = ERROR, запись — в ti_bonus_errors.
-- reason, если скидки нет: PAYMENT_NOT_FOUND (нет такого или чужой), PAYMENT_NOT_NEW (уже
-- оплачивается), CARD_PAYMENT (покупка карты), RELEASED (резерв снят, нужен новый платёж), ERROR
-- и причины из ti_bonus_app_discount.
create or replace function project.ti_bonus_app_discount_apply(p_user_id uuid, p_payment_id text)
    returns table
            (
                payment_id       uuid,
                kassa_id         varchar,
                full_amount      bigint,
                discount_amount  bigint,
                amount           bigint,
                discount_percent integer,
                discount_usd     numeric,
                balance_usd      numeric,
                reason           varchar
            )
    language plpgsql
as
$$
declare
    t        record;
    r        record;
    v_pay    uuid := project.ti_bonus_try_uuid(p_payment_id);
    v_pct    integer;
    v_reason varchar;
    v_err    text;
begin
    select rt.id, rt.kassa_id, rt.amount, rt.status, rt.place_id
    into t
    from project.realpay_transaction rt
    where rt.id = v_pay
      and rt.user_id = p_user_id
      and rt.state = 1;
    if not found then
        return query select null::uuid, null::varchar, null::bigint, null::bigint, null::bigint, null::integer,
                            null::numeric, null::numeric, 'PAYMENT_NOT_FOUND'::varchar;
        return;
    end if;

    if t.status <> 'NEW' then
        v_reason := 'PAYMENT_NOT_NEW';
    elsif exists (select 1 from project.ti_bonus_cards c where c.payment_id = t.id) then
        v_reason := 'CARD_PAYMENT';
    end if;
    if v_reason is not null then
        return query select t.id, t.kassa_id, t.amount::bigint, 0::bigint, t.amount::bigint, null::integer, 0::numeric,
                            null::numeric, v_reason;
        return;
    end if;

    begin
        select * into r from project.ti_bonus_discount_apply(t.id) a;
    exception
        when others then
            get stacked diagnostics v_err = message_text;
            insert into project.ti_bonus_errors (source, payment_id, message, detail)
            values ('discount_apply', t.id, left(v_err, 1000), 'user_id=' || p_user_id);
            return query select t.id, t.kassa_id, t.amount::bigint, 0::bigint, t.amount::bigint, null::integer, 0::numeric,
                                null::numeric, 'ERROR'::varchar;
            return;
    end;

    if r.discount_id is not null then
        select d.discount_percent into v_pct from project.ti_bonus_discounts d where d.id = r.discount_id;
    elsif exists (select 1 from project.ti_bonus_discounts d where d.payment_id = t.id) then
        v_reason := 'RELEASED';
    else
        select coalesce(pv.reason, 'TOO_SMALL')
        into v_reason
        from project.ti_bonus_app_discount(p_user_id, t.place_id::text, t.amount::text) pv;
    end if;

    return query
        select rt.id,
               rt.kassa_id,
               (rt.amount + project.ti_bonus_to_tiyin(r.discount_amount))::bigint,
               project.ti_bonus_to_tiyin(r.discount_amount)::bigint,
               rt.amount::bigint,
               v_pct,
               r.discount_usd,
               r.balance_usd,
               v_reason
        from project.realpay_transaction rt
        where rt.id = t.id;
end;
$$;

commit;


-- =====================================================================================
-- Проверка после commit (только чтение)
-- =====================================================================================

-- 1. Тийины: ждём 600000.00, 24035400 и «да» в обеих функциях
select project.ti_bonus_to_sum(60000000)                                                                as sum_600000,
       project.ti_bonus_to_tiyin(240354)                                                                as tiyin_24035400,
       case when pg_get_functiondef('project.ti_bonus_discount_apply(uuid, numeric)'::regprocedure) like '%ti_bonus_to_tiyin%'
                then 'да' else 'НЕТ' end                                                                as discount_apply_new,
       case when pg_get_functiondef('project.ti_bonus_card_order(uuid, varchar, uuid)'::regprocedure) like '%ti_bonus_to_tiyin%'
                then 'да' else 'НЕТ' end                                                                as card_order_new;

-- 2. Типы карт для приложения: X2, X5, X10 с ценой в сумах по сегодняшнему курсу
select c.code, c.name, c.price_usd, c.price_uzs, c.rate, c.rate_date, c.total_usd, c.accrual_days, c.burn_months
from project.ti_bonus_app_card_types('ru') c;

-- 3. Функции на месте и принадлежат project (ожидается 22 строки, у всех owner = project)
select p.proname, pg_get_userbyid(p.proowner) as owner
from pg_proc p
         join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'project'
  and p.proname in ('ti_bonus_to_sum', 'ti_bonus_to_tiyin', 'ti_bonus_tr', 'ti_bonus_try_uuid', 'ti_bonus_try_tiyin',
                    'ti_bonus_try_page', 'ti_bonus_user_info', 'ti_bonus_mask_name', 'ti_bonus_discount_calc',
                    'ti_bonus_discount_apply', 'ti_bonus_discount_release', 'ti_bonus_discount_confirm',
                    'ti_bonus_sync', 'ti_bonus_card_order',
                    'ti_bonus_admin_draw', 'ti_bonus_admin_winners', 'ti_bonus_app_card_types',
                    'ti_bonus_app_my_cards', 'ti_bonus_app_card_history', 'ti_bonus_app_draws',
                    'ti_bonus_app_discount', 'ti_bonus_app_discount_apply')
order by p.proname;
