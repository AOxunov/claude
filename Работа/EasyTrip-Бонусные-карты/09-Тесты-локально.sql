-- =====================================================================================
-- Тесты миграции 09. ТОЛЬКО ДЛЯ ЛОКАЛЬНОЙ КОПИИ с 01, 07, 08 и 09 (данные 03 не нужны, но не мешают).
-- Всё в одной транзакции и в конце откатывается: база остаётся как была.
-- Запуск (под суперпользователем): psql -v ON_ERROR_STOP=1 -d microservice -f 09-Тесты-локально.sql
-- Первая неудачная проверка останавливает скрипт. Курс в тестах: 12 650,43 сума за $1.
-- Действие и проверка его итога — разными операторами: подзапрос в том же операторе изменений не видит.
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

create or replace function ti_bonus_test.st(p_payment uuid) returns varchar
    language sql as
$$
select status
from project.realpay_transaction
where id = p_payment
$$;

create or replace function ti_bonus_test.card_st(p_payment uuid) returns varchar
    language sql as
$$
select status
from project.ti_bonus_cards
where payment_id = p_payment
$$;

-- купить и оплатить карту целиком через функции callback-ов; возвращает id платежа
create or replace function ti_bonus_test.paid_card(p_user uuid, p_code varchar) returns uuid
    language plpgsql as
$$
declare
    b record;
begin
    select * into b from project.ti_bonus_app_card_buy(p_user, p_code);
    if b.reason is not null then
        raise exception 'paid_card: %', b.reason;
    end if;
    perform project.ti_bonus_rp_payment('T9-' || b.payment_id, '2026-12-02 10:00:00', b.kassa_id, b.amount::text, 'IN_PROGRESS',
                                        null, 'PAYMENT', b.payment_id::text);
    perform project.ti_bonus_rp_payment('T9-' || b.payment_id, '2026-12-02 10:00:05', b.kassa_id, b.amount::text, 'SUCCESS',
                                        null, 'PAYMENT', b.payment_id::text);
    return b.payment_id;
end;
$$;

create schema if not exists auth;
create table if not exists auth.pa_auth_users
(
    id           uuid primary key,
    username     varchar(255),
    full_name    varchar(255),
    mobile_phone varchar(255),
    state        smallint default 1
);

\set u1 '00000000-0000-4000-8000-000000000901'
\set u2 '00000000-0000-4000-8000-000000000902'
\set u3 '00000000-0000-4000-8000-000000000903'
\set u4 '00000000-0000-4000-8000-000000000904'
\set owner '00000000-0000-4000-8000-000000000908'
\set noid '00000000-0000-4000-8000-0000000009ff'
\set rs_owner '00000000-0000-4000-8000-000000000909'

insert into auth.pa_auth_users (id, username, full_name, mobile_phone)
values (:'u1', 't9-u1', 'Karimov Aziz', '+998 (90) 111-22-33'),
       (:'u2', 't9-u2', 'Aliyev Vali', '998902223344');

insert into project.places (place_type, name_uz, name_ru, card_discount_percentage, state, moderator_status, user_id)
values ('HOTEL', 'T9 mehmonxona', 'T9 отель', 10, 1, 'ACCEPTED', :'owner')
returning id as pl_hotel \gset
insert into project.merchant (place_id, kassa_id, state, name, tin_or_pinfl)
values (:'pl_hotel', 'TEST-K9-HOTEL', 1, 'hotel', 123456789);
-- объект и мерчант Realsoft — как на сервере: FINANCE, без скидки, на модерации, без владельца
insert into project.places (place_type, name_uz, card_discount_percentage, state, moderator_status, user_id)
values ('FINANCE', 'T9 REALSOFT', 0, 1, 'CREATED', null)
returning id as tp \gset
insert into project.merchant (place_id, kassa_id, state, name, brand_name, tin_or_pinfl, spic, package_code, vat_percent)
values (:'tp', 'TEST-K9-REALSOFT', 1, 'Realsoft', 'Realsoft', 301234567, '12345678901234567', '7654321', 12);

