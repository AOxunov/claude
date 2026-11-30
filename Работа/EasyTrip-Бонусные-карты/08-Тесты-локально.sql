-- =====================================================================================
-- Тесты миграции 08. ТОЛЬКО ДЛЯ ЛОКАЛЬНОЙ КОПИИ с 01, 07 и 08 (данные 03 не нужны, но не мешают).
-- Всё в одной транзакции и в конце откатывается: база остаётся как была.
-- Запуск (под суперпользователем): psql -v ON_ERROR_STOP=1 -d microservice -f 08-Тесты-локально.sql
-- Первая неудачная проверка останавливает скрипт. Курс в тестах: 12 650,43 сума за $1.
-- =====================================================================================

\set ON_ERROR_STOP 1
set client_min_messages = notice;

begin;

create schema if not exists ti_bonus_test;

create or replace function ti_bonus_test.ok(p_cond boolean, p_label text) returns void
    language plpgsql as
$$
begin
    if p_cond is distinct from true then
        raise exception 'FAIL: %', p_label;
    end if;
    raise notice 'ok: %', p_label;
end;
$$;

create or replace function ti_bonus_test.raises(p_sql text, p_label text) returns void
    language plpgsql as
$$
begin
    begin
        execute p_sql;
    exception
        when others then
            raise notice 'ok: % (ошибка: %)', p_label, sqlerrm;
            return;
    end;
    raise exception 'FAIL: % — ожидалась ошибка', p_label;
end;
$$;

-- Действие и проверка его итога — всегда разными операторами: подзапрос в том же операторе изменений
-- не увидит.

-- платёж объекту, как его создаёт payment/create: сумма — в тийинах
create or replace function ti_bonus_test.new_pay(p_user uuid, p_place uuid, p_tiyin numeric) returns uuid
    language sql as
$$
insert into project.realpay_transaction (user_id, place_id, merchant_id, kassa_id, amount)
select p_user, m.place_id, m.id, m.kassa_id, p_tiyin
from project.merchant m
where m.place_id = p_place
returning id
$$;

-- callback info: RealPay можно платить, только если платёж NEW и сумма совпала
create or replace function ti_bonus_test.cb_info(p_payment uuid, p_amount numeric) returns boolean
    language sql as
$$
select t.status = 'NEW' and t.amount = p_amount
from project.realpay_transaction t
where t.id = p_payment
  and t.state = 1
$$;

-- callback payment: те же условия, что у стадии updater в platon; false — строку не тронул
create or replace function ti_bonus_test.cb_payment(p_payment uuid, p_amount numeric, p_status varchar) returns boolean
    language sql as
$$
with u as (
    update project.realpay_transaction t
        set transaction_id = 'TEST-' || p_payment, status = p_status, rp_time = now(), updated_at = now()
        where t.id = p_payment
            and t.state = 1
            and t.amount = p_amount
            and (t.transaction_id is null or t.transaction_id = 'TEST-' || p_payment)
            and ((t.status = 'NEW' and p_status in ('IN_PROGRESS', 'SUCCESS', 'ERROR'))
                or (t.status = 'IN_PROGRESS' and p_status in ('SUCCESS', 'ERROR')))
        returning 1)
select exists (select 1 from u)
$$;

create or replace function ti_bonus_test.cb_cancel(p_payment uuid) returns boolean
    language sql as
$$
with u as (
    update project.realpay_transaction t
        set status = 'CANCELLED', cancelled_at = now(), updated_at = now()
        where t.id = p_payment and t.state = 1 and t.status = 'SUCCESS'
        returning 1)
select exists (select 1 from u)
$$;

create or replace function ti_bonus_test.amount(p_payment uuid) returns numeric
    language sql as
$$
select amount
from project.realpay_transaction
where id = p_payment
$$;

-- карта туриста с оплатой p_ago назад; возвращает id карты
create or replace function ti_bonus_test.new_card(p_user uuid, p_place uuid, p_code varchar, p_ago interval) returns uuid
    language plpgsql as
$$
declare
    v_pay  uuid;
    v_card uuid;
begin
    select ti_bonus_test.new_pay(p_user, p_place, q.pay_amount * 100) into v_pay from project.ti_bonus_card_quote(p_code) q;
    v_card := project.ti_bonus_card_order(v_pay, p_code);
    update project.realpay_transaction set status = 'SUCCESS' where id = v_pay;
    if p_ago > interval '0' then
        raise exception 'new_card: задним числом — через ti_bonus_test.old_card';
    end if;
    return v_card;
end;
$$;

-- то же, но активация задним числом: платёж остаётся NEW, карту активирует сама функция
create or replace function ti_bonus_test.old_card(p_user uuid, p_place uuid, p_code varchar, p_ago interval) returns uuid
    language plpgsql as
$$
declare
    v_pay  uuid;
    v_card uuid;
begin
    select ti_bonus_test.new_pay(p_user, p_place, q.pay_amount * 100) into v_pay from project.ti_bonus_card_quote(p_code) q;
    v_card := project.ti_bonus_card_order(v_pay, p_code);
    perform project.ti_bonus_card_activate(v_card, now() - p_ago);
    return v_card;
end;
$$;

create or replace function ti_bonus_test.balance(p_user uuid) returns numeric
    language sql as
$$
select coalesce(sum(balance_usd), 0)
from project.ti_bonus_cards
where user_id = p_user
  and status = 'ACTIVE'
$$;

-- стадии platon зовут функции с полями-строками; таблица пользователей платформы в дампе отсутствует
create schema if not exists auth;
create table if not exists auth.pa_auth_users
(
    id           uuid primary key,
    username     varchar(255),
    full_name    varchar(255),
    mobile_phone varchar(255),
    state        smallint default 1
);

\set u1 '00000000-0000-4000-8000-000000000801'
\set u2 '00000000-0000-4000-8000-000000000802'
\set u3 '00000000-0000-4000-8000-000000000803'
\set u4 '00000000-0000-4000-8000-000000000804'
\set u5 '00000000-0000-4000-8000-000000000805'
\set u6 '00000000-0000-4000-8000-000000000806'
\set u7 '00000000-0000-4000-8000-000000000807'
\set owner '00000000-0000-4000-8000-000000000808'
\set nobody '00000000-0000-4000-8000-000000000809'
\set adm '00000000-0000-4000-8000-0000000008aa'
\set noid '00000000-0000-4000-8000-0000000008ff'

insert into project.places (place_type, name_uz, card_discount_percentage, state, moderator_status)
values ('HOTEL', 'T8 продажа карт', 0, 1, 'ACCEPTED')
returning id as pl_card \gset
insert into project.places (place_type, name_uz, name_ru, name_en, card_discount_percentage, state, moderator_status, user_id)
values ('HOTEL', 'T8 mehmonxona', 'T8 отель', 'T8 hotel', 10, 1, 'ACCEPTED', :'owner')
returning id as pl_hotel \gset
insert into project.places (place_type, name_uz, name_ru, card_discount_percentage, card_discount_max_usd, state, moderator_status)
values ('EATERY', '  ', 'T8 кафе', 50, 5, 1, 'ACCEPTED')
returning id as pl_cafe \gset
insert into project.places (place_type, name_uz, card_discount_percentage, state, moderator_status)
values ('STORE', 'T8 отклонён', 20, 1, 'REJECTED')
returning id as pl_rej \gset
insert into project.places (place_type, name_uz, card_discount_percentage, state, moderator_status)
values ('STORE', 'T8 выключен', 20, 0, 'ACCEPTED')
returning id as pl_off \gset
insert into project.places (place_type, name_uz, card_discount_percentage, state, moderator_status)
values ('STORE', 'T8 без скидки', 0, 1, 'ACCEPTED')
returning id as pl_zero \gset

insert into project.merchant (place_id, kassa_id, state, name)
values (:'pl_card', 'TEST-K8-CARD', 1, 'easy-trip'),
       (:'pl_hotel', 'TEST-K8-HOTEL', 1, 'hotel'),
       (:'pl_cafe', 'TEST-K8-CAFE', 1, 'cafe'),
       (:'pl_rej', 'TEST-K8-REJ', 1, 'store'),
       (:'pl_zero', 'TEST-K8-ZERO', 1, 'store');

