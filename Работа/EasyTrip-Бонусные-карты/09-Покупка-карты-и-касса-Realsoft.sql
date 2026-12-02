-- =====================================================================================
-- Миграция 09 (02.12.2026): покупка карты через кассу Realsoft и её callback-и.
--
-- Касса карт — строка в merchant, заведённая вручную 02.12.2026: мерчант и объект Realsoft (merchant и
-- places, id 00000000-0000-0000-0000-000000000000), kassa_id 47517466-bed7-4911-8226-3136f47e6b24.
-- Платёж за карту пишется на этого мерчанта и его объект.
--
-- Добавляет:
--   - настройку card_kassa_id = kassa_id кассы Realsoft (пусто — продажа закрыта);
--   - ti_bonus_app_card_buy — заказ карты из приложения (POST v1/ti/bonus/card/buy, P04). Пока у объекта
--     кассы нет владельца (places.user_id), отвечает NO_OWNER: владельцу уходит уведомление «Вам поступил
--     платёж», и без владельца оплата может упасть уже после списания денег;
--   - ti_bonus_rp_* — ответы на callback-и RealPay кассы Realsoft (v1/ti/real-pay/callback/*,
--     P04). Работают только с платежами за карты: оплаты объектам им не видны;
--   - правило: владелец в своём объекте скидку не получает (ti_bonus_discount_apply,
--     ti_bonus_app_discount — причина OWN_PLACE).
-- Таблицы не меняются. Повторный запуск ничего не ломает.
--
-- Запуск: база microservice, весь файл одним прогоном (DataGrip: консоль на microservice,
-- Ctrl+A, Ctrl+Enter). Скрипт сам переходит на роль project. Нужны 01, 07, 08.
--
-- Коды чека (ИКПУ, код упаковки, ставка НДС) — в строке кассы в merchant: spic, package_code, vat_percent.
-- Пусто — коды боевого callback-а info и НДС 0.
-- Реквизиты кассы в RealPay: вход — payment_id; выход для info — product_name, для payment — payment_status.
-- =====================================================================================

begin;
set local lock_timeout = '5s';
set local role project;


-- =====================================================================================
-- 1. Настройка: касса карт
-- =====================================================================================

insert into project.ti_bonus_settings (code, value, comment)
values ('card_kassa_id', '47517466-bed7-4911-8226-3136f47e6b24',
        'kassa_id кассы Realsoft, через которую продаются карты (merchant.kassa_id): платёж пишется на её мерчанта '
            || 'и его объект. Пусто — продажа закрыта')
on conflict (code) do nothing;


-- =====================================================================================
-- 2. Помощники callback-ов
-- =====================================================================================

-- Ответ RealPay с ошибкой: отрицательный код и текст для клиента.
create or replace function project.ti_bonus_rp_fail(p_code integer, p_message varchar)
    returns jsonb
    language sql
    immutable
as
$$
select jsonb_build_object('response_code', p_code, 'response_message', p_message)
$$;


-- Время из запроса RealPay: 2026-12-02 12:00:00 (секунды и доли — по желанию). Иначе — null.
create or replace function project.ti_bonus_try_timestamp(p_value text)
    returns timestamp
    language sql
    stable
as
$$
select case
           when btrim(p_value) ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}[:][0-9]{2}([:][0-9]{2}([.][0-9]+){0,1}){0,1}$'
               and pg_input_is_valid(replace(btrim(p_value), 'T', ' '), 'timestamp')
               then replace(btrim(p_value), 'T', ' ')::timestamp end
$$;


-- Платёж за карту по id; не платёж за карту — пусто.
create or replace function project.ti_bonus_rp_card_payment(p_payment_id uuid)
    returns setof project.realpay_transaction
    language sql
    stable
as
$$
select t.*
from project.realpay_transaction t
where t.id = p_payment_id
  and t.state = 1
  and exists (select 1 from project.ti_bonus_cards c where c.payment_id = t.id)
$$;


-- Статус платежа для RealPay (как у боевых callback-ов payment и check-status).
create or replace function project.ti_bonus_rp_tx_json(p_payment_id uuid)
    returns jsonb
    language sql
    stable
as
$$
select jsonb_build_object('time', to_char(t.updated_at, 'YYYY-MM-DD HH24:MI:SS'),
                          'status', t.status,
                          'transaction_id', t.transaction_id,
                          'external_id', t.id::text,
                          'amount', t.amount,
                          'additional', jsonb_build_object('payment_status', t.status),
                          'response_code', 0,
                          'response_message', 'Success')
from project.realpay_transaction t
where t.id = p_payment_id
$$;


-- =====================================================================================
-- 3. Callback-и кассы Realsoft. Сбой внутри — ответ −1 и запись в ti_bonus_errors.
-- =====================================================================================

-- info: можно ли оплатить заказ карты. Сумма — в тийинах, как прислал RealPay.
create or replace function project.ti_bonus_rp_info(p_payment_id text, p_kassa_id text, p_amount text)
    returns jsonb
    language plpgsql
as
$$
declare
    r       record;
    v_vat   numeric;
    v_phone text;
    v_res   jsonb;
    v_err   text;
begin
    select t.id, t.status, t.amount, t.kassa_id, t.user_id, c.status as card_status, c.created_at as ordered_at,
           ct.name_uz as card_name, m.tin_or_pinfl::text as tin_or_pinfl, nullif(btrim(m.spic), '') as spic,
           nullif(btrim(m.package_code), '') as package_code, coalesce(m.vat_percent, 0) as vat_percent
    into r
    from project.realpay_transaction t
             join project.ti_bonus_cards c on c.payment_id = t.id
             join project.ti_bonus_card_types ct on ct.id = c.card_type_id
             join project.merchant m on m.id = t.merchant_id
    where t.id = project.ti_bonus_try_uuid(p_payment_id)
      and t.state = 1;

    -- нет такого заказа карты или он для другой кассы — причину не раскрываем
    if not found or r.kassa_id is distinct from btrim(coalesce(p_kassa_id, '')) then
        return project.ti_bonus_rp_fail(-1, 'To''lov topilmadi');
    end if;
    if r.status <> 'NEW' or r.card_status not in ('PENDING', 'CANCELLED') then
        return project.ti_bonus_rp_fail(-2, 'To''lov allaqachon amalga oshirilgan yoki bekor qilingan');
    end if;
    -- цена считалась по курсу дня заказа: старый заказ не оплачиваем
    if r.ordered_at < now() - interval '1 day' then
        return project.ti_bonus_rp_fail(-4, 'Buyurtma eskirgan, kartani qaytadan tanlang');
    end if;
    if project.ti_bonus_try_tiyin(p_amount) is distinct from r.amount then
        return project.ti_bonus_rp_fail(-3, 'To''lov summasi mos kelmadi');
    end if;

    -- НДС входит в цену: сумма × ставка / (100 + ставка)
    v_vat := case when r.vat_percent > 0 then round(r.amount * r.vat_percent / (100 + r.vat_percent)) else 0 end;
    v_res := jsonb_build_object(
            -- ключ — как выходное поле кассы карт в RealPay (Chiquvchi parametrlar, ответ info)
            'additional', jsonb_build_object('product_name', 'Easy-trip: ' || r.card_name),
            'ofd', jsonb_build_object('items', jsonb_build_array(jsonb_build_object(
                    'name', 'Easy-trip ' || r.card_name,
                    'barcode', '',
                    'label', '',
                    -- коды ИКПУ и упаковки — у кассы в merchant; нет — те же, что у боевого callback-а info
                    'spic', coalesce(r.spic, '10899002001000000'),
                    'package_code', coalesce(r.package_code, '1165336'),
                    'good_price', r.amount,
                    'price', r.amount,
                    'vat', v_vat,
                    'vat_percent', r.vat_percent,
                    'amount', 1,
                    'discount', 0,
                    'other', 0,
                    'commission_info', case
                                           when length(coalesce(r.tin_or_pinfl, '')) = 14
                                               then jsonb_build_object('tin', '', 'pinfl', r.tin_or_pinfl)
                                           else jsonb_build_object('tin', coalesce(r.tin_or_pinfl, ''), 'pinfl', '') end))),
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


-- payment: RealPay сообщает IN_PROGRESS, потом SUCCESS или ERROR. Условия — как у боевого callback-а:
-- касса и сумма совпали, одна транзакция RealPay на платёж, статус назад не откатывается.
-- SUCCESS активирует карту (триггер платежа), ERROR отменяет заказ.
create or replace function project.ti_bonus_rp_payment(p_transaction_id text, p_time text, p_kassa_id text, p_amount text,
                                                       p_status text, p_description text, p_payment_type text,
                                                       p_payment_id text)
    returns jsonb
    language plpgsql
as
$$
declare
    v_id     uuid    := project.ti_bonus_try_uuid(p_payment_id);
    v_tx     varchar := left(btrim(coalesce(p_transaction_id, '')), 50);
    v_status varchar := upper(btrim(coalesce(p_status, '')));
    v_kassa  varchar := btrim(coalesce(p_kassa_id, ''));
    v_amount numeric := project.ti_bonus_try_tiyin(p_amount);
    t        project.realpay_transaction%rowtype;
    v_err    text;
begin
    update project.realpay_transaction rt
    set transaction_id = v_tx,
        status         = v_status,
        payment_type   = left(p_payment_type, 10),
        description    = left(p_description, 255),
        rp_time        = coalesce(project.ti_bonus_try_timestamp(p_time), rt.rp_time),
        updated_at     = now()
    where rt.id = v_id
      and rt.state = 1
      and rt.kassa_id = v_kassa
      and rt.amount = v_amount
      and v_tx <> ''
      and (rt.transaction_id is null or rt.transaction_id = v_tx)
      and ((rt.status = 'NEW' and v_status in ('IN_PROGRESS', 'SUCCESS', 'ERROR'))
        or (rt.status = 'IN_PROGRESS' and v_status in ('SUCCESS', 'ERROR')))
      and exists (select 1 from project.ti_bonus_cards c where c.payment_id = rt.id);

    select * into t from project.ti_bonus_rp_card_payment(v_id);
    if not found then
        return project.ti_bonus_rp_fail(-1, 'To''lov topilmadi');
    end if;
    -- касса или сумма не совпали, или платёж уже привязан к другой транзакции — строку не тронули
    if t.kassa_id is distinct from v_kassa or t.amount is distinct from v_amount or t.transaction_id is distinct from v_tx then
        return project.ti_bonus_rp_fail(-2, 'Tranzaksiya ma''lumotlari mos kelmadi');
    end if;
    -- статус — из базы: повтор или опоздавший IN_PROGRESS получат уже сохранённый
    return project.ti_bonus_rp_tx_json(t.id);
exception
    when others then
        get stacked diagnostics v_err = message_text;
        insert into project.ti_bonus_errors (source, payment_id, message, detail)
        values ('rp_payment', v_id, left(v_err, 1000), 'status=' || coalesce(p_status, '') || ', transaction=' || coalesce(p_transaction_id, ''));
        return project.ti_bonus_rp_fail(-1, 'Xatolik yuz berdi');
end;
$$;


-- check-status: статус транзакции RealPay. Нет такой у платежей за карты — строго −99999.
create or replace function project.ti_bonus_rp_check_status(p_transaction_id text)
    returns jsonb
    language plpgsql
    stable
as
$$
declare
    v_id uuid;
begin
    select t.id
    into v_id
    from project.realpay_transaction t
    where t.transaction_id = btrim(coalesce(p_transaction_id, ''))
      and t.state = 1
      and exists (select 1 from project.ti_bonus_cards c where c.payment_id = t.id);
    if v_id is null then
        return project.ti_bonus_rp_fail(-99999, 'Tranzaksiya topilmadi');
    end if;
    return project.ti_bonus_rp_tx_json(v_id);
end;
$$;


-- cancel: RealPay возвращает деньги за карту. Отменяется только SUCCESS, карта отзывается (триггер).
-- Средствами карты уже пользовались (скидка в работе или оплачена, или что-то сгорело) — отказ:
-- иначе карту можно купить, потратить и вернуть деньги.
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
    select t.id, t.status, c.id as card_id
    into r
    from project.realpay_transaction t
             join project.ti_bonus_cards c on c.payment_id = t.id
    where t.transaction_id = btrim(coalesce(p_transaction_id, ''))
      and t.state = 1
    for update of t;
    if not found then
        return project.ti_bonus_rp_fail(-1, 'Tranzaksiya topilmadi');
    end if;
    v_id := r.id;

    if r.status = 'SUCCESS' then
        if exists (select 1
                   from project.ti_bonus_card_ledger l
                            left join project.ti_bonus_discounts d on d.id = l.discount_id
                   where l.card_id = r.card_id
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


-- reconciliation: платежи за карты с временем RealPay в периоде. Пустой период — не ошибка.
create or replace function project.ti_bonus_rp_reconciliation(p_from_date text, p_to_date text)
    returns jsonb
    language plpgsql
    stable
as
$$
declare
    v_from timestamp := project.ti_bonus_try_timestamp(p_from_date);
    v_to   timestamp := project.ti_bonus_try_timestamp(p_to_date);
begin
    if v_from is null or v_to is null then
        return project.ti_bonus_rp_fail(-1, 'Sana noto''g''ri');
    end if;
    return jsonb_build_object(
            'transactions', coalesce((select jsonb_agg(jsonb_build_object('time', to_char(t.updated_at, 'YYYY-MM-DD HH24:MI:SS'),
                                                                          'status', t.status,
                                                                          'transaction_id', t.transaction_id,
                                                                          'external_id', t.id::text,
                                                                          'amount', t.amount)
                                                       order by t.rp_time, t.id)
                                      from project.realpay_transaction t
                                      where t.state = 1
                                        and t.transaction_id is not null
                                        and t.rp_time between v_from and v_to
                                        and exists (select 1 from project.ti_bonus_cards c where c.payment_id = t.id)), '[]'::jsonb),
            'response_code', 0,
            'response_message', 'Success');
end;
$$;


-- =====================================================================================
-- 4. Покупка карты из приложения
-- =====================================================================================

-- Заказ карты: платёж на кассу Realsoft в тийинах по курсу ЦБ на сегодня и карта PENDING. Платёж
-- записывается на мерчанта кассы и его объект (merchant.place_id). Дальше приложение платит через
-- RealPay ровно amount; оплата активирует карту.
-- Незавершённый заказ того же типа за последние 25 минут возвращается снова: двойное нажатие не
-- плодит платежи. reason, если заказа нет: NO_USER, BAD_TYPE, NO_KASSA (касса не вписана или у неё нет
-- действующей строки в merchant с объектом), NO_OWNER (у объекта кассы нет владельца), NO_RATE.
create or replace function project.ti_bonus_app_card_buy(p_user_id uuid, p_code text, p_referrer text default null)
    returns table
            (
                payment_id uuid,
                kassa_id   varchar,
                amount     bigint,
                card_id    uuid,
                code       varchar,
                price_usd  numeric,
                price_uzs  numeric,
                rate       numeric,
                rate_date  text,
                reason     varchar
            )
    language plpgsql
as
$$
declare
    v_code  varchar := upper(btrim(coalesce(p_code, '')));
    v_kassa varchar := project.ti_bonus_setting('card_kassa_id');
    v_place uuid;
    v_owner uuid;
    v_mid   uuid;
    q       record;
    v_pay   uuid;
    v_card  uuid;
begin
    if p_user_id is null then
        return query select null::uuid, null::varchar, null::bigint, null::uuid, null::varchar, null::numeric, null::numeric,
                            null::numeric, null::text, 'NO_USER'::varchar;
        return;
    end if;
    if not exists (select 1 from project.ti_bonus_card_types ct where ct.code = v_code and ct.state = 1 and ct.is_on_sale) then
        return query select null::uuid, null::varchar, null::bigint, null::uuid, null::varchar, null::numeric, null::numeric,
                            null::numeric, null::text, 'BAD_TYPE'::varchar;
        return;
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
        return query select null::uuid, null::varchar, null::bigint, null::uuid, v_code, null::numeric, null::numeric,
                            null::numeric, null::text, 'NO_KASSA'::varchar;
        return;
    end if;
    -- владельцу объекта боевой триггер notify_trg_payment_success шлёт «Вам поступил платёж», а
    -- notifications.user_id обязателен: без владельца оплата может упасть уже после списания денег
    if v_owner is null then
        return query select null::uuid, null::varchar, null::bigint, null::uuid, v_code, null::numeric, null::numeric,
                            null::numeric, null::text, 'NO_OWNER'::varchar;
        return;
    end if;

    begin
        select * into q from project.ti_bonus_card_quote(v_code);
    exception
        when raise_exception then
            return query select null::uuid, null::varchar, null::bigint, null::uuid, v_code, null::numeric, null::numeric,
                                null::numeric, null::text, 'NO_RATE'::varchar;
            return;
    end;

    select c.id, c.payment_id
    into v_card, v_pay
    from project.ti_bonus_cards c
             join project.realpay_transaction rt on rt.id = c.payment_id
    where c.user_id = p_user_id
      and c.card_type_id = q.card_type_id
      and c.status = 'PENDING'
      and c.created_at > now() - interval '25 minutes'
      and rt.state = 1
      and rt.status = 'NEW'
      and rt.kassa_id = v_kassa
      and rt.amount = project.ti_bonus_to_tiyin(q.pay_amount)
    order by c.created_at desc
    limit 1;

    if v_card is null then
        insert into project.realpay_transaction (user_id, place_id, merchant_id, kassa_id, amount, state)
        values (p_user_id, v_place, v_mid, v_kassa, project.ti_bonus_to_tiyin(q.pay_amount), 1)
        returning id into v_pay;
        v_card := project.ti_bonus_card_order(v_pay, v_code, project.ti_bonus_try_uuid(p_referrer));
    end if;

    return query select v_pay, v_kassa, project.ti_bonus_to_tiyin(q.pay_amount)::bigint, v_card, q.code::varchar,
                        q.price_usd, q.pay_amount, q.rate, to_char(q.rate_date, 'YYYY-MM-DD'), null::varchar;
end;
$$;


-- =====================================================================================
-- 5. Владелец в своём объекте скидку не получает
-- =====================================================================================

-- Скидка к новому платежу объекту: резервирует средства карт и уменьшает realpay_transaction.amount
-- до суммы к оплате. Сумма платежа — в тийинах, результат и p_min_pay — в сумах.
-- Нет карты, остатка или скидки у объекта, платит сам владелец объекта — возвращает discount_id = null
-- и полную сумму. p_min_pay — сколько минимум должно остаться к оплате. Резерв этого платежа уже снят —
-- тоже null: для скидки нужен новый платёж.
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

    -- объект действует, прошёл модерацию и даёт скидку по карте; владелец сам себе скидку не даёт,
    -- иначе получал бы шансы в розыгрышах туристов и объектов даром
    select p.card_discount_percentage, p.card_discount_max_usd
    into v_pct, v_cap
    from project.places p
    where p.id = t.place_id
      and p.state = 1
      and p.moderator_status = 'ACCEPTED'
      and p.user_id is distinct from t.user_id;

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


-- Какая скидка будет у этого туриста в этом объекте. Ничего не резервирует и не пишет.
-- Суммы — в тийинах; без p_amount — только %, потолок и остаток. reason — почему скидки нет:
--   PLACE_NOT_FOUND, OWN_PLACE (свой объект), NO_DISCOUNT (объект не даёт скидку), NO_CARD, NO_BALANCE,
--   BAD_AMOUNT, NO_RATE (нет свежего курса ЦБ), TOO_SMALL (сумма мала). Скидка есть — reason = null.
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
    v_own     boolean := false;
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
           coalesce(p.user_id = p_user_id, false),
           case when p.state = 1 and p.moderator_status = 'ACCEPTED' then nullif(p.card_discount_percentage, 0)::integer end,
           p.card_discount_max_usd
    into v_found, v_own, v_pct, v_cap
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
    elsif v_own then
        v_reason := 'OWN_PLACE';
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

commit;


-- =====================================================================================
-- Проверка после commit (только чтение)
-- =====================================================================================

-- 1. Касса карт: kassa_ok = true — строка в merchant с объектом есть; owner_set = false — у объекта нет
--    владельца, покупка отвечает NO_OWNER (что вписать — 00-Обзор.md, «Покупка карты»). spic и package_code
--    пусто, vat_percent 0 — в чеке коды боевого info и НДС 0.
select s.value                 as card_kassa_id,
       m.id is not null        as kassa_ok,
       m.place_id,
       p.name_uz               as place_name,
       p.user_id is not null   as owner_set,
       m.spic,
       m.package_code,
       m.vat_percent
from project.ti_bonus_settings s
         left join project.merchant m on m.kassa_id = s.value and m.state = 1
         left join project.places p on p.id = m.place_id
where s.code = 'card_kassa_id';

-- 2. Покупка: неизвестная карта — BAD_TYPE; X2 — NO_OWNER, пока у объекта кассы нет владельца, потом пусто
--    (заказ создан). В транзакции с откатом: настоящий заказ здесь не нужен.
begin;
select (select b.reason from project.ti_bonus_app_card_buy('00000000-0000-0000-0000-000000000000', 'X2') b) as x2,
       (select b.reason from project.ti_bonus_app_card_buy('00000000-0000-0000-0000-000000000000', 'X7') b) as x7;
rollback;

-- 3. Функции на месте и принадлежат project (ожидается 12 строк, у всех owner = project)
select p.proname, pg_get_userbyid(p.proowner) as owner
from pg_proc p
         join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'project'
  and p.proname in ('ti_bonus_rp_fail', 'ti_bonus_try_timestamp', 'ti_bonus_rp_card_payment', 'ti_bonus_rp_tx_json',
                    'ti_bonus_rp_info', 'ti_bonus_rp_payment', 'ti_bonus_rp_check_status', 'ti_bonus_rp_cancel',
                    'ti_bonus_rp_reconciliation', 'ti_bonus_app_card_buy', 'ti_bonus_discount_apply',
                    'ti_bonus_app_discount')
order by p.proname;