select (now() at time zone 'Asia/Tashkent')::date as today \gset
insert into project.ti_currency_rates (currency, rate_date, rate, source)
values ('USD', :'today', 12650.43, 'TEST')
on conflict (currency, rate_date) do update set rate = excluded.rate;

-- ---------------------------------------------------------------- 1. Что создала миграция
select ti_bonus_test.ok(project.ti_bonus_setting('card_kassa_id') = '47517466-bed7-4911-8226-3136f47e6b24'
                            and not exists (select 1 from project.ti_bonus_settings where code = 'card_place_id')
                            and not exists (select 1 from project.places where id = '16eeeeb6-fbdb-4eb3-ba7e-494c287c2feb'),
                        'настройка: касса Realsoft вписана; отдельного объекта и настройки объекта нет');
update project.ti_bonus_settings set value = null where code = 'card_kassa_id';
select ti_bonus_test.ok((select reason = 'NO_KASSA' and payment_id is null and code = 'X2'
                         from project.ti_bonus_app_card_buy(:'u1', 'x2')), 'касса не вписана — NO_KASSA, ничего не создано');
update project.ti_bonus_settings set value = 'TEST-K9-NONE' where code = 'card_kassa_id';
select ti_bonus_test.ok((select reason = 'NO_KASSA' from project.ti_bonus_app_card_buy(:'u1', 'X2')), 'кассы нет в merchant — NO_KASSA');
update project.ti_bonus_settings set value = 'TEST-K9-REALSOFT' where code = 'card_kassa_id';
select ti_bonus_test.ok((select reason = 'NO_OWNER' and payment_id is null and code = 'X2'
                         from project.ti_bonus_app_card_buy(:'u1', 'X2')), 'у объекта кассы нет владельца — NO_OWNER, ничего не создано');
select ti_bonus_test.ok(not exists (select 1 from project.ti_bonus_cards where user_id = :'u1')
                            and not exists (select 1 from project.realpay_transaction where user_id = :'u1'),
                        'без кассы и без владельца заказов и платежей нет');

update project.places set user_id = :'rs_owner' where id = :'tp';

-- ---------------------------------------------------------------- 2. Разбор времени
select ti_bonus_test.ok(project.ti_bonus_try_timestamp('2026-12-02 10:00:00') = timestamp '2026-12-02 10:00:00'
                            and project.ti_bonus_try_timestamp('2026-12-02T10:00') = timestamp '2026-12-02 10:00'
                            and project.ti_bonus_try_timestamp(' 2026-12-02 10:00:00.5 ') = timestamp '2026-12-02 10:00:00.5',
                        'время RealPay: с секундами, без, с долями и T');
select ti_bonus_test.ok(project.ti_bonus_try_timestamp('now') is null and project.ti_bonus_try_timestamp('2026-13-01 00:00:00') is null
                            and project.ti_bonus_try_timestamp('02.12.2026 10:00') is null and project.ti_bonus_try_timestamp('') is null
                            and project.ti_bonus_try_timestamp(null) is null, 'время: now, 13-й месяц, другой вид, пусто — null');

-- ---------------------------------------------------------------- 3. Покупка карты
select ti_bonus_test.ok((select reason = 'NO_USER' from project.ti_bonus_app_card_buy(null, 'X2')), 'без пользователя — NO_USER');
select ti_bonus_test.ok((select bool_and(x.reason = 'BAD_TYPE' and x.payment_id is null)
                         from (select * from project.ti_bonus_app_card_buy(:'u1', 'X7')
                               union all select * from project.ti_bonus_app_card_buy(:'u1', '')
                               union all select * from project.ti_bonus_app_card_buy(:'u1', null)) x), 'нет такой карты — BAD_TYPE');