select (now() at time zone 'Asia/Tashkent')::date as today \gset
insert into project.ti_currency_rates (currency, rate_date, rate, source)
values ('USD', :'today', 12650.43, 'TEST')
on conflict (currency, rate_date) do update set rate = excluded.rate;

-- ---------------------------------------------------------------- 1. Единицы и помощники
select ti_bonus_test.ok(project.ti_bonus_to_sum(60000000) = 600000 and project.ti_bonus_to_sum(60000055) = 600000.55,
                        'тийины → сумы: 60 000 000 = 600 000; 60 000 055 = 600 000,55');
select ti_bonus_test.ok(project.ti_bonus_to_tiyin(240354) = 24035400 and project.ti_bonus_to_tiyin(0.5) = 50
                            and project.ti_bonus_to_tiyin(project.ti_bonus_to_sum(60000055)) = 60000055,
                        'сумы → тийины и обратно без потерь');
select ti_bonus_test.ok(project.ti_bonus_tr('ru', 'u', 'r', 'e') = 'r' and project.ti_bonus_tr('EN-us', 'u', 'r', 'e') = 'e'
                            and project.ti_bonus_tr('uz', 'u', 'r', 'e') = 'u' and project.ti_bonus_tr(null, 'u', 'r', 'e') = 'u'
                            and project.ti_bonus_tr('xx', 'u', 'r', 'e') = 'u', 'язык: ru, en, uz; нет или незнакомый — uz');
select ti_bonus_test.ok(project.ti_bonus_tr('uz', ' ', 'r', 'e') = 'r' and project.ti_bonus_tr('en', 'u', 'r', null) = 'u'
                            and project.ti_bonus_tr('ru', '', null, 'e') = 'e' and project.ti_bonus_tr('ru', null, '', ' ') is null,
                        'нет перевода — первый непустой, нет ни одного — null');
select ti_bonus_test.ok(project.ti_bonus_try_uuid(' 00000000-0000-4000-8000-000000000801 ') = :'u1'
                            and project.ti_bonus_try_uuid('abc') is null and project.ti_bonus_try_uuid('') is null
                            and project.ti_bonus_try_uuid(null) is null, 'uuid из запроса: мусор и пусто — null');
select ti_bonus_test.ok(project.ti_bonus_try_tiyin('60000000') = 60000000 and project.ti_bonus_try_tiyin(' 100 ') = 100
                            and project.ti_bonus_try_tiyin('60000000.00') = 60000000, 'сумма из запроса: целая и с нулевой дробью');
select ti_bonus_test.ok(project.ti_bonus_try_tiyin('0') is null and project.ti_bonus_try_tiyin('-5') is null
                            and project.ti_bonus_try_tiyin('1e5') is null and project.ti_bonus_try_tiyin('NaN') is null
                            and project.ti_bonus_try_tiyin('Infinity') is null and project.ti_bonus_try_tiyin('abc') is null
                            and project.ti_bonus_try_tiyin('') is null and project.ti_bonus_try_tiyin(null) is null
                            and project.ti_bonus_try_tiyin('12345678901234') is null, 'сумма из запроса: ноль, минус, NaN, мусор, 14 знаков — null');
select ti_bonus_test.ok(project.ti_bonus_try_page('2', 1, 100) = 2 and project.ti_bonus_try_page('0', 20, 100) = 1
                            and project.ti_bonus_try_page('500', 20, 100) = 100 and project.ti_bonus_try_page('-1', 20, 100) = 20
                            and project.ti_bonus_try_page('abc', 20, 100) = 20 and project.ti_bonus_try_page(null, 20, 100) = 20,
                        'страница и размер: границы и мусор');
select ti_bonus_test.ok(project.ti_bonus_mask_name('Karimov Aziz Anvarovich') = 'K*** A***' and project.ti_bonus_mask_name(' aziz ') = 'A***'
                            and project.ti_bonus_mask_name('998901234567') = '9***' and project.ti_bonus_mask_name('') is null
                            and project.ti_bonus_mask_name(null) is null, 'имя победителя скрыто, пустое — null');

-- расчёт скидки отдельно
select ti_bonus_test.ok((select discount_amount = 60000 and discount_usd = 4.74
                         from project.ti_bonus_discount_calc(600000, 10, null, 40, 12650.43, 1000)), 'расчёт: 10% от 600 000 = 60 000 сум = $4.74');
select ti_bonus_test.ok((select discount_amount = 506017 and discount_usd = 40
                         from project.ti_bonus_discount_calc(9000000, 10, null, 40, 12650.43, 1000)), 'расчёт: не больше остатка $40 = 506 017 сум');
select ti_bonus_test.ok((select discount_amount = 63252 and discount_usd = 5
                         from project.ti_bonus_discount_calc(2000000, 50, 5, 40, 12650.43, 1000)), 'расчёт: потолок $5 = 63 252 сума');
select ti_bonus_test.ok((select discount_amount = 500 and discount_usd = 0.04
                         from project.ti_bonus_discount_calc(1500, 50, null, 40, 12650.43, 1000)), 'расчёт: к оплате остаётся 1000 сум');
select ti_bonus_test.ok((select bool_and(x.discount_amount = 0 and x.discount_usd = 0)
                         from (select * from project.ti_bonus_discount_calc(1000, 50, null, 40, 12650.43, 1000)
                               union all select * from project.ti_bonus_discount_calc(1001, 10, null, 40, 12650.43, 1000)
                               union all select * from project.ti_bonus_discount_calc(600000, 0, null, 40, 12650.43, 1000)
                               union all select * from project.ti_bonus_discount_calc(600000, null, null, 40, 12650.43, 1000)
                               union all select * from project.ti_bonus_discount_calc(600000, 10, null, 0, 12650.43, 1000)
                               union all select * from project.ti_bonus_discount_calc(600000, 10, null, null, 12650.43, 1000)
                               union all select * from project.ti_bonus_discount_calc(600000, 10, null, 40, null, 1000)
                               union all select * from project.ti_bonus_discount_calc(null, 10, null, 40, 12650.43, 1000)) x),
                        'расчёт: мала сумма, нет процента, остатка, курса или цены — нули');

-- ---------------------------------------------------------------- 2. Покупка карты: сумма платежа в тийинах
select pay_amount as x2_sum from project.ti_bonus_card_quote('X2') \gset
select ti_bonus_test.ok(:x2_sum = 253009, 'цена X2 = 20 × 12 650,43 = 253 009 сум');
select ti_bonus_test.new_pay(:'u7', :'pl_card', :x2_sum) as p_bad \gset
select ti_bonus_test.raises(format('select project.ti_bonus_card_order(%L, %L)', :'p_bad', 'X2'),
                            'платёж 253 009 тийинов (сумма как в сумах) — карту не купить');
select ti_bonus_test.new_pay(:'u7', :'pl_card', 25300900) as p_card7 \gset
select project.ti_bonus_card_order(:'p_card7', 'X2') as card7 \gset
select ti_bonus_test.ok((select status = 'PENDING' and pay_amount = 253009 and rate = 12650.43
                         from project.ti_bonus_cards where id = :'card7') and ti_bonus_test.amount(:'p_card7') = 25300900,
                        'платёж 25 300 900 тийинов — карта заказана, в карте 253 009 сум');
select ti_bonus_test.ok(ti_bonus_test.cb_payment(:'p_card7', 25300900, 'IN_PROGRESS')
                            and ti_bonus_test.cb_payment(:'p_card7', 25300900, 'SUCCESS'), 'RealPay провёл 25 300 900 тийинов');
select ti_bonus_test.ok((select status = 'ACTIVE' and balance_usd = 20 from project.ti_bonus_cards where id = :'card7'), 'карта активна, $20');