savepoint s1;
update project.ti_bonus_card_types set is_on_sale = false where code = 'X5';
select ti_bonus_test.ok((select reason = 'BAD_TYPE' from project.ti_bonus_app_card_buy(:'u1', 'X5')), 'снятая с продажи — BAD_TYPE');
rollback to savepoint s1;
savepoint s1;
delete from project.ti_currency_rates where currency = 'USD';
select ti_bonus_test.ok((select reason = 'NO_RATE' and payment_id is null from project.ti_bonus_app_card_buy(:'u1', 'X2')), 'нет свежего курса — NO_RATE');
rollback to savepoint s1;
savepoint s1;
update project.merchant set state = 0 where kassa_id = 'TEST-K9-REALSOFT';
select ti_bonus_test.ok((select reason = 'NO_KASSA' from project.ti_bonus_app_card_buy(:'u1', 'X2')), 'касса выключена — NO_KASSA');
rollback to savepoint s1;
savepoint s1;
update project.merchant set place_id = null where kassa_id = 'TEST-K9-REALSOFT';
select ti_bonus_test.ok((select reason = 'NO_KASSA' from project.ti_bonus_app_card_buy(:'u1', 'X2')), 'строка кассы без объекта — NO_KASSA');
rollback to savepoint s1;

select * from project.ti_bonus_app_card_buy(:'u1', ' x2 ', :'u2') \gset b1_
select ti_bonus_test.ok(:'b1_kassa_id' = 'TEST-K9-REALSOFT' and :b1_amount = 25300900 and :'b1_code' = 'X2'
                            and :b1_price_usd = 20 and :b1_price_uzs = 253009 and :b1_rate = 12650.43 and :'b1_rate_date' = :'today',
                        'покупка X2: 25 300 900 тийинов = 253 009 сум, касса Realsoft');
select ti_bonus_test.ok((select t.user_id = :'u1' and t.place_id = :'tp' and t.status = 'NEW' and t.amount = 25300900 and t.state = 1
                                    and t.merchant_id = (select m.id from project.merchant m where m.kassa_id = 'TEST-K9-REALSOFT')
                         from project.realpay_transaction t where t.id = :'b1_payment_id'), 'платёж: пользователь, объект и мерчант кассы Realsoft');
select ti_bonus_test.ok((select c.id = :'b1_card_id' and c.status = 'PENDING' and c.referrer_user_id = :'u2' and c.pay_amount = 253009
                         from project.ti_bonus_cards c where c.payment_id = :'b1_payment_id'), 'карта PENDING, кто привёл — сохранён');
select ti_bonus_test.ok((select payment_id = :'b1_payment_id' and card_id = :'b1_card_id' and amount = 25300900 and reason is null
                         from project.ti_bonus_app_card_buy(:'u1', 'X2')), 'повторное нажатие — тот же заказ');
select ti_bonus_test.ok((select count(*) = 1 from project.ti_bonus_cards where user_id = :'u1'), 'второй заказ не создан');
select ti_bonus_test.ok((select payment_id <> :'b1_payment_id' and amount = 63252200 from project.ti_bonus_app_card_buy(:'u1', 'X5')),
                        'другой тип — новый заказ: X5 за 63 252 200 тийинов');
select card_id as self_card from project.ti_bonus_app_card_buy(:'u3', 'X2', :'u3') \gset
select ti_bonus_test.ok((select c.referrer_user_id is null from project.ti_bonus_cards c where c.id = :'self_card'), 'сам себя привести не может');
update project.ti_bonus_cards set created_at = now() - interval '26 minutes' where id = :'b1_card_id';
select ti_bonus_test.ok((select payment_id <> :'b1_payment_id' from project.ti_bonus_app_card_buy(:'u1', 'X2')),
                        'заказу больше 25 минут — новый заказ');
update project.ti_bonus_cards set created_at = now() where id = :'b1_card_id';

-- ---------------------------------------------------------------- 4. callback info
select ti_bonus_test.new_pay(:'u1', :'pl_hotel', 60000000) as p_obj \gset
select ti_bonus_test.ok(project.ti_bonus_rp_info(:'noid', 'TEST-K9-REALSOFT', '25300900') ->> 'response_code' = '-1'
                            and project.ti_bonus_rp_info('abc', 'TEST-K9-REALSOFT', '25300900') ->> 'response_code' = '-1'
                            and project.ti_bonus_rp_info(null, null, null) ->> 'response_code' = '-1',
                        'info: нет такого платежа, не uuid, пусто — −1');
select ti_bonus_test.ok(project.ti_bonus_rp_info(:'b1_payment_id', 'TEST-K9-HOTEL', '25300900') = '{"response_code": -1, "response_message": "To''lov topilmadi"}'::jsonb,
                        'info: чужая касса — −1, причину не раскрываем');
select ti_bonus_test.ok(project.ti_bonus_rp_info(:'p_obj', 'TEST-K9-HOTEL', '60000000') ->> 'response_code' = '-1',
                        'info: оплата объекту (не карта) — −1');
select ti_bonus_test.ok(project.ti_bonus_rp_info(:'b1_payment_id', 'TEST-K9-REALSOFT', '253009') ->> 'response_code' = '-3'
                            and project.ti_bonus_rp_info(:'b1_payment_id', 'TEST-K9-REALSOFT', '25300901') ->> 'response_code' = '-3'
                            and project.ti_bonus_rp_info(:'b1_payment_id', 'TEST-K9-REALSOFT', 'abc') ->> 'response_code' = '-3',
                        'info: сумма в сумах, на тийин больше, мусор — −3');
select project.ti_bonus_rp_info(:'b1_payment_id', ' TEST-K9-REALSOFT ', '25300900.00') as j \gset
select ti_bonus_test.ok(:'j'::jsonb ->> 'response_code' = '0' and :'j'::jsonb ->> 'response_message' = 'Success'
                            and :'j'::jsonb -> 'additional' = '{"product_name": "Easy-trip: X2 chegirma kartasi"}'::jsonb,
                        'info: заказ X2 можно оплатить, в additional только product_name');
select ti_bonus_test.ok((select x ->> 'name' = 'Easy-trip X2 chegirma kartasi' and x ->> 'spic' = '12345678901234567'
                                    and x ->> 'package_code' = '7654321' and (x ->> 'good_price')::numeric = 25300900
                                    and (x ->> 'price')::numeric = 25300900 and (x ->> 'vat_percent')::numeric = 12
                                    and (x ->> 'vat')::numeric = 2710811 and (x ->> 'amount')::numeric = 1
                                    and (x ->> 'discount')::numeric = 0 and x -> 'commission_info' = '{"tin": "301234567", "pinfl": ""}'::jsonb
                         from (select :'j'::jsonb -> 'ofd' -> 'items' -> 0 as x) t),
                        'info: позиция чека — ИКПУ, упаковка и НДС 12 % из мерчанта (2 710 811 из 25 300 900), ИНН');
select ti_bonus_test.ok(:'j'::jsonb -> 'ofd' -> 'extra_info' ->> 'phone_number' = '998901112233', 'info: телефон покупателя для кешбэка');
savepoint s1;
update project.merchant set spic = null, package_code = ' ', vat_percent = null, tin_or_pinfl = 12345678901234 where kassa_id = 'TEST-K9-REALSOFT';
select ti_bonus_test.ok((select x ->> 'spic' = '10899002001000000' and x ->> 'package_code' = '1165336' and (x ->> 'vat')::numeric = 0
                                    and (x ->> 'vat_percent')::numeric = 0 and x -> 'commission_info' = '{"tin": "", "pinfl": "12345678901234"}'::jsonb
                         from (select project.ti_bonus_rp_info(:'b1_payment_id', 'TEST-K9-REALSOFT', '25300900') -> 'ofd' -> 'items' -> 0 as x) t),
                        'info: у мерчанта нет кодов — как у боевого callback-а; ПИНФЛ — в pinfl');
rollback to savepoint s1;
select * from project.ti_bonus_app_card_buy(:'u3', 'X2') \gset b3_
select ti_bonus_test.ok(project.ti_bonus_rp_info(:'b3_payment_id', 'TEST-K9-REALSOFT', '25300900') -> 'ofd' -> 'extra_info' is null,
                        'info: нет телефона — без extra_info');
update project.ti_bonus_cards set created_at = now() - interval '2 days' where id = :'b3_card_id';
select ti_bonus_test.ok(project.ti_bonus_rp_info(:'b3_payment_id', 'TEST-K9-REALSOFT', '25300900') ->> 'response_code' = '-4',
                        'info: заказу больше суток — −4');