-- ---------------------------------------------------------------- 3. Скидка: платёж в тийинах
select ti_bonus_test.old_card(:'u1', :'pl_card', 'X2', interval '8 days') as card1 \gset
select ti_bonus_test.ok(ti_bonus_test.balance(:'u1') = 40, 'у туриста карта X2 на $40');
select ti_bonus_test.new_pay(:'u1', :'pl_hotel', 60000000) as p1 \gset
select discount_id as d1, price_amount as d1_price, discount_amount as d1_disc, pay_amount as d1_pay, discount_usd as d1_usd, balance_usd as d1_left
from project.ti_bonus_discount_apply(:'p1') \gset
select ti_bonus_test.ok(:d1_price = 600000 and :d1_disc = 60000 and :d1_pay = 540000 and :d1_usd = 4.74 and :d1_left = 35.26,
                        '600 000 сум, 10%: скидка 60 000 сум = $4.74 (а не все $40), осталось $35.26');
select ti_bonus_test.ok(ti_bonus_test.amount(:'p1') = 54000000, 'в RealPay уйдёт 54 000 000 тийинов = 540 000 сум');
select ti_bonus_test.ok((select price_amount = 600000 and discount_amount = 60000 and pay_amount = 540000 and rate = 12650.43
                         from project.ti_bonus_discounts where id = :'d1'), 'в ti_bonus_discounts — сумы');
select ti_bonus_test.ok((select discount_id = :'d1' and price_amount = 600000 and pay_amount = 540000
                         from project.ti_bonus_discount_apply(:'p1')) and ti_bonus_test.amount(:'p1') = 54000000,
                        'повторный apply — та же скидка, сумма второй раз не уменьшилась');
select ti_bonus_test.ok(not ti_bonus_test.cb_info(:'p1', 60000000) and not ti_bonus_test.cb_info(:'p1', 540000)
                            and ti_bonus_test.cb_info(:'p1', 54000000), 'callback info принимает только 54 000 000');
select ti_bonus_test.ok(not ti_bonus_test.cb_payment(:'p1', 60000000, 'IN_PROGRESS')
                            and ti_bonus_test.cb_payment(:'p1', 54000000, 'IN_PROGRESS')
                            and ti_bonus_test.cb_payment(:'p1', 54000000, 'SUCCESS'), 'оплата 54 000 000 прошла, 60 000 000 — нет');
select ti_bonus_test.ok((select status = 'CONFIRMED' from project.ti_bonus_discounts where id = :'d1'), 'скидка подтверждена');
select ti_bonus_test.ok((select count(*) = 2 and sum(amount_usd) = 2.37 from project.ti_bonus_prize_fund_ledger
                         where discount_id = :'d1' and op_type = 'SPEND'), 'в фонды по $1.185 от $4.74 (X2: / 2 и пополам)');
select ti_bonus_test.ok(ti_bonus_test.cb_cancel(:'p1'), 'RealPay отменил оплату');
select ti_bonus_test.ok((select status = 'REFUNDED' and returned_usd = 4.74 from project.ti_bonus_discounts where id = :'d1')
                            and ti_bonus_test.balance(:'u1') = 40 and ti_bonus_test.amount(:'p1') = 54000000,
                        'отмена оплаты: $4.74 вернулись на карту, сумма платежа осталась оплаченной');

select ti_bonus_test.new_pay(:'u1', :'pl_hotel', 60000055) as p1t \gset
select ti_bonus_test.ok((select price_amount = 600000.55 and discount_amount = 60000 and pay_amount = 540000.55
                         from project.ti_bonus_discount_apply(:'p1t')) and ti_bonus_test.amount(:'p1t') = 54000055,
                        'платёж с тийинами: скидка в целых сумах, 55 тийинов остались в платеже');
select ti_bonus_test.new_pay(:'u1', :'pl_cafe', 200000000) as p1c \gset
select ti_bonus_test.ok((select discount_amount = 63252 and discount_usd = 5 and balance_usd = 35
                         from project.ti_bonus_discount_apply(:'p1c')) and ti_bonus_test.amount(:'p1c') = 200000000 - 6325200,
                        'кафе 50% с потолком $5: 63 252 сума');
select ti_bonus_test.new_pay(:'u1', :'pl_hotel', 100000) as p1s \gset
select ti_bonus_test.ok((select discount_id is null and price_amount = 1000 and pay_amount = 1000 and discount_amount = 0
                         from project.ti_bonus_discount_apply(:'p1s')) and ti_bonus_test.amount(:'p1s') = 100000,
                        'платёж 1000 сум: скидки нет, сумма не изменилась');
select ti_bonus_test.ok(ti_bonus_test.balance(:'u1') = 40 and ti_bonus_test.amount(:'p1c') = 200000000
                            and ti_bonus_test.amount(:'p1t') = 60000055, 'прежние неоплаченные сняты с резерва и снова полные');

-- ---------------------------------------------------------------- 4. Снятый резерв: платёж снова на полную сумму
select ti_bonus_test.new_card(:'u2', :'pl_card', 'X5', interval '0') as card2 \gset
select ti_bonus_test.new_pay(:'u2', :'pl_hotel', 50000000) as pa \gset
select discount_id as da from project.ti_bonus_discount_apply(:'pa') \gset
select ti_bonus_test.ok(ti_bonus_test.amount(:'pa') = 45000000 and ti_bonus_test.balance(:'u2') = 46.05, 'резерв $3.95, к оплате 450 000 сум');
select ti_bonus_test.new_pay(:'u2', :'pl_hotel', 30000000) as pb \gset
select discount_id as db from project.ti_bonus_discount_apply(:'pb') \gset
select ti_bonus_test.ok((select status = 'RELEASED' and returned_usd = 3.95 from project.ti_bonus_discounts where id = :'da')
                            and ti_bonus_test.amount(:'pa') = 50000000 and ti_bonus_test.balance(:'u2') = 47.63,
                        'новый платёж: резерв прежнего снят, прежний снова на 500 000 сум');
select ti_bonus_test.ok(not ti_bonus_test.cb_info(:'pa', 45000000)
                            and not ti_bonus_test.cb_payment(:'pa', 45000000, 'IN_PROGRESS')
                            and not ti_bonus_test.cb_payment(:'pa', 45000000, 'SUCCESS'),
                        'оплатить прежний со скидкой без резерва нельзя: callback-и не принимают сумму');
select ti_bonus_test.ok((select discount_id is null and price_amount = 500000 and pay_amount = 500000 and balance_usd = 47.63
                         from project.ti_bonus_discount_apply(:'pa')), 'повторный apply снятого — без скидки, полная сумма');
select ti_bonus_test.ok(ti_bonus_test.cb_info(:'pa', 50000000)
                            and ti_bonus_test.cb_payment(:'pa', 50000000, 'IN_PROGRESS')
                            and ti_bonus_test.cb_payment(:'pa', 50000000, 'SUCCESS'), 'прежний оплатили на полную сумму');
select ti_bonus_test.ok((select status = 'RELEASED' from project.ti_bonus_discounts where id = :'da')
                            and ti_bonus_test.balance(:'u2') = 47.63
                            and not exists (select 1 from project.ti_bonus_prize_fund_ledger where discount_id = :'da')
                            and (select sum(amount_usd) = 0 and count(*) = 2 from project.ti_bonus_card_ledger where discount_id = :'da'),
                        'полная оплата: скидки не было, с карты ничего не списано, в фонды ничего не ушло');
select ti_bonus_test.ok((project.ti_bonus_sync() ->> 'discounts')::integer = 0, 'ti_bonus_sync полную оплату не трогает');

update project.ti_bonus_discounts set reserved_at = now() - interval '1 hour' where id = :'db';
select ti_bonus_test.ok((project.ti_bonus_sync() ->> 'discounts')::integer = 1, 'ti_bonus_sync снял просроченный резерв');
select ti_bonus_test.ok((select status = 'RELEASED' from project.ti_bonus_discounts where id = :'db')
                            and ti_bonus_test.amount(:'pb') = 30000000 and ti_bonus_test.balance(:'u2') = 50,
                        'резерв старше 30 минут: средства вернулись, платёж снова на 300 000 сум');