-- ---------------------------------------------------------------- 5. callback payment
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T9-A', '2026-12-02 10:00:00', 'TEST-K9-REALSOFT', '253009', 'IN_PROGRESS', null, 'PAYMENT', :'b1_payment_id') ->> 'response_code' = '-2'
                            and project.ti_bonus_rp_payment('T9-A', '2026-12-02 10:00:00', 'TEST-K9-HOTEL', '25300900', 'IN_PROGRESS', null, 'PAYMENT', :'b1_payment_id') ->> 'response_code' = '-2'
                            and project.ti_bonus_rp_payment('T9-A', '2026-12-02 10:00:00', 'TEST-K9-REALSOFT', '25300900', 'IN_PROGRESS', null, 'PAYMENT', :'noid') ->> 'response_code' = '-1'
                            and project.ti_bonus_rp_payment('', '2026-12-02 10:00:00', 'TEST-K9-REALSOFT', '25300900', 'IN_PROGRESS', null, 'PAYMENT', :'b1_payment_id') ->> 'response_code' = '-2'
                            and project.ti_bonus_rp_payment('T9-A', '2026-12-02 10:00:00', 'TEST-K9-REALSOFT', '25300900', 'PAID', null, 'PAYMENT', :'b1_payment_id') ->> 'response_code' = '-2',
                        'payment: сумма в сумах, чужая касса, нет платежа, пустая транзакция, неизвестный статус — отказ');
select ti_bonus_test.ok(ti_bonus_test.st(:'b1_payment_id') = 'NEW' and ti_bonus_test.card_st(:'b1_payment_id') = 'PENDING',
                        'после отказов платёж и карта не тронуты');
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T9-OBJ', '2026-12-02 10:00:00', 'TEST-K9-HOTEL', '60000000', 'SUCCESS', null, 'PAYMENT', :'p_obj') ->> 'response_code' = '-1',
                        'payment: оплату объекту этот callback не видит');
select ti_bonus_test.ok(ti_bonus_test.st(:'p_obj') = 'NEW', 'оплата объекту не тронута');
select project.ti_bonus_rp_payment('T9-A', '2026-12-02 10:00:00', 'TEST-K9-REALSOFT', '25300900', 'in_progress', 'jarayonda', 'PAYMENT', :'b1_payment_id') as j \gset
select ti_bonus_test.ok(:'j'::jsonb ->> 'response_code' = '0' and :'j'::jsonb ->> 'status' = 'IN_PROGRESS'
                            and :'j'::jsonb ->> 'transaction_id' = 'T9-A' and :'j'::jsonb ->> 'external_id' = :'b1_payment_id'
                            and (:'j'::jsonb ->> 'amount')::numeric = 25300900 and :'j'::jsonb -> 'additional' ->> 'payment_status' = 'IN_PROGRESS',
                        'payment IN_PROGRESS: ответ как у боевого callback-а');
select ti_bonus_test.ok((select status = 'IN_PROGRESS' and transaction_id = 'T9-A' and rp_time = timestamp '2026-12-02 10:00:00'
                                    and payment_type = 'PAYMENT' and description = 'jarayonda'
                         from project.realpay_transaction where id = :'b1_payment_id') and ti_bonus_test.card_st(:'b1_payment_id') = 'PENDING',
                        'IN_PROGRESS записан, карта ещё ждёт');
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T9-B', '2026-12-02 10:00:01', 'TEST-K9-REALSOFT', '25300900', 'SUCCESS', null, 'PAYMENT', :'b1_payment_id') ->> 'response_code' = '-2',
                        'payment: другая транзакция RealPay — −2');
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T9-A', 'вчера', 'TEST-K9-REALSOFT', '25300900', 'SUCCESS', 'muvaffaqiyatli', 'PAYMENT', :'b1_payment_id') ->> 'status' = 'SUCCESS',
                        'payment SUCCESS: время мусором — не мешает');
select ti_bonus_test.ok((select status = 'ACTIVE' and balance_usd = 20 and length(card_number) = 16
                         from project.ti_bonus_cards where payment_id = :'b1_payment_id')
                            and (select rp_time = timestamp '2026-12-02 10:00:00' from project.realpay_transaction where id = :'b1_payment_id'),
                        'оплата прошла — карта активна, $20; время RealPay осталось прежним');
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T9-A', '2026-12-02 10:00:00', 'TEST-K9-REALSOFT', '25300900', 'IN_PROGRESS', null, 'PAYMENT', :'b1_payment_id') ->> 'status' = 'SUCCESS'
                            and project.ti_bonus_rp_payment('T9-A', '2026-12-02 10:00:00', 'TEST-K9-REALSOFT', '25300900', 'SUCCESS', null, 'PAYMENT', :'b1_payment_id') ->> 'response_code' = '0',
                        'payment: опоздавший IN_PROGRESS и повтор SUCCESS — сохранённый статус');
select ti_bonus_test.ok(project.ti_bonus_rp_info(:'b1_payment_id', 'TEST-K9-REALSOFT', '25300900') ->> 'response_code' = '-2',
                        'info оплаченного — −2');
-- отказ банка: заказ отменён
select * from project.ti_bonus_app_card_buy(:'u2', 'X2') \gset b2_
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T9-E', null, 'TEST-K9-REALSOFT', '25300900', 'ERROR', 'rad etildi', 'PAYMENT', :'b2_payment_id') ->> 'status' = 'ERROR',
                        'payment ERROR сразу из NEW');
select ti_bonus_test.ok(ti_bonus_test.card_st(:'b2_payment_id') = 'CANCELLED', 'отказ — заказ карты отменён');

-- ---------------------------------------------------------------- 6. callback check-status
select ti_bonus_test.ok((select j ->> 'status' = 'SUCCESS' and (j ->> 'amount')::numeric = 25300900 and j ->> 'external_id' = :'b1_payment_id'
                                    and j ->> 'response_code' = '0'
                         from (select project.ti_bonus_rp_check_status(' T9-A ') as j) x), 'check-status: SUCCESS и сумма');
select ti_bonus_test.ok(project.ti_bonus_rp_check_status('T9-NONE') = '{"response_code": -99999, "response_message": "Tranzaksiya topilmadi"}'::jsonb
                            and project.ti_bonus_rp_check_status(null) ->> 'response_code' = '-99999', 'check-status: нет такой — строго −99999');
update project.realpay_transaction set transaction_id = 'T9-OBJ-TX', status = 'SUCCESS', rp_time = timestamp '2026-12-02 10:00:00' where id = :'p_obj';
select ti_bonus_test.ok(project.ti_bonus_rp_check_status('T9-OBJ-TX') ->> 'response_code' = '-99999', 'check-status: оплату объекту не видит');

-- ---------------------------------------------------------------- 7. callback cancel
select ti_bonus_test.ok(project.ti_bonus_rp_cancel('T9-NONE') ->> 'response_code' = '-1'
                            and project.ti_bonus_rp_cancel('T9-OBJ-TX') ->> 'response_code' = '-1', 'cancel: нет такой или оплата объекту — −1');
select ti_bonus_test.ok(ti_bonus_test.st(:'p_obj') = 'SUCCESS', 'оплата объекту не отменена');
select ti_bonus_test.paid_card(:'u4', 'X2') as p4 \gset
select project.ti_bonus_rp_cancel('T9-' || :'p4') as j \gset
select ti_bonus_test.ok(:'j'::jsonb ->> 'response_code' = '0' and :'j'::jsonb ->> 'status' = 'CANCELLED' and :'j'::jsonb ->> 'external_id' = :'p4',
                        'cancel неиспользованной карты — CANCELLED');
select ti_bonus_test.ok(ti_bonus_test.card_st(:'p4') = 'REVOKED' and (select balance_usd = 0 from project.ti_bonus_cards where payment_id = :'p4'),
                        'карта отозвана, остаток списан');
select ti_bonus_test.ok(project.ti_bonus_rp_cancel('T9-' || :'p4') ->> 'status' = 'CANCELLED', 'повторная отмена — тот же успех');
-- скидкой уже пользовались
select ti_bonus_test.new_pay(:'u1', :'pl_hotel', 10000000) as p_use \gset
select ti_bonus_test.ok((select discount_amount = 1000000 and amount = 9000000
                         from project.ti_bonus_app_discount_apply(:'u1', :'p_use')), 'U1 платит в отеле со скидкой 10 %');