-- оплата со скидкой всё же прошла после снятия резерва (сумма ставится принудительно)
update project.realpay_transaction set amount = 27000000, status = 'SUCCESS' where id = :'pb';
select ti_bonus_test.ok((select status = 'CONFIRMED' and shortfall_usd = 0 from project.ti_bonus_discounts where id = :'db')
                            and ti_bonus_test.balance(:'u2') = 47.63, 'поздняя оплата на сумму со скидкой: списано заново');

-- то же через ti_bonus_sync, когда триггер не сработал
select ti_bonus_test.new_pay(:'u2', :'pl_hotel', 30000000) as pb2 \gset
select discount_id as db2 from project.ti_bonus_discount_apply(:'pb2') \gset
select project.ti_bonus_discount_release(:'db2', 'тест');
select ti_bonus_test.ok(ti_bonus_test.amount(:'pb2') = 30000000, 'снятие резерва вернуло полную сумму');
select project.ti_bonus_discount_release(:'db2', 'тест');
select ti_bonus_test.ok(ti_bonus_test.amount(:'pb2') = 30000000 and ti_bonus_test.balance(:'u2') = 47.63, 'повторное снятие ничего не добавило');
alter table project.realpay_transaction disable trigger ti_trg_bonus_payment_status;
update project.realpay_transaction set amount = 27000000, status = 'SUCCESS' where id = :'pb2';
alter table project.realpay_transaction enable trigger ti_trg_bonus_payment_status;
select ti_bonus_test.ok((project.ti_bonus_sync() ->> 'discounts')::integer = 1, 'ti_bonus_sync нашёл позднюю оплату');
select ti_bonus_test.ok((select status = 'CONFIRMED' from project.ti_bonus_discounts where id = :'db2')
                            and ti_bonus_test.balance(:'u2') = 45.26, 'ti_bonus_sync: поздняя оплата со скидкой списана');

-- платёж уже в работе у RealPay: новый платёж его резерв не снимает
select ti_bonus_test.new_pay(:'u2', :'pl_hotel', 10000000) as pc \gset
select discount_id as dc from project.ti_bonus_discount_apply(:'pc') \gset
select ti_bonus_test.ok(ti_bonus_test.cb_payment(:'pc', 9000000, 'IN_PROGRESS'), 'RealPay начал списание 90 000 сум');
select ti_bonus_test.new_pay(:'u2', :'pl_hotel', 10000000) as pd \gset
select discount_id as dd from project.ti_bonus_discount_apply(:'pd') \gset
update project.ti_bonus_discounts set reserved_at = now() - interval '1 hour' where id = :'dc';
select project.ti_bonus_sync() as s1 \gset
select ti_bonus_test.ok((select status = 'RESERVED' from project.ti_bonus_discounts where id = :'dc')
                            and ti_bonus_test.amount(:'pc') = 9000000 and ti_bonus_test.balance(:'u2') = 43.68,
                        'IN_PROGRESS: ни новый платёж, ни ti_bonus_sync резерв не снимают');
select ti_bonus_test.ok(ti_bonus_test.cb_payment(:'pc', 9000000, 'SUCCESS'), 'RealPay списал 90 000 сум');
select ti_bonus_test.ok((select status = 'CONFIRMED' and shortfall_usd = 0 from project.ti_bonus_discounts where id = :'dc'),
                        'и оплата проходит со скидкой');
select ti_bonus_test.ok(ti_bonus_test.cb_payment(:'pd', 9000000, 'ERROR'), 'RealPay отказал');
select ti_bonus_test.ok((select status = 'RELEASED' from project.ti_bonus_discounts where id = :'dd')
                            and ti_bonus_test.amount(:'pd') = 9000000 and ti_bonus_test.balance(:'u2') = 44.47,
                        'отказ: средства вернулись, сумму неудавшегося платежа не меняем');

-- ---------------------------------------------------------------- 5. Предпросмотр скидки
select ti_bonus_test.old_card(:'u3', :'pl_card', 'X2', interval '8 days') as card3 \gset
select ti_bonus_test.old_card(:'u4', :'pl_card', 'X2', interval '100 days') as card4 \gset
select ti_bonus_test.ok(ti_bonus_test.balance(:'u4') = 0, 'у четвёртого карта пустая: всё сгорело');

select ti_bonus_test.ok((select full_amount = 60000000 and discount_amount = 6000000 and amount = 54000000 and discount_percent = 10
                                    and max_discount_usd is null and discount_usd = 4.74 and balance_usd = 40 and reason is null
                                    and place_id = :'pl_hotel'
                         from project.ti_bonus_app_discount(:'u3', :'pl_hotel', '60000000')),
                        'предпросмотр: 600 000 сум → скидка 60 000, к оплате 540 000 (в тийинах)');
select ti_bonus_test.ok((select amount is null and full_amount is null and discount_amount is null and discount_percent = 10 and balance_usd = 40
                                    and reason is null from project.ti_bonus_app_discount(:'u3', :'pl_hotel')),
                        'без суммы — только процент и остаток');
select ti_bonus_test.ok((select discount_percent = 50 and max_discount_usd = 5 and discount_usd = 5 and discount_amount = 6325200 and amount = 193674800
                         from project.ti_bonus_app_discount(:'u3', :'pl_cafe', '200000000')), 'потолок объекта виден в предпросмотре');
select ti_bonus_test.ok((select reason = 'PLACE_NOT_FOUND' and amount = 60000000 and discount_amount = 0
                         from project.ti_bonus_app_discount(:'u3', :'noid', '60000000'))
                            and (select reason = 'PLACE_NOT_FOUND' from project.ti_bonus_app_discount(:'u3', 'abc', '60000000'))
                            and (select reason = 'PLACE_NOT_FOUND' from project.ti_bonus_app_discount(:'u3', null, null)),
                        'нет объекта, не uuid, пусто — PLACE_NOT_FOUND, сумма полная');
select ti_bonus_test.ok((select bool_and(x.reason = 'NO_DISCOUNT' and x.amount = 60000000 and x.discount_percent is null)
                         from (select * from project.ti_bonus_app_discount(:'u3', :'pl_zero', '60000000')
                               union all select * from project.ti_bonus_app_discount(:'u3', :'pl_rej', '60000000')
                               union all select * from project.ti_bonus_app_discount(:'u3', :'pl_off', '60000000')) x),
                        'без скидки, не прошёл модерацию, выключен — NO_DISCOUNT');
select ti_bonus_test.ok((select reason = 'NO_CARD' and discount_percent = 10 from project.ti_bonus_app_discount(:'nobody', :'pl_hotel', '60000000'))
                            and (select reason = 'NO_CARD' from project.ti_bonus_app_discount(null, :'pl_hotel', '60000000')),
                        'карты нет — NO_CARD, процент объекта виден');
select ti_bonus_test.ok((select reason = 'NO_BALANCE' and balance_usd = 0 from project.ti_bonus_app_discount(:'u4', :'pl_hotel', '60000000')),
                        'карта пустая — NO_BALANCE');
select ti_bonus_test.ok((select reason = 'BAD_AMOUNT' and amount is null from project.ti_bonus_app_discount(:'u3', :'pl_hotel', '-5'))
                            and (select reason = 'BAD_AMOUNT' from project.ti_bonus_app_discount(:'u3', :'pl_hotel', 'сто')),
                        'сумма не число или не больше нуля — BAD_AMOUNT');
select ti_bonus_test.ok((select reason = 'TOO_SMALL' and amount = 100000 from project.ti_bonus_app_discount(:'u3', :'pl_hotel', '100000')),
                        '1000 сум — TOO_SMALL');
select ti_bonus_test.ok(not exists (select 1 from project.ti_bonus_discounts where user_id = :'u3') and ti_bonus_test.balance(:'u3') = 40,
                        'предпросмотр ничего не зарезервировал');