select ti_bonus_test.ok(project.ti_bonus_rp_cancel('T9-A') ->> 'response_code' = '-3', 'cancel, когда скидка в резерве — −3');
update project.realpay_transaction set status = 'SUCCESS' where id = :'p_use';
select ti_bonus_test.ok(project.ti_bonus_rp_cancel('T9-A') = '{"response_code": -3, "response_message": "Karta mablag''idan foydalanilgan, to''lovni bekor qilib bo''lmaydi"}'::jsonb,
                        'cancel, когда скидкой воспользовались — −3');
select ti_bonus_test.ok(ti_bonus_test.st(:'b1_payment_id') = 'SUCCESS' and ti_bonus_test.card_st(:'b1_payment_id') = 'ACTIVE',
                        'платёж и карта остались');
select * from project.ti_bonus_app_card_buy(:'u4', 'X2') \gset b5_
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T9-P5', null, 'TEST-K9-REALSOFT', '25300900', 'IN_PROGRESS', null, 'PAYMENT', :'b5_payment_id') ->> 'status' = 'IN_PROGRESS',
                        'ещё одна покупка в работе у RealPay');
select ti_bonus_test.ok(project.ti_bonus_rp_cancel('T9-P5') ->> 'response_code' = '-2', 'cancel не SUCCESS — −2');
-- сгорание: оплачено, не тратили, но средства уже сгорали
select ti_bonus_test.paid_card(:'u2', 'X2') as p6 \gset
update project.ti_bonus_cards
set activated_at = now() - interval '45 days', fully_accrued_at = now() - interval '38 days', accrued_usd = 40, balance_usd = 40,
    next_accrual_at = null, next_burn_at = now() - interval '8 days'
where payment_id = :'p6';
insert into project.ti_bonus_card_ledger (card_id, user_id, op_type, amount_usd, balance_after_usd, occurred_at)
select id, user_id, 'ACCRUAL', 20, 40, now() - interval '38 days' from project.ti_bonus_cards where payment_id = :'p6';
select count(*) as n from project.ti_bonus_user_cards(:'u2') \gset
select ti_bonus_test.ok((select count(*) = 1 from project.ti_bonus_card_ledger l join project.ti_bonus_cards c on c.id = l.card_id
                         where c.payment_id = :'p6' and l.op_type = 'BURN'), 'у карты было сгорание');
select ti_bonus_test.ok(project.ti_bonus_rp_cancel('T9-' || :'p6') ->> 'response_code' = '-3', 'cancel после сгорания — −3');

-- ---------------------------------------------------------------- 8. callback reconciliation
select project.ti_bonus_rp_reconciliation('2026-12-02 00:00:00', '2026-12-02 23:59:59') as j \gset
select ti_bonus_test.ok(:'j'::jsonb ->> 'response_code' = '0'
                            and (select count(*) filter (where x ->> 'transaction_id' = 'T9-A' and x ->> 'status' = 'SUCCESS' and (x ->> 'amount')::numeric = 25300900) = 1
                                            and count(*) filter (where x ->> 'transaction_id' = 'T9-OBJ-TX') = 0
                                            and count(*) filter (where x ->> 'transaction_id' = 'T9-' || :'p4' and x ->> 'status' = 'CANCELLED') = 1
                                 from jsonb_array_elements(:'j'::jsonb -> 'transactions') x), 'reconciliation: платежи за карты есть, оплаты объекту нет');
select ti_bonus_test.ok(project.ti_bonus_rp_reconciliation('2020-01-01 00:00:00', '2020-01-02 00:00:00') = '{"transactions": [], "response_code": 0, "response_message": "Success"}'::jsonb,
                        'reconciliation: пустой период — пустой список, код 0');
select ti_bonus_test.ok(project.ti_bonus_rp_reconciliation('2026-12-02', '2026-12-03') ->> 'response_code' = '-1'
                            and project.ti_bonus_rp_reconciliation(null, '2026-12-03 00:00:00') ->> 'response_code' = '-1', 'reconciliation: дата не в том виде — −1');

-- ---------------------------------------------------------------- 9. Владелец в своём объекте
select ti_bonus_test.paid_card(:'owner', 'X2') as p_own_card \gset
select ti_bonus_test.ok((select reason = 'OWN_PLACE' and amount = 60000000 and discount_percent = 10
                         from project.ti_bonus_app_discount(:'owner', :'pl_hotel', '60000000')), 'предпросмотр: свой объект — OWN_PLACE');
select ti_bonus_test.new_pay(:'owner', :'pl_hotel', 60000000) as p_own \gset
select ti_bonus_test.ok((select reason = 'OWN_PLACE' and amount = 60000000 and discount_amount = 0
                         from project.ti_bonus_app_discount_apply(:'owner', :'p_own')), 'оплата в своём объекте: без скидки, OWN_PLACE');
select ti_bonus_test.ok((select discount_id is null from project.ti_bonus_discount_apply(:'p_own')) and ti_bonus_test.st(:'p_own') = 'NEW'
                            and (select amount = 60000000 from project.realpay_transaction where id = :'p_own'), 'скидка не создана, сумма полная');
select * from project.ti_bonus_app_card_buy(:'u3', 'X5') \gset b7_
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T9-P7', null, 'TEST-K9-REALSOFT', :'b7_amount', 'SUCCESS', null, 'PAYMENT', :'b7_payment_id') ->> 'status' = 'SUCCESS',
                        'турист купил X5');
select ti_bonus_test.ok((select reason is null and amount = 54000000 from project.ti_bonus_app_discount(:'u3', :'pl_hotel', '60000000')),
                        'у постороннего туриста скидка в этом объекте есть');

-- ---------------------------------------------------------------- 10. Сбой внутри callback-а
create function ti_bonus_test.boom() returns trigger
    language plpgsql as
$$
begin
    raise exception 'тестовый сбой callback-а';
end;
$$;
select * from project.ti_bonus_app_card_buy(:'u2', 'X10') \gset b8_
create trigger t9_boom before update on project.realpay_transaction
    for each row when (new.transaction_id = 'T9-BOOM')
execute function ti_bonus_test.boom();
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T9-BOOM', null, 'TEST-K9-REALSOFT', :'b8_amount', 'SUCCESS', null, 'PAYMENT', :'b8_payment_id')
                            = '{"response_code": -1, "response_message": "Xatolik yuz berdi"}'::jsonb, 'сбой: ответ −1, а не ошибка HTTP');
drop trigger t9_boom on project.realpay_transaction;
select ti_bonus_test.ok(ti_bonus_test.st(:'b8_payment_id') = 'NEW' and ti_bonus_test.card_st(:'b8_payment_id') = 'PENDING'
                            and exists (select 1 from project.ti_bonus_errors where source = 'rp_payment' and payment_id = :'b8_payment_id'
                                                                                and message = 'тестовый сбой callback-а'),
                        'сбой: платёж и заказ не тронуты, ошибка записана');
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T9-OK8', null, 'TEST-K9-REALSOFT', :'b8_amount', 'SUCCESS', null, 'PAYMENT', :'b8_payment_id') ->> 'status' = 'SUCCESS',
                        'после сбоя та же оплата проходит');
select ti_bonus_test.ok(:b8_amount = 126504300 and ti_bonus_test.card_st(:'b8_payment_id') = 'ACTIVE',
                        'X10 за 126 504 300 тийинов: касса Realsoft должна принимать больше 100 000 000');

-- ---------------------------------------------------------------- 11. Итог
select ti_bonus_test.ok(not exists (select 1 from project.ti_bonus_card_mismatches), 'итог: кеш остатков совпадает с журналом');
select ti_bonus_test.ok((select count(*) = 0 from project.ti_bonus_errors
                         where created_at > now() - interval '1 hour' and message <> 'тестовый сбой callback-а' and source like 'rp\_%'),
                        'итог: других сбоев callback-ов нет');

rollback;

\echo '=== ВСЕ ПРОВЕРКИ 09 ПРОЙДЕНЫ ==='