savepoint no_rate;
delete from project.ti_currency_rates where currency = 'USD';
select ti_bonus_test.ok((select reason = 'NO_RATE' and amount = 60000000 and discount_amount = 0
                         from project.ti_bonus_app_discount(:'u3', :'pl_hotel', '60000000')), 'нет свежего курса — NO_RATE, сумма полная');
rollback to savepoint no_rate;

-- ---------------------------------------------------------------- 6. Применение скидки из приложения
select ti_bonus_test.new_pay(:'u3', :'pl_hotel', 60000000) as q1 \gset
select ti_bonus_test.ok((select bool_and(x.reason = 'PAYMENT_NOT_FOUND' and x.payment_id is null and x.amount is null)
                         from (select * from project.ti_bonus_app_discount_apply(:'u1', :'q1')
                               union all select * from project.ti_bonus_app_discount_apply(:'u3', :'noid')
                               union all select * from project.ti_bonus_app_discount_apply(:'u3', 'abc')
                               union all select * from project.ti_bonus_app_discount_apply(:'u3', null)
                               union all select * from project.ti_bonus_app_discount_apply(null, :'q1')) x)
                            and ti_bonus_test.amount(:'q1') = 60000000,
                        'чужой платёж, нет такого, не uuid, без пользователя — PAYMENT_NOT_FOUND');
select ti_bonus_test.ok((select payment_id = :'q1' and kassa_id = 'TEST-K8-HOTEL' and full_amount = 60000000 and discount_amount = 6000000
                                    and amount = 54000000 and discount_percent = 10 and discount_usd = 4.74 and balance_usd = 35.26 and reason is null
                         from project.ti_bonus_app_discount_apply(:'u3', :'q1')) and ti_bonus_test.amount(:'q1') = 54000000,
                        'свой платёж: скидка применена, к оплате 54 000 000 тийинов — как в предпросмотре');
select ti_bonus_test.ok((select full_amount = 60000000 and discount_amount = 6000000 and amount = 54000000 and discount_usd = 4.74
                                    and discount_percent = 10 and balance_usd = 35.26 and reason is null
                         from project.ti_bonus_app_discount_apply(:'u3', upper(:'q1'))) and ti_bonus_test.amount(:'q1') = 54000000,
                        'повторный вызов — то же самое');
select ti_bonus_test.ok((select balance_usd = 40 and amount = 54000000 and discount_usd = 4.74
                         from project.ti_bonus_app_discount(:'u3', :'pl_hotel', '60000000')),
                        'предпросмотр считает и то, что в резерве: новый платёж его освободит');
select ti_bonus_test.new_pay(:'u3', :'pl_hotel', 70000000) as q2 \gset
select ti_bonus_test.ok((select amount = 63000000 and reason is null from project.ti_bonus_app_discount_apply(:'u3', :'q2')), 'скидка к новому платежу');
select ti_bonus_test.ok((select reason = 'RELEASED' and amount = 60000000 and full_amount = 60000000 and discount_amount = 0
                         from project.ti_bonus_app_discount_apply(:'u3', :'q1')), 'прежний платёж — RELEASED, сумма полная');
select ti_bonus_test.ok(ti_bonus_test.cb_payment(:'q2', 63000000, 'IN_PROGRESS')
                            and (select reason = 'PAYMENT_NOT_NEW' and amount = 63000000 from project.ti_bonus_app_discount_apply(:'u3', :'q2'))
                            and ti_bonus_test.cb_payment(:'q2', 63000000, 'SUCCESS')
                            and (select reason = 'PAYMENT_NOT_NEW' and amount = 63000000 from project.ti_bonus_app_discount_apply(:'u3', :'q2')),
                        'платёж уже в работе или оплачен — PAYMENT_NOT_NEW, сумма как в платеже');
select ti_bonus_test.new_pay(:'u3', :'pl_card', 25300900) as q_card \gset
select project.ti_bonus_card_order(:'q_card', 'X2') as card3b \gset
select ti_bonus_test.ok((select reason = 'CARD_PAYMENT' and amount = 25300900 and discount_amount = 0
                         from project.ti_bonus_app_discount_apply(:'u3', :'q_card')), 'покупка карты — CARD_PAYMENT');
select ti_bonus_test.new_pay(:'nobody', :'pl_hotel', 60000000) as q3 \gset
select ti_bonus_test.new_pay(:'u3', :'pl_zero', 60000000) as q4 \gset
select ti_bonus_test.new_pay(:'u3', :'pl_hotel', 100000) as q5 \gset
select ti_bonus_test.new_pay(:'u4', :'pl_hotel', 60000000) as q6 \gset
select ti_bonus_test.ok((select reason = 'NO_CARD' and amount = 60000000 and full_amount = 60000000 from project.ti_bonus_app_discount_apply(:'nobody', :'q3'))
                            and (select reason = 'NO_DISCOUNT' and amount = 60000000 from project.ti_bonus_app_discount_apply(:'u3', :'q4'))
                            and (select reason = 'TOO_SMALL' and amount = 100000 from project.ti_bonus_app_discount_apply(:'u3', :'q5'))
                            and (select reason = 'NO_BALANCE' and amount = 60000000 from project.ti_bonus_app_discount_apply(:'u4', :'q6')),
                        'скидки нет: NO_CARD, NO_DISCOUNT, TOO_SMALL, NO_BALANCE — сумма полная, платить можно');
-- сбой бонусов не должен мешать оплате
select ti_bonus_test.new_pay(:'u3', :'pl_hotel', 60000000) as q7 \gset
savepoint no_rate;
delete from project.ti_currency_rates where currency = 'USD';
select ti_bonus_test.balance(:'u3') as u3_before \gset
select ti_bonus_test.ok((select reason = 'ERROR' and amount = 60000000 and full_amount = 60000000 and discount_amount = 0
                         from project.ti_bonus_app_discount_apply(:'u3', :'q7')), 'сбой бонусов (нет курса): ERROR, сумма полная');
select ti_bonus_test.ok(ti_bonus_test.amount(:'q7') = 60000000 and ti_bonus_test.balance(:'u3') = :u3_before
                            and not exists (select 1 from project.ti_bonus_discounts where payment_id = :'q7')
                            and exists (select 1 from project.ti_bonus_errors where source = 'discount_apply' and payment_id = :'q7'),
                        'сбой бонусов: ничего не зарезервировано, запись в ti_bonus_errors');
rollback to savepoint no_rate;
select ti_bonus_test.ok((select reason is null and amount = 54000000 from project.ti_bonus_app_discount_apply(:'u3', :'q7')),
                        'курс вернулся — скидка к тому же платежу применяется');

-- ---------------------------------------------------------------- 7. Мои карты
select project.ti_bonus_app_my_cards(:'u3', 'ru') as j \gset
select ti_bonus_test.ok((:'j'::jsonb ->> 'balance_usd')::numeric = 40 - 5.53 - 4.74
                            and (:'j'::jsonb ->> 'reserved_usd')::numeric = 4.74 and jsonb_array_length(:'j'::jsonb -> 'items') = 1,
                        'мои карты: остаток, резерв; неоплаченной (PENDING) карты в списке нет');
select ti_bonus_test.ok((select x ->> 'code' = 'X2' and x ->> 'name' = 'Скидочная карта X2' and x ->> 'status' = 'ACTIVE'
                                    and length(x ->> 'card_number') = 16 and (x ->> 'total_usd')::numeric = 40
                                    and (x ->> 'accrued_usd')::numeric = 40 and (x ->> 'spent_usd')::numeric = 5.53 + 4.74
                                    and (x ->> 'burned_usd')::numeric = 0 and x ->> 'next_accrual_at' is null
                                    and x ->> 'next_accrual_usd' is null and x ->> 'next_burn_at' is not null
                                    and (x ->> 'next_burn_usd')::numeric = 20
                                    and x ->> 'activated_at' = to_char((now() - interval '8 days') at time zone 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS')
                         from (select :'j'::jsonb -> 'items' -> 0 as x) t), 'мои карты: поля карты X2, имя по-русски');
select ti_bonus_test.ok(project.ti_bonus_app_my_cards(:'u3', 'en') -> 'items' -> 0 ->> 'name' = 'X2 discount card'
                            and project.ti_bonus_app_my_cards(:'u3') -> 'items' -> 0 ->> 'name' = 'X2 chegirma kartasi', 'мои карты: язык en и по умолчанию uz');
select ti_bonus_test.ok(project.ti_bonus_app_my_cards(:'nobody') = '{"balance_usd": 0, "reserved_usd": 0, "items": []}'::jsonb
                            and project.ti_bonus_app_my_cards(null) = '{"balance_usd": 0, "reserved_usd": 0, "items": []}'::jsonb,
                        'карт нет — нули и пустой список');
select project.ti_bonus_app_my_cards(:'u4') as j \gset
select ti_bonus_test.ok((select (x ->> 'balance_usd')::numeric = 0 and (x ->> 'burned_usd')::numeric = 40 and x ->> 'next_burn_at' is null
                                    and x ->> 'next_burn_usd' is null from (select :'j'::jsonb -> 'items' -> 0 as x) t), 'мои карты: сгоревшая карта');
-- начисление подошло, cron ещё не прошёл: список догоняет сам
select ti_bonus_test.new_card(:'u5', :'pl_card', 'X5', interval '0') as card5 \gset
update project.ti_bonus_cards set next_accrual_at = now() - interval '1 hour' where id = :'card5';
select project.ti_bonus_app_my_cards(:'u5') as j \gset
select ti_bonus_test.ok((:'j'::jsonb ->> 'balance_usd')::numeric = 100
                            and (:'j'::jsonb -> 'items' -> 0 ->> 'next_accrual_usd')::numeric = 50
                            and (select balance_usd = 100 from project.ti_bonus_cards where id = :'card5'), 'подошедшее начисление догнали при показе: $50 → $100');
-- отозванная карта видна, но в остаток не входит
select ti_bonus_test.new_card(:'u5', :'pl_card', 'X2', interval '0') as card5b \gset
select project.ti_bonus_card_revoke(:'card5b', 'тест');
select project.ti_bonus_app_my_cards(:'u5') as j \gset
select ti_bonus_test.ok((:'j'::jsonb ->> 'balance_usd')::numeric = 100
                            and (select array_agg(x ->> 'status' order by x ->> 'status') = array ['ACTIVE', 'REVOKED']
                                            and bool_and((x ->> 'closed_at' is not null) = (x ->> 'status' = 'REVOKED'))
                                 from jsonb_array_elements(:'j'::jsonb -> 'items') as x), 'отозванная карта в списке, в остаток не входит');

-- ---------------------------------------------------------------- 8. История
select project.ti_bonus_app_card_history(:'u3', null, null, null, 'ru') as j \gset
select ti_bonus_test.ok((:'j'::jsonb ->> 'total')::integer = (select count(*) from project.ti_bonus_card_ledger where user_id = :'u3')
                            and (:'j'::jsonb ->> 'page')::integer = 1 and (:'j'::jsonb ->> 'size')::integer = 20
                            and jsonb_array_length(:'j'::jsonb -> 'items') = (:'j'::jsonb ->> 'total')::integer, 'история: всё по умолчанию, страница 1 по 20');
select ti_bonus_test.ok((select x ->> 'op_type' = 'SPEND' and (x ->> 'amount_usd')::numeric = -4.74 and x ->> 'payment_id' = :'q7'
                                    and x ->> 'place_name' = 'T8 отель' and (x ->> 'price_uzs')::numeric = 600000
                                    and (x ->> 'discount_uzs')::numeric = 60000 and (x ->> 'pay_uzs')::numeric = 540000
                                    and (x ->> 'discount_percent')::integer = 10 and x ->> 'discount_status' = 'RESERVED' and x ->> 'code' = 'X2'
                         from (select :'j'::jsonb -> 'items' -> 0 as x) t), 'история: новая запись первой, суммы в сумах, объект по-русски');
select ti_bonus_test.ok((select x ->> 'op_type' = 'ISSUE' and (x ->> 'amount_usd')::numeric = 20 and x ->> 'payment_id' is null and x ->> 'place_name' is null
                         from (select :'j'::jsonb -> 'items' -> -1 as x) t), 'история: первая запись — ISSUE, без платежа и объекта');
select project.ti_bonus_app_card_history(:'u3', null, '2', '2') as j2 \gset
select ti_bonus_test.ok((:'j2'::jsonb ->> 'page')::integer = 2 and (:'j2'::jsonb ->> 'size')::integer = 2
                            and jsonb_array_length(:'j2'::jsonb -> 'items') = 2
                            and :'j2'::jsonb -> 'items' -> 0 ->> 'id' = :'j'::jsonb -> 'items' -> 2 ->> 'id'
                            and :'j2'::jsonb -> 'items' -> 1 ->> 'id' = :'j'::jsonb -> 'items' -> 3 ->> 'id', 'история: страница 2 по 2 — третья и четвёртая записи');
select ti_bonus_test.ok(jsonb_array_length(project.ti_bonus_app_card_history(:'u3', null, '999999', '100') -> 'items') = 0, 'история: страница за концом — пусто');
select ti_bonus_test.ok((project.ti_bonus_app_card_history(:'u5', :'card5') ->> 'total')::integer = 2
                            and (project.ti_bonus_app_card_history(:'u5', :'card5b') ->> 'total')::integer = 2
                            and (project.ti_bonus_app_card_history(:'u5') ->> 'total')::integer = 4, 'история: по одной карте и по всем');
select ti_bonus_test.ok((select count(*) = 2 and bool_and(x ->> 'card_id' = :'card5')
                         from jsonb_array_elements(project.ti_bonus_app_card_history(:'u5', :'card5') -> 'items') x)
                            and (select count(*) = 4 and bool_and(x ->> 'card_id' in (:'card5', :'card5b'))
                                 from jsonb_array_elements(project.ti_bonus_app_card_history(:'u5') -> 'items') x)
                            and jsonb_array_length(project.ti_bonus_app_card_history(:'u3', :'card5') -> 'items') = 0
                            and jsonb_array_length(project.ti_bonus_app_card_history(:'nobody') -> 'items') = 0,
                        'история: в списке только свои карты и только выбранная');
select ti_bonus_test.ok((project.ti_bonus_app_card_history(:'u3', :'card5') ->> 'total')::integer = 0
                            and (project.ti_bonus_app_card_history(:'u3', 'abc') ->> 'total')::integer = 0
                            and (project.ti_bonus_app_card_history(:'u3', '') ->> 'total')::integer > 0
                            and (project.ti_bonus_app_card_history(:'nobody') ->> 'total')::integer = 0
                            and (project.ti_bonus_app_card_history(null) ->> 'total')::integer = 0, 'история: чужая карта, не uuid, чужой — пусто');

-- ---------------------------------------------------------------- 9. Типы карт
select ti_bonus_test.ok((select count(*) = 3 and bool_and(c.price_uzs = q.pay_amount and c.rate = q.rate and c.rate_date = :'today')
                         from project.ti_bonus_app_card_types() c
                                  cross join lateral project.ti_bonus_card_quote(c.code) q), 'типы карт: цена та же, что у ti_bonus_card_quote');
select ti_bonus_test.ok((select array_agg(c.code || '/' || c.price_usd || '/' || c.total_usd || '/' || c.accrual_days || '/' || c.burn_months order by c.price_usd)
                         from project.ti_bonus_app_card_types('ru') c) = array ['X2/20.00/40.00/7/1', 'X5/50.00/250.00/7/1', 'X10/100.00/1000.00/7/1'],
                        'типы карт: номинал, накопление, 7 дней, 1 месяц');
select ti_bonus_test.ok((select name from project.ti_bonus_app_card_types('ru') where code = 'X5') = 'Скидочная карта X5'
                            and (select name from project.ti_bonus_app_card_types() where code = 'X5') = 'X5 chegirma kartasi', 'типы карт: язык');
savepoint no_rate;
delete from project.ti_currency_rates where currency = 'USD' and rate_date >= :'today'::date - 7;
select ti_bonus_test.ok((select count(*) = 3 and bool_and(c.price_uzs is null and c.rate is null and c.price_usd > 0) from project.ti_bonus_app_card_types() c),
                        'типы карт: курс старше 7 дней — цены в сумах нет, список есть');
rollback to savepoint no_rate;
savepoint off_sale;
update project.ti_bonus_card_types set is_on_sale = false where code = 'X5';
select ti_bonus_test.ok((select count(*) = 2 from project.ti_bonus_app_card_types()), 'типы карт: снятый с продажи не виден');
rollback to savepoint off_sale;

-- ---------------------------------------------------------------- 10. Имена победителей
insert into project.auth_users (user_id, username, full_name, mobile_phone)
values (:'u1', 't8-u1', '  Karimov Aziz ', '998901112233');
insert into project.auth_users (user_id, username) values (:'u2', 't8-u2');
insert into auth.pa_auth_users (id, username, full_name, mobile_phone)
values (:'u2', 't8-u2-pa', 'Aliyev Vali', '998902223344'),
       (:'u3', 't8-u3-pa', 'Olimova Nargiza Sobirovna', '998903334455'),
       (:'u4', 't8-u4-pa', null, ' ');
select ti_bonus_test.ok((select user_name = 'Karimov Aziz' and user_phone = '998901112233' from project.ti_bonus_user_info(:'u1')), 'имя и телефон из auth_users');
select ti_bonus_test.ok((select user_name = 'Aliyev Vali' and user_phone = '998902223344' from project.ti_bonus_user_info(:'u2')),
                        'в auth_users пусто — имя и телефон из pa_auth_users');
select ti_bonus_test.ok((select user_name = 'Olimova Nargiza Sobirovna' and user_phone = '998903334455' from project.ti_bonus_user_info(:'u3')),
                        'в auth_users нет вовсе — из pa_auth_users');
select ti_bonus_test.ok((select user_name = 't8-u4-pa' and user_phone = 't8-u4-pa' from project.ti_bonus_user_info(:'u4')), 'имени нет — логин');
select ti_bonus_test.ok((select user_name is null and user_phone is null from project.ti_bonus_user_info(:'noid'))
                            and (select user_name is null and user_phone is null from project.ti_bonus_user_info(null)), 'пользователя нет — пусто');
savepoint no_auth;
alter table auth.pa_auth_users rename to pa_auth_users_hidden;
select ti_bonus_test.ok((select user_name = 't8-u2' and user_phone = 't8-u2' from project.ti_bonus_user_info(:'u2'))
                            and (select user_name is null from project.ti_bonus_user_info(:'u3')), 'нет таблицы pa_auth_users — без ошибки, по auth_users');
rollback to savepoint no_auth;

-- ---------------------------------------------------------------- 11. Розыгрыши: админка и приложение
-- туристы: U1 и U3, отдельный далёкий период, чтобы не мешали данные 03
insert into project.ti_bonus_admins (user_id, note) values (:'adm', 'тест 08');
insert into project.ti_bonus_prize_fund_ledger (fund, op_type, amount_usd, occurred_at, comment)
values ('TOURIST', 'ADJUST', 100, now(), 'тест 08'), ('OBJECT', 'ADJUST', 100, now(), 'тест 08');
select ti_bonus_test.new_pay(:'u1', :'pl_hotel', 60000000) as w1 \gset
select * from project.ti_bonus_app_discount_apply(:'u1', :'w1') \gset w1_
select ti_bonus_test.ok(ti_bonus_test.cb_payment(:'w1', 54000000, 'SUCCESS'), 'U1 оплатил со скидкой $4.74');
select ti_bonus_test.ok(ti_bonus_test.cb_payment(:'q7', 54000000, 'SUCCESS'), 'U3 оплатил со скидкой $4.74');
select ti_bonus_test.new_pay(:'u3', :'pl_cafe', 20000000) as w3 \gset
select * from project.ti_bonus_app_discount_apply(:'u3', :'w3') \gset w3_
select ti_bonus_test.ok(:w3_discount_usd = 5 and ti_bonus_test.cb_payment(:'w3', :w3_amount, 'SUCCESS'), 'U3 оплатил в кафе со скидкой $5 (потолок)');
update project.ti_bonus_discounts set confirmed_at = '2026-01-10 12:00+05' where payment_id in (:'w1', :'q7');
update project.ti_bonus_discounts set confirmed_at = '2026-01-10 13:00+05' where payment_id = :'w3';
update project.ti_bonus_discounts set confirmed_at = '2026-01-10 11:00+05' where payment_id = :'w1';

select project.ti_bonus_draw_create('TOURIST', '2026-01-10 00:00+05', '2026-01-11 00:00+05', array [3, 2], 'T8 туристы') as dt \gset
select entries_hash as dt_hash from project.ti_bonus_draw_freeze(:'dt') \gset
select count(*) as n from project.ti_bonus_draw_run(:'dt', jsonb_build_object('result', jsonb_build_object('random',
        jsonb_build_object('data', jsonb_build_array(0.9, 0.1), 'userData', jsonb_build_object('draw_id', :'dt', 'entries_hash', :'dt_hash'),
                           'serialNumber', 77), 'signature', 'подпись'))::text) \gset
select ti_bonus_test.ok(:n = 2 and (select array_agg(user_id::text order by round_no) from project.ti_bonus_draw_winners where draw_id = :'dt')
                            = array [:'u3', :'u1'], 'розыгрыш туристов проведён: первое место — U3 (вес $9.74), второе — U1 ($4.74)');
select project.ti_bonus_draw_create('OBJECT', '2026-01-10 00:00+05', '2026-01-11 00:00+05', array [4, 1], 'T8 объекты') as dob \gset
select entries_hash as dob_hash from project.ti_bonus_draw_freeze(:'dob') \gset
select count(*) as n from project.ti_bonus_draw_run(:'dob', jsonb_build_object('result', jsonb_build_object('random',
        jsonb_build_object('data', jsonb_build_array(0.95, 0.5), 'userData', jsonb_build_object('draw_id', :'dob', 'entries_hash', :'dob_hash'))))::text) \gset
select ti_bonus_test.ok(:n = 2 and (select array_agg(place_id::text order by round_no) from project.ti_bonus_draw_winners where draw_id = :'dob')
                            = array [:'pl_cafe', :'pl_hotel'], 'розыгрыш объектов проведён: кафе, потом отель');

select project.ti_bonus_admin_draw(:'adm', :'dt') as j \gset
select ti_bonus_test.ok((select array_agg((x ->> 'user_name') || '/' || (x ->> 'user_phone') order by (x ->> 'round_no')::integer)
                         from jsonb_array_elements(:'j'::jsonb -> 'winners') x)
                            = array ['Olimova Nargiza Sobirovna/998903334455', 'Karimov Aziz/998901112233'],
                        'админка, розыгрыш: имена и телефоны из обоих источников');
select ti_bonus_test.ok((select array_agg(w.user_name || '/' || w.user_phone order by w.place_no)
                         from project.ti_bonus_admin_winners(:'adm', null, 'TOURIST', 1000) w where w.draw_id = :'dt')
                            = array ['Olimova Nargiza Sobirovna/998903334455', 'Karimov Aziz/998901112233'], 'админка, победители: то же');
select ti_bonus_test.ok((select array_agg(w.place_name || '/' || coalesce(w.user_name, '-') order by w.place_no)
                         from project.ti_bonus_admin_winners(:'adm', 'PENDING', 'OBJECT', 1000) w where w.draw_id = :'dob')
                            = array ['T8 кафе/-', 'T8 mehmonxona/-']
                            and (select array_agg(x ->> 'place_name' order by (x ->> 'place_no')::integer)
                                 from jsonb_array_elements(project.ti_bonus_admin_draw(:'adm', :'dob') -> 'winners') x) = array ['T8 кафе', 'T8 mehmonxona'],
                        'админка: name_uz пуст — название по-русски');
select ti_bonus_test.raises(format('select * from project.ti_bonus_admin_winners(%L)', :'nobody'), 'админка: не администратору — ошибка');
select ti_bonus_test.raises(format('select project.ti_bonus_admin_draw(%L, %L)', :'nobody', :'dt'), 'админка: розыгрыш не администратору — ошибка');

select project.ti_bonus_draw_create('TOURIST', '2026-01-12 00:00+05', '2026-01-13 00:00+05', array [1], 'T8 черновик') as d_draft \gset
select project.ti_bonus_draw_create('TOURIST', '2026-01-13 00:00+05', '2026-01-14 00:00+05', array [1], 'T8 отменён') as d_canc \gset
select project.ti_bonus_draw_cancel(:'d_canc', 'тест');
select project.ti_bonus_draw_create('TOURIST', '2026-01-14 00:00+05', '2026-01-15 00:00+05', array [1], 'T8 пустой') as d_empty \gset
select count(*) as n from project.ti_bonus_draw_freeze(:'d_empty') \gset
select count(*) as n from project.ti_bonus_draw_run(:'d_empty', null) \gset

select project.ti_bonus_app_draws(:'u3', null, 'tourist', null, 'true', '1', '100', 'ru') as j \gset
select ti_bonus_test.ok((select count(*) filter (where x ->> 'id' = :'dt') = 1 and count(*) filter (where x ->> 'id' = :'dob') = 0
                                    and count(*) filter (where x ->> 'id' in (:'d_draft', :'d_canc', :'d_empty')) = 0
                         from jsonb_array_elements(:'j'::jsonb -> 'items') x),
                        'приложение: только проведённые с победителями; черновика, отменённого и пустого нет');
select ti_bonus_test.ok((select count(*) filter (where x ->> 'id' = :'d_empty') = 1 and count(*) filter (where x ->> 'id' in (:'d_draft', :'d_canc')) = 0
                         from jsonb_array_elements(project.ti_bonus_app_draws(:'u3', null, null, null, null, null, '100') -> 'items') x),
                        'приложение: без фильтра пустой розыгрыш виден — цепочка хешей без пропусков');
select x as jt from jsonb_array_elements(:'j'::jsonb -> 'items') x where x ->> 'id' = :'dt' \gset
select ti_bonus_test.ok((:'jt'::jsonb ->> 'my_weight_usd')::numeric = 9.74 and (:'jt'::jsonb ->> 'my_prize_usd')::numeric = 3
                            and :'jt'::jsonb ->> 'date_from' = '2026-01-10' and :'jt'::jsonb ->> 'date_to' = '2026-01-10'
                            and (:'jt'::jsonb ->> 'total_weight_usd')::numeric = 14.48 and (:'jt'::jsonb ->> 'entries_count')::integer = 2
                            and (:'jt'::jsonb ->> 'prize_total_usd')::numeric = 5
                            and length(:'jt'::jsonb ->> 'hash') = 64 and :'jt'::jsonb ->> 'entries_hash' = :'dt_hash',
                        'приложение: мой вес $9.74 и выигрыш $3, даты, хеши');
select ti_bonus_test.ok((select array_agg((x ->> 'place_no') || ':' || (x ->> 'name') || ':' || (x ->> 'is_me') order by (x ->> 'place_no')::integer)
                         from jsonb_array_elements(:'jt'::jsonb -> 'winners') x) = array ['1:O*** N***:true', '2:K*** A***:false'],
                        'приложение: имена скрыты, свой выигрыш отмечен');
select ti_bonus_test.ok(position('998903334455' in :'jt') = 0 and position('Olimova' in :'jt') = 0 and position('Karimov' in :'jt') = 0
                            and position(:'u1' in :'jt') = 0 and position(:'u3' in :'jt') = 0,
                        'приложение: ни телефонов, ни полных имён, ни id туристов в ответе нет');
select ti_bonus_test.ok(not (:'jt'::jsonb ? 'random') and not (:'jt'::jsonb ? 'signature'), 'приложение: в списке нет ответа random.org');
select project.ti_bonus_app_draws(:'nobody', :'dt') as j \gset
select ti_bonus_test.ok((:'j'::jsonb ->> 'total')::integer = 1 and :'j'::jsonb -> 'items' -> 0 -> 'random' ->> 'serialNumber' = '77'
                            and :'j'::jsonb -> 'items' -> 0 ->> 'signature' = 'подпись'
                            and :'j'::jsonb -> 'items' -> 0 ->> 'my_weight_usd' is null and :'j'::jsonb -> 'items' -> 0 ->> 'my_prize_usd' is null,
                        'приложение: один розыгрыш — с ответом random.org и подписью; посторонний без веса');
select ti_bonus_test.ok((project.ti_bonus_app_draws(:'u3', :'d_draft') ->> 'total')::integer = 0
                            and (project.ti_bonus_app_draws(:'u3', 'abc') ->> 'total')::integer = 0
                            and (project.ti_bonus_app_draws(:'u3', :'noid') ->> 'total')::integer = 0, 'приложение: черновик, не uuid, нет такого — пусто');
select project.ti_bonus_app_draws(:'owner', :'dob', null, null, null, null, null, 'en') as j \gset
select ti_bonus_test.ok((:'j'::jsonb -> 'items' -> 0 ->> 'my_weight_usd')::numeric = 9.48 and (:'j'::jsonb -> 'items' -> 0 ->> 'my_prize_usd')::numeric = 1
                            and (select array_agg((x ->> 'name') || ':' || (x ->> 'is_me') order by (x ->> 'place_no')::integer)
                                 from jsonb_array_elements(:'j'::jsonb -> 'items' -> 0 -> 'winners') x) = array ['T8 кафе:false', 'T8 hotel:true'],
                        'приложение: владелец видит вес и приз своего объекта, название на его языке');
select project.ti_bonus_app_draws(:'u3', null, 'OBJECT', 'PERIOD', null, '1', '1') as j \gset
select ti_bonus_test.ok((:'j'::jsonb ->> 'size')::integer = 1 and jsonb_array_length(:'j'::jsonb -> 'items') = 1
                            and :'j'::jsonb -> 'items' -> 0 ->> 'audience' = 'OBJECT'
                            and (project.ti_bonus_app_draws(:'u3', null, 'OBJECT', 'DAILY', 'true') ->> 'total')::integer = 0,
                        'приложение: фильтры по аудитории и виду, размер страницы');

-- ---------------------------------------------------------------- 12. Итоговая сверка
select ti_bonus_test.ok(not exists (select 1 from project.ti_bonus_card_mismatches), 'итог: кеш остатков совпадает с журналом');
select ti_bonus_test.ok(not exists (select 1
                                    from project.ti_bonus_discounts d
                                             join project.realpay_transaction rt on rt.id = d.payment_id
                                    where d.status in ('RESERVED', 'CONFIRMED')
                                      and d.user_id in (:'u1', :'u2', :'u3', :'u4', :'u5')
                                      and project.ti_bonus_to_sum(rt.amount) <> d.pay_amount),
                        'итог: у каждой действующей скидки сумма платежа = к оплате');
select ti_bonus_test.ok(not exists (select 1
                                    from project.ti_bonus_discounts d
                                             join project.realpay_transaction rt on rt.id = d.payment_id
                                    where d.status = 'RELEASED'
                                      and d.user_id in (:'u1', :'u2', :'u3', :'u4', :'u5')
                                      and rt.status = 'NEW'
                                      and project.ti_bonus_to_sum(rt.amount) <> d.price_amount),
                        'итог: неоплаченные платежи без резерва — на полную сумму');
select ti_bonus_test.ok((select bool_and(hash_ok and chain_ok and entries_ok) from project.ti_bonus_draw_chain_check()), 'итог: цепочка розыгрышей цела');

rollback;

\echo '=== ВСЕ ПРОВЕРКИ 08 ПРОЙДЕНЫ ==='
