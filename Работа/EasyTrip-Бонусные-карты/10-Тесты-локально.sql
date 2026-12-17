-- =====================================================================================
-- Тесты миграции 10. ТОЛЬКО ДЛЯ ЛОКАЛЬНОЙ КОПИИ с 01, 07, 08, 09 и 10 (данные 03 не нужны, но не мешают).
-- Всё в одной транзакции и в конце откатывается: база остаётся как была.
-- Запуск (под суперпользователем): psql -v ON_ERROR_STOP=1 -d microservice -f 10-Тесты-локально.sql
-- Первая неудачная проверка останавливает скрипт. Курс в тестах: 12 650,43 сума за $1 — X2 стоит
-- 25 300 900 тийинов, X5 — 63 252 200, X10 — 126 504 300.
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

-- запрос должен упасть; p_like — каким текстом ошибки
create or replace function ti_bonus_test.raises(p_sql text, p_label text, p_like text default '%') returns void
    language plpgsql as
$$
begin
    begin
        execute p_sql;
    exception
        when others then
            if sqlerrm not like p_like then
                raise exception 'FAIL: % — не та ошибка: %', p_label, sqlerrm;
            end if;
            raise notice 'ok: % (ошибка: %)', p_label, sqlerrm;
            return;
    end;
    raise exception 'FAIL: % — ожидалась ошибка', p_label;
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

-- статусы карт платежа через запятую, по алфавиту
create or replace function ti_bonus_test.cards_st(p_payment uuid) returns text
    language sql as
$$
select string_agg(status, ',' order by status)
from project.ti_bonus_cards
where payment_id = p_payment
$$;

create or replace function ti_bonus_test.buy(p_user uuid, p_items text, p_code text default null, p_quantity text default null,
                                             p_referrer text default null) returns jsonb
    language sql as
$$
select project.ti_bonus_app_cards_buy(p_user, p_items, p_code, p_quantity, p_referrer)
$$;

-- причина отказа; заодно проверяет, что заказа нет: все поля, кроме reason, пустые
create or replace function ti_bonus_test.reason(p_res jsonb) returns text
    language sql as
$$
select case
           when p_res - 'reason' = project.ti_bonus_cards_buy_fail('X') - 'reason' then p_res ->> 'reason'
           else 'НЕ ПУСТО: ' || p_res::text end
$$;

-- оплатить заказ callback-ом payment: IN_PROGRESS, потом SUCCESS
create or replace function ti_bonus_test.pay(p_res jsonb, p_tx text) returns void
    language plpgsql as
$$
begin
    perform project.ti_bonus_rp_payment(p_tx, '2026-12-14 10:00:00', p_res ->> 'kassa_id', p_res ->> 'amount', 'IN_PROGRESS',
                                        null, 'PAYMENT', p_res ->> 'payment_id');
    perform project.ti_bonus_rp_payment(p_tx, '2026-12-14 10:00:05', p_res ->> 'kassa_id', p_res ->> 'amount', 'SUCCESS',
                                        null, 'PAYMENT', p_res ->> 'payment_id');
end;
$$;

-- cancel оплаченного заказа, когда средствами пользовались только у одной карты: по очереди у каждой
-- карты по сгоранию на $1, каждый раз с откатом. true — каждый раз отказ −3.
create or replace function ti_bonus_test.cancel_refused_for_each_card(p_payment uuid, p_tx text) returns boolean
    language plpgsql as
$$
declare
    v_card uuid;
    v_ok   boolean := true;
    v_n    integer := 0;
begin
    for v_card in select c.id from project.ti_bonus_cards c where c.payment_id = p_payment order by c.id
        loop
            v_n := v_n + 1;
            begin
                insert into project.ti_bonus_card_ledger (card_id, user_id, op_type, amount_usd, balance_after_usd, occurred_at)
                select c.id, c.user_id, 'BURN', -1, c.balance_usd - 1, now()
                from project.ti_bonus_cards c
                where c.id = v_card;
                raise exception using errcode = 'P0099', message = coalesce(project.ti_bonus_rp_cancel(p_tx) ->> 'response_code', 'null');
            exception
                when sqlstate 'P0099' then
                    v_ok := v_ok and sqlerrm = '-3';
            end;
        end loop;
    return v_ok and v_n > 1;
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

\set u1 '00000000-0000-4000-8000-000000001001'
\set u2 '00000000-0000-4000-8000-000000001002'
\set u3 '00000000-0000-4000-8000-000000001003'
\set u4 '00000000-0000-4000-8000-000000001004'
\set u5 '00000000-0000-4000-8000-000000001005'
\set u6 '00000000-0000-4000-8000-000000001006'
\set owner '00000000-0000-4000-8000-000000001008'
\set rs_owner '00000000-0000-4000-8000-000000001009'
\set noid '00000000-0000-4000-8000-0000000010ff'

insert into auth.pa_auth_users (id, username, full_name, mobile_phone)
values (:'u1', 't10-u1', 'Karimov Aziz', '+998 (90) 111-22-33');

insert into project.places (place_type, name_uz, name_ru, card_discount_percentage, state, moderator_status, user_id)
values ('HOTEL', 'T10 mehmonxona', 'T10 отель', 10, 1, 'ACCEPTED', :'owner')
returning id as pl_hotel \gset
insert into project.merchant (place_id, kassa_id, state, name, tin_or_pinfl)
values (:'pl_hotel', 'TEST-K10-HOTEL', 1, 'hotel', 123456789);
-- объект и мерчант Realsoft — как на сервере 02.12: FINANCE, без скидки, пока без владельца
insert into project.places (place_type, name_uz, card_discount_percentage, state, moderator_status, user_id)
values ('FINANCE', 'T10 REALSOFT', 0, 1, 'CREATED', null)
returning id as tp \gset
insert into project.merchant (place_id, kassa_id, state, name, brand_name, tin_or_pinfl, spic, package_code, vat_percent)
values (:'tp', 'TEST-K10-REALSOFT', 1, 'Realsoft', 'Realsoft', 301234567, '12345678901234567', '7654321', 12);
update project.ti_bonus_settings set value = 'TEST-K10-REALSOFT' where code = 'card_kassa_id';

select (now() at time zone 'Asia/Tashkent')::date as today \gset
insert into project.ti_currency_rates (currency, rate_date, rate, source)
values ('USD', :'today', 12650.43, 'TEST')
on conflict (currency, rate_date) do update set rate = excluded.rate;

-- ---------------------------------------------------------------- 1. Что создала миграция
select ti_bonus_test.ok(not exists (select 1
                                    from pg_constraint
                                    where conrelid = 'project.ti_bonus_cards'::regclass
                                      and contype = 'u'
                                      and pg_get_constraintdef(oid) like '%payment_id%')
                            and exists (select 1 from pg_indexes where schemaname = 'project' and indexname = 'ti_bonus_cards_payment_idx'),
                        'payment_id карты больше не уникален, индекс есть');
select ti_bonus_test.ok(project.ti_bonus_setting('card_order_max_count') = '10'
                            and project.ti_bonus_setting('card_order_max_amount') = '150000000',
                        'настройки заказа: 10 карт, 150 000 000 тийинов');

-- ---------------------------------------------------------------- 2. Состав заказа
select ti_bonus_test.ok(ti_bonus_test.reason(ti_bonus_test.buy(null, '["X2"]')) = 'NO_USER', 'без пользователя — NO_USER');
select ti_bonus_test.ok((select bool_and(ti_bonus_test.reason(v.b) = 'NO_ITEMS')
                         from (values (ti_bonus_test.buy(:'u1', null)), (ti_bonus_test.buy(:'u1', '')), (ti_bonus_test.buy(:'u1', '[]')),
                                      (ti_bonus_test.buy(:'u1', 'null')), (ti_bonus_test.buy(:'u1', ' ', '  ')),
                                      (ti_bonus_test.buy(:'u1', null, null, '3')),
                                      (ti_bonus_test.buy(:'u1', '[{"code": "X2", "quantity": 0}]')),
                                      (ti_bonus_test.buy(:'u1', '[{"code": "X10", "quantity": 0}, {"code": "X5", "quantity": "0"}, {"code": "X2", "quantity": 0}]')),
                                      (ti_bonus_test.buy(:'u1', '[{"code": "X7", "quantity": 0}]')),
                                      (ti_bonus_test.buy(:'u1', null, 'X2', '0'))) v(b)),
                        'состав пуст: ни items, ни code; [], null, пробелы, одно quantity; у всех строк 0 (и у неизвестного кода), '
                            || 'code с quantity 0 — NO_ITEMS');
select ti_bonus_test.ok((select bool_and(ti_bonus_test.reason(v.b) = 'BAD_ITEMS')
                         from (values (ti_bonus_test.buy(:'u1', 'X2')), (ti_bonus_test.buy(:'u1', '[X2]')),
                                      (ti_bonus_test.buy(:'u1', '{"code": "X2"}')), (ti_bonus_test.buy(:'u1', '"X2"')),
                                      (ti_bonus_test.buy(:'u1', '[2]')), (ti_bonus_test.buy(:'u1', '[null]')),
                                      (ti_bonus_test.buy(:'u1', '[["X2"]]')), (ti_bonus_test.buy(:'u1', '[{"quantity": 2}]')),
                                      (ti_bonus_test.buy(:'u1', '[" "]')), (ti_bonus_test.buy(:'u1', '["X2", {"code": null}]'))) v(b)),
                        'items не JSON, объект, строка, элемент — число, null, массив, без code, пустой код — BAD_ITEMS');
select ti_bonus_test.ok((select bool_and(ti_bonus_test.reason(v.b) = 'BAD_QUANTITY')
                         from (values (ti_bonus_test.buy(:'u1', '[{"code": "X2", "quantity": -1}]')),
                                      (ti_bonus_test.buy(:'u1', '[{"code": "X2", "quantity": 1.5}]')),
                                      (ti_bonus_test.buy(:'u1', '[{"code": "X2", "quantity": "ikki"}]')),
                                      (ti_bonus_test.buy(:'u1', '[{"code": "X2", "quantity": true}]')),
                                      (ti_bonus_test.buy(:'u1', '[{"code": "X2", "quantity": 1234567}]')),
                                      (ti_bonus_test.buy(:'u1', '[{"code": "X2", "quantity": 0}, {"code": "X5", "quantity": -1}]')),
                                      (ti_bonus_test.buy(:'u1', null, 'X2', '-1')), (ti_bonus_test.buy(:'u1', null, 'X2', '2.0')),
                                      (ti_bonus_test.buy(:'u1', null, 'X2', 'abc'))) v(b)),
                        'количество −1, 1.5, текст, true, 7 цифр, −1 рядом с нулём; quantity к code −1, 2.0, abc — BAD_QUANTITY');
select ti_bonus_test.ok((select bool_and(ti_bonus_test.reason(v.b) = 'BAD_TYPE')
                         from (values (ti_bonus_test.buy(:'u1', '["X7"]')),
                                      (ti_bonus_test.buy(:'u1', '["X2", {"code": "X7", "quantity": 1}]')),
                                      (ti_bonus_test.buy(:'u1', '[{"code": 2}]')), (ti_bonus_test.buy(:'u1', null, 'X7', '2'))) v(b)),
                        'неизвестная карта, даже одна из нескольких — BAD_TYPE');
savepoint s1;
update project.ti_bonus_card_types set is_on_sale = false where code = 'X5';
select ti_bonus_test.ok(ti_bonus_test.reason(ti_bonus_test.buy(:'u1', '["X2", "X5"]')) = 'BAD_TYPE', 'снятая с продажи — BAD_TYPE');
rollback to savepoint s1;
select ti_bonus_test.ok(ti_bonus_test.reason(ti_bonus_test.buy(:'u1', null, 'X2', '11')) = 'TOO_MANY'
                            and ti_bonus_test.reason(ti_bonus_test.buy(:'u1', '[{"code": "X2", "quantity": 6}, {"code": "X5", "quantity": 5}]')) = 'TOO_MANY'
                            and ti_bonus_test.reason(ti_bonus_test.buy(:'u1', '[{"code": "X2", "quantity": 10}, "x2"]')) = 'TOO_MANY',
                        'больше 10 карт — TOO_MANY; повторы кода складываются');
select ti_bonus_test.ok(ti_bonus_test.reason(ti_bonus_test.buy(:'u1', null, 'X2', '10')) = 'NO_OWNER'
                            and ti_bonus_test.reason(ti_bonus_test.buy(:'u1', '[{"code": "X2", "quantity": 10}, {"code": "X5", "quantity": 0}, {"code": "X10", "quantity": 0}]')) = 'NO_OWNER',
                        '10 карт — можно, строки с 0 не считаются (дальше: у объекта кассы нет владельца)');
savepoint s1;
update project.ti_bonus_settings set value = '3' where code = 'card_order_max_count';
select ti_bonus_test.ok(ti_bonus_test.reason(ti_bonus_test.buy(:'u1', null, 'X2', '4')) = 'TOO_MANY'
                            and ti_bonus_test.reason(ti_bonus_test.buy(:'u1', null, 'X2', '3')) = 'NO_OWNER', 'предел 3 — четвёртая лишняя');
update project.ti_bonus_settings set value = null where code = 'card_order_max_count';
select ti_bonus_test.ok(ti_bonus_test.reason(ti_bonus_test.buy(:'u1', null, 'X2', '11')) = 'TOO_MANY'
                            and ti_bonus_test.reason(ti_bonus_test.buy(:'u1', null, 'X2', '10')) = 'NO_OWNER', 'настройка пуста — 10');
update project.ti_bonus_settings set value = 'o''n' where code = 'card_order_max_count';
select ti_bonus_test.ok(ti_bonus_test.reason(ti_bonus_test.buy(:'u1', null, 'X2', '11')) = 'TOO_MANY', 'в настройке не число — 10');
rollback to savepoint s1;

-- пределы заказа: ti_bonus_cards_limits и card-types — те же, что проверяет cards/buy
select ti_bonus_test.ok((select max_count = 10 and max_amount = 150000000 from project.ti_bonus_cards_limits()),
                        'ti_bonus_cards_limits: 10 карт, 150 000 000 тийинов');
select ti_bonus_test.ok((select count(*) = 3 and bool_and(c.order_max_count = 10 and c.order_max_uzs = 1500000 and c.order_max_uzs::text = '1500000')
                         from project.ti_bonus_app_card_types() c),
                        'card-types: у каждого типа пределы заказа — 10 карт и 1 500 000 сум (без нулей после точки)');
select ti_bonus_test.ok((select string_agg(c.code || '/' || c.price_uzs, ',' order by c.price_usd) from project.ti_bonus_app_card_types('ru') c)
                            = 'X2/253009,X5/632522,X10/1265043',
                        'card-types: прежние поля на месте — коды и цены в сумах');
savepoint s1;
update project.ti_bonus_settings set value = '3' where code = 'card_order_max_count';
update project.ti_bonus_settings set value = '151805199' where code = 'card_order_max_amount';
select ti_bonus_test.ok((select bool_and(c.order_max_count = 3 and c.order_max_uzs = 1518051.99) from project.ti_bonus_app_card_types() c),
                        'card-types видит настройки сразу: 3 карты, 1 518 051,99 сум');
update project.ti_bonus_settings set value = null where code in ('card_order_max_count', 'card_order_max_amount');
select ti_bonus_test.ok((select bool_and(c.order_max_count = 10 and c.order_max_uzs is null) from project.ti_bonus_app_card_types() c),
                        'настройки пусты — 10 карт, сумма без предела (null)');
update project.ti_bonus_settings set value = 'o''n' where code = 'card_order_max_count';
update project.ti_bonus_settings set value = 'many' where code = 'card_order_max_amount';
select ti_bonus_test.ok((select bool_and(c.order_max_count = 10 and c.order_max_uzs is null) from project.ti_bonus_app_card_types() c),
                        'в настройках не числа — как пусто: 10 карт, без предела');
rollback to savepoint s1;

-- ---------------------------------------------------------------- 3. Касса, владелец, курс, сумма
savepoint s1;
update project.ti_bonus_settings set value = null where code = 'card_kassa_id';
select ti_bonus_test.ok(ti_bonus_test.reason(ti_bonus_test.buy(:'u1', '["X2", "X5"]')) = 'NO_KASSA', 'касса не вписана — NO_KASSA');
update project.ti_bonus_settings set value = 'TEST-K10-NONE' where code = 'card_kassa_id';
select ti_bonus_test.ok(ti_bonus_test.reason(ti_bonus_test.buy(:'u1', '["X2", "X5"]')) = 'NO_KASSA', 'кассы нет в merchant — NO_KASSA');
rollback to savepoint s1;
select ti_bonus_test.ok(ti_bonus_test.reason(ti_bonus_test.buy(:'u1', '["X2", "X5"]')) = 'NO_OWNER', 'у объекта кассы нет владельца — NO_OWNER');
select ti_bonus_test.ok(not exists (select 1 from project.realpay_transaction where user_id = :'u1')
                            and not exists (select 1 from project.ti_bonus_cards where user_id = :'u1'),
                        'отказы — ни платежей, ни карт');
update project.places set user_id = :'rs_owner' where id = :'tp';
savepoint s1;
delete from project.ti_currency_rates where currency = 'USD';
select ti_bonus_test.ok(ti_bonus_test.reason(ti_bonus_test.buy(:'u1', '["X2", "X5"]')) = 'NO_RATE', 'нет свежего курса — NO_RATE');
rollback to savepoint s1;
select ti_bonus_test.ok(ti_bonus_test.reason(ti_bonus_test.buy(:'u1', '[{"code": "X10", "quantity": 2}]')) = 'TOO_MUCH'
                            and ti_bonus_test.reason(ti_bonus_test.buy(:'u1', '["X10", "X2"]')) = 'TOO_MUCH'
                            and ti_bonus_test.reason(ti_bonus_test.buy(:'u1', null, 'X2', '6')) = 'TOO_MUCH',
                        'дороже 150 000 000 тийинов — TOO_MUCH: 2 × X10, X10 + X2, 6 × X2');
select ti_bonus_test.ok(not exists (select 1 from project.realpay_transaction where user_id = :'u1'), 'и тут ничего не создано');
savepoint s1;
update project.ti_bonus_settings set value = '151805199' where code = 'card_order_max_amount';
select ti_bonus_test.ok(ti_bonus_test.reason(ti_bonus_test.buy(:'u1', '["X10", "X2"]')) = 'TOO_MUCH'
                            and (select sum(c.price_uzs) = 1518052 and sum(c.price_uzs) > max(c.order_max_uzs)
                                 from project.ti_bonus_app_card_types() c where c.code in ('X10', 'X2')),
                        'на тийин больше предела — TOO_MUCH; приложение по card-types тоже не даст: 1 518 052 > 1 518 051,99');
update project.ti_bonus_settings set value = '151805200' where code = 'card_order_max_amount';
select ti_bonus_test.ok((ti_bonus_test.buy(:'u1', '["X10", "X2"]') ->> 'amount')::bigint = 151805200
                            and (select sum(c.price_uzs) = max(c.order_max_uzs)
                                 from project.ti_bonus_app_card_types() c where c.code in ('X10', 'X2')),
                        'ровно предел — заказ есть; по card-types X10 + X2 ровно равны order_max_uzs');
update project.ti_bonus_settings set value = null where code = 'card_order_max_amount';
select ti_bonus_test.ok((ti_bonus_test.buy(:'u2', null, 'X10', '10') ->> 'amount')::bigint = 1265043000, 'предел пуст — 10 × X10 можно');
update project.ti_bonus_settings set value = 'many' where code = 'card_order_max_amount';
select ti_bonus_test.ok(ti_bonus_test.buy(:'u3', null, 'X10', '2') ->> 'reason' is null, 'в пределе не число — без предела');
rollback to savepoint s1;

-- ---------------------------------------------------------------- 4. Заказ
select ti_bonus_test.buy(:'u1', '[{"code": "x2", "quantity": 2}, {"code": "X5"}, " x2 "]', 'X10', '5', :'u2') as b1 \gset
select :'b1'::jsonb ->> 'payment_id' as p1 \gset
select ti_bonus_test.ok(:'b1'::jsonb ->> 'reason' is null and :'b1'::jsonb ->> 'kassa_id' = 'TEST-K10-REALSOFT'
                            and (:'b1'::jsonb ->> 'amount')::bigint = 139154900 and :'b1'::jsonb ->> 'amount' ~ '^[0-9]+$'
                            and (:'b1'::jsonb ->> 'count')::integer = 4 and (:'b1'::jsonb ->> 'price_usd')::numeric = 110
                            and (:'b1'::jsonb ->> 'price_uzs')::numeric = 1391549 and (:'b1'::jsonb ->> 'rate')::numeric = 12650.43
                            and :'b1'::jsonb ->> 'rate_date' = :'today',
                        'заказ X2 × 3 и X5: 139 154 900 тийинов (целым) = 1 391 549 сум = $110, 4 карты; code и quantity при items не смотрим');
select ti_bonus_test.ok((select jsonb_agg(x.value - 'card_ids' order by x.n)
                         from jsonb_array_elements(:'b1'::jsonb -> 'items') with ordinality x(value, n))
                            = '[{"code": "X2", "quantity": 3, "price_usd": 20, "price_uzs": 253009},
                                {"code": "X5", "quantity": 1, "price_usd": 50, "price_uzs": 632522}]'::jsonb,
                        'позиции: X2 × 3, X5 × 1, цена одной карты в $ и сумах, дешёвые первыми');
select ti_bonus_test.ok((select array_agg(k order by k) from jsonb_object_keys(:'b1'::jsonb) k)
                            = (select array_agg(k order by k) from jsonb_object_keys(project.ti_bonus_cards_buy_fail('X')) k)
                            and (select bool_and((select array_agg(k order by k) from jsonb_object_keys(i.value) k)
                                                     = array ['card_ids', 'code', 'price_usd', 'price_uzs', 'quantity'])
                                 from jsonb_array_elements(:'b1'::jsonb -> 'items') i),
                        'ключи ответа — те же, что у отказа; у позиции — code, quantity, price_usd, price_uzs, card_ids');
select ti_bonus_test.ok((select t.user_id = :'u1' and t.place_id = :'tp' and t.status = 'NEW' and t.amount = 139154900 and t.state = 1
                                    and t.kassa_id = 'TEST-K10-REALSOFT'
                                    and t.merchant_id = (select m.id from project.merchant m where m.kassa_id = 'TEST-K10-REALSOFT')
                         from project.realpay_transaction t
                         where t.id = :'p1'), 'один платёж на всю сумму — на мерчанта и объект кассы Realsoft');
select ti_bonus_test.ok((select count(*) = 4
                                    and bool_and(c.status = 'PENDING' and c.user_id = :'u1' and c.referrer_user_id = :'u2'
                                                     and c.rate = 12650.43 and c.pay_currency = 'UZS')
                                    and count(*) filter (where ct.code = 'X2' and c.pay_amount = 253009 and c.price_usd = 20) = 3
                                    and count(*) filter (where ct.code = 'X5' and c.pay_amount = 632522 and c.price_usd = 50) = 1
                         from project.ti_bonus_cards c
                                  join project.ti_bonus_card_types ct on ct.id = c.card_type_id
                         where c.payment_id = :'p1'), 'четыре карты PENDING: три X2 и X5, у всех тот, кто привёл');
select ti_bonus_test.ok((select array_agg(c.id order by c.id) from project.ti_bonus_cards c where c.payment_id = :'p1')
                            = (select array_agg(x.id::uuid order by x.id::uuid)
                               from jsonb_array_elements(:'b1'::jsonb -> 'items') i
                                        cross join jsonb_array_elements_text(i.value -> 'card_ids') x(id))
                            and (select count(*) = 3 from jsonb_array_elements_text(:'b1'::jsonb -> 'items' -> 0 -> 'card_ids')),
                        'card_ids — ровно карты платежа, у X2 их три');

-- повторы и 25 минут
select ti_bonus_test.ok((select x.b ->> 'payment_id' = :'p1' and x.b -> 'items' = :'b1'::jsonb -> 'items'
                         from (select ti_bonus_test.buy(:'u1', '[{"code": "X5", "quantity": 1}, {"code": "X2", "quantity": 3}]') as b) x),
                        'повторное нажатие (тот же состав в другом виде) — тот же заказ и те же карты');
select ti_bonus_test.ok((select count(*) = 4 from project.ti_bonus_cards where user_id = :'u1')
                            and (select count(*) = 1 from project.realpay_transaction where user_id = :'u1'), 'второй заказ не создан');
select ti_bonus_test.buy(:'u1', null, 'X2', '3') ->> 'payment_id' as p2 \gset
select ti_bonus_test.ok(:'p2' <> :'p1' and (select amount = 75902700 from project.realpay_transaction where id = :'p2'),
                        'другой состав (X2 × 3) — новый заказ на 75 902 700');
select ti_bonus_test.ok(ti_bonus_test.buy(:'u1', '[{"code": "X2", "quantity": 3}]') ->> 'payment_id' = :'p2',
                        'тот же состав через items — заказ X2 × 3');
update project.ti_bonus_cards set created_at = now() - interval '26 minutes' where payment_id = :'p2';
select ti_bonus_test.ok(ti_bonus_test.buy(:'u1', null, 'X2', '3') ->> 'payment_id' not in (:'p1', :'p2'), 'заказу больше 25 минут — новый');
update project.ti_bonus_cards set created_at = now() where payment_id = :'p2';

-- card/buy (одна карта) и cards/buy
select * from project.ti_bonus_app_card_buy(:'u3', 'X2') \gset s1_
select ti_bonus_test.ok((select x.b ->> 'payment_id' = :'s1_payment_id' and x.b -> 'items' -> 0 -> 'card_ids' = jsonb_build_array(:'s1_card_id')
                         from (select ti_bonus_test.buy(:'u3', '["X2"]') as b) x), 'card/buy X2, потом cards/buy [X2] — тот же заказ');
select ti_bonus_test.buy(:'u4', '["X10"]') ->> 'payment_id' as p_x10 \gset
select ti_bonus_test.ok((select payment_id = :'p_x10' and amount = 126504300 from project.ti_bonus_app_card_buy(:'u4', 'X10')),
                        'cards/buy [X10], потом card/buy X10 — тот же заказ');
select ti_bonus_test.ok((select payment_id <> :'p1' and amount = 63252200 from project.ti_bonus_app_card_buy(:'u1', 'X5')),
                        'card/buy X5 карту из заказа нескольких не берёт — новый заказ');
-- при курсе 12 650,40 пять X2 стоят ровно как одна X10 (1 265 040 сум): заказ находится по составу, не по сумме
savepoint s1;
update project.ti_currency_rates set rate = 12650.40 where currency = 'USD' and rate_date = :'today';
select ti_bonus_test.buy(:'u5', null, 'X2', '5') ->> 'payment_id' as p_5x2 \gset
select ti_bonus_test.ok((select x.b ->> 'payment_id' <> :'p_5x2' and (x.b ->> 'amount')::bigint = 126504000
                         from (select ti_bonus_test.buy(:'u5', '["X10"]') as b) x)
                            and (select payment_id <> :'p_5x2' and amount = 126504000 from project.ti_bonus_app_card_buy(:'u5', 'X10')),
                        'курс 12 650,40: 5 × X2 и X10 стоят одинаково — заказ X10 всё равно свой');
rollback to savepoint s1;

-- корзина как на экране «Chegirma kartalar»: приложение шлёт все типы, у невыбранных — 0
select ti_bonus_test.buy(:'u6', '[{"code": "X10", "quantity": 1}, {"code": "X5", "quantity": 0}, {"code": "X2", "quantity": 0}]') as b6 \gset
select ti_bonus_test.ok(:'b6'::jsonb ->> 'reason' is null and (:'b6'::jsonb ->> 'count')::integer = 1
                            and (:'b6'::jsonb ->> 'amount')::bigint = 126504300
                            and (select jsonb_agg(x.value - 'card_ids') from jsonb_array_elements(:'b6'::jsonb -> 'items') x)
                                = '[{"code": "X10", "quantity": 1, "price_usd": 100, "price_uzs": 1265043}]'::jsonb
                            and (select count(*) = 1 from project.ti_bonus_cards where user_id = :'u6'),
                        'корзина X10 — 1, X5 и X2 — 0: заказ одной X10, строки с 0 пропущены');
select ti_bonus_test.ok(ti_bonus_test.buy(:'u6', '["X10"]') ->> 'payment_id' = :'b6'::jsonb ->> 'payment_id'
                            and ti_bonus_test.buy(:'u6', '[{"code": "X7", "quantity": 0}, {"code": "x10"}]') ->> 'payment_id' = :'b6'::jsonb ->> 'payment_id'
                            and (select count(*) = 1 from project.ti_bonus_cards where user_id = :'u6')
                            and (select count(*) = 1 from project.realpay_transaction where user_id = :'u6'),
                        'та же корзина без нулей и с неизвестным кодом на нуле — тот же заказ, вторая карта не создана');

-- кто привёл
select ti_bonus_test.buy(:'u3', '["X5"]', null, null, :'u3') ->> 'payment_id' as p_self \gset
select ti_bonus_test.buy(:'u3', '["X10"]', null, null, 'не uuid') ->> 'payment_id' as p_junk \gset
select ti_bonus_test.ok((select count(*) = 2 and bool_and(c.referrer_user_id is null)
                         from project.ti_bonus_cards c
                         where c.payment_id in (:'p_self', :'p_junk')), 'сам себя не приводит; не uuid — никто');

-- ---------------------------------------------------------------- 5. ti_bonus_cards_order напрямую
select ti_bonus_test.new_pay(:'u5', :'tp', 50601800) as p_raw \gset
select ti_bonus_test.raises(format('select project.ti_bonus_cards_order(%L, %L)', :'noid', '{"X2": 2}'), 'нет платежа', '%не найден%');
select ti_bonus_test.raises(format('select project.ti_bonus_cards_order(%L, %L)', :'p_raw', '{"X2": 3}'), 'сумма не равна цене заказа', 'Сумма платежа%');
select ti_bonus_test.raises(format('select project.ti_bonus_cards_order(%L, %L)', :'p_raw', '{}'), 'пустой состав', '%пуст%');
select ti_bonus_test.raises(format('select project.ti_bonus_cards_order(%L, %L)', :'p_raw', '[{"code": "X2", "quantity": 2}]'),
                            'массив вместо объекта', '%не объект%');
select ti_bonus_test.raises(format('select project.ti_bonus_cards_order(%L, %L)', :'p_raw', '{"X2": "2"}'), 'количество строкой', '%не целое%');
select ti_bonus_test.raises(format('select project.ti_bonus_cards_order(%L, %L)', :'p_raw', '{"X2": 2, "X5": 0}'), 'количество 0', '%не целое%');
select ti_bonus_test.raises(format('select project.ti_bonus_cards_order(%L, %L)', :'p_raw', '{"X7": 2}'), 'неизвестная карта', '%не продаётся%');
select ti_bonus_test.ok(not exists (select 1 from project.ti_bonus_cards where payment_id = :'p_raw'), 'после ошибок карт нет');
select project.ti_bonus_cards_order(:'p_raw', '{"X2": 2}', :'u5') as ids \gset
select ti_bonus_test.ok(cardinality(:'ids'::uuid[]) = 2 and project.ti_bonus_cards_order(:'p_raw', '{"X5": 1}') = :'ids'::uuid[]
                            and (select bool_and(referrer_user_id is null) from project.ti_bonus_cards where payment_id = :'p_raw'),
                        'две карты; повторный вызов — те же карты; сам себя не привёл');
select ti_bonus_test.new_pay(:'u5', :'tp', 25300900) as p_paid \gset
update project.realpay_transaction set status = 'SUCCESS' where id = :'p_paid';
select ti_bonus_test.raises(format('select project.ti_bonus_cards_order(%L, %L)', :'p_paid', '{"X2": 1}'), 'платёж не NEW', '%уже в статусе%');

-- ---------------------------------------------------------------- 6. info
select ti_bonus_test.ok(project.ti_bonus_rp_info(:'p1', 'TEST-K10-REALSOFT', '25300900') ->> 'response_code' = '-3'
                            and project.ti_bonus_rp_info(:'p1', 'TEST-K10-REALSOFT', '1391549') ->> 'response_code' = '-3'
                            and project.ti_bonus_rp_info(:'p1', 'TEST-K10-HOTEL', '139154900') ->> 'response_code' = '-1',
                        'info заказа: цена одной карты или сумма в сумах — −3; чужая касса — −1');
select project.ti_bonus_rp_info(:'p1', 'TEST-K10-REALSOFT', '139154900') as j \gset
select ti_bonus_test.ok(:'j'::jsonb ->> 'response_code' = '0'
                            and :'j'::jsonb -> 'additional' = '{"product_name": "Easy-trip: X2 chegirma kartasi (3 ta), X5 chegirma kartasi"}'::jsonb
                            and :'j'::jsonb -> 'ofd' -> 'extra_info' ->> 'phone_number' = '998901112233',
                        'info: можно оплатить; product_name — все карты заказа; телефон для кешбэка');
select ti_bonus_test.ok((select count(*) = 4 and sum((x ->> 'price')::numeric) = 139154900
                                    and count(*) filter (where x ->> 'name' = 'Easy-trip X2 chegirma kartasi' and (x ->> 'price')::numeric = 25300900
                                                             and (x ->> 'good_price')::numeric = 25300900 and (x ->> 'vat')::numeric = 2710811) = 3
                                    and count(*) filter (where x ->> 'name' = 'Easy-trip X5 chegirma kartasi' and (x ->> 'price')::numeric = 63252200
                                                             and (x ->> 'good_price')::numeric = 63252200 and (x ->> 'vat')::numeric = 6777021) = 1
                                    and bool_and((x ->> 'amount')::numeric = 1 and x ->> 'spic' = '12345678901234567'
                                                     and x ->> 'package_code' = '7654321' and (x ->> 'vat_percent')::numeric = 12
                                                     and (x ->> 'discount')::numeric = 0
                                                     and x -> 'commission_info' = '{"tin": "301234567", "pinfl": ""}'::jsonb)
                         from jsonb_array_elements(:'j'::jsonb -> 'ofd' -> 'items') x),
                        'info: в чеке строка на каждую карту — 4 строки, вместе 139 154 900; НДС 12 % у каждой');
select ti_bonus_test.ok((select array_agg(x.value ->> 'name' order by x.n)
                         from jsonb_array_elements(:'j'::jsonb -> 'ofd' -> 'items') with ordinality x(value, n))
                            = array ['Easy-trip X2 chegirma kartasi', 'Easy-trip X2 chegirma kartasi', 'Easy-trip X2 chegirma kartasi',
                                     'Easy-trip X5 chegirma kartasi'], 'строки чека: дешёвые первыми');
select project.ti_bonus_rp_info(:'s1_payment_id', 'TEST-K10-REALSOFT', '25300900') as j1 \gset
select ti_bonus_test.ok(:'j1'::jsonb -> 'additional' = '{"product_name": "Easy-trip: X2 chegirma kartasi"}'::jsonb
                            and jsonb_array_length(:'j1'::jsonb -> 'ofd' -> 'items') = 1
                            and (:'j1'::jsonb -> 'ofd' -> 'items' -> 0 ->> 'price')::numeric = 25300900,
                        'info заказа одной карты — как раньше: одна строка, имя без количества');
savepoint s1;
update project.ti_bonus_cards set created_at = now() - interval '2 days'
where id = (select c.id from project.ti_bonus_cards c where c.payment_id = :'p1' order by c.id desc limit 1);
select ti_bonus_test.ok(project.ti_bonus_rp_info(:'p1', 'TEST-K10-REALSOFT', '139154900') ->> 'response_code' = '-4',
                        'info: одна карта заказа старше суток — −4');
rollback to savepoint s1;
savepoint s1;
update project.ti_bonus_cards set status = 'REVOKED'
where id = (select c.id from project.ti_bonus_cards c where c.payment_id = :'p1' order by c.id desc limit 1);
select ti_bonus_test.ok(project.ti_bonus_rp_info(:'p1', 'TEST-K10-REALSOFT', '139154900') ->> 'response_code' = '-2',
                        'info: одна карта заказа уже не ждёт оплаты — −2');
rollback to savepoint s1;
savepoint s1;
update project.ti_bonus_cards set pay_amount = pay_amount + 1
where id = (select c.id from project.ti_bonus_cards c where c.payment_id = :'p1' order by c.id limit 1);
select ti_bonus_test.ok(project.ti_bonus_rp_info(:'p1', 'TEST-K10-REALSOFT', '139154900') = '{"response_code": -1, "response_message": "Xatolik yuz berdi"}'::jsonb,
                        'info: строки чека не сходятся с платежом — −1');
select ti_bonus_test.ok(exists (select 1 from project.ti_bonus_errors where source = 'rp_info' and payment_id = :'p1'
                                                                    and message like 'Строки чека дают 139155000 тийинов%'),
                        'info: расхождение записано в ti_bonus_errors');
rollback to savepoint s1;

-- ---------------------------------------------------------------- 7. payment, check-status, reconciliation
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T10-A', '2026-12-14 10:00:00', 'TEST-K10-REALSOFT', '25300900', 'IN_PROGRESS', null, 'PAYMENT', :'p1') ->> 'response_code' = '-2',
                        'payment: сумма одной карты — отказ');
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T10-A', '2026-12-14 10:00:00', 'TEST-K10-REALSOFT', '139154900', 'IN_PROGRESS', null, 'PAYMENT', :'p1') ->> 'status' = 'IN_PROGRESS',
                        'payment IN_PROGRESS');
select ti_bonus_test.ok(ti_bonus_test.cards_st(:'p1') = 'PENDING,PENDING,PENDING,PENDING', 'карты ещё ждут');
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T10-A', '2026-12-14 10:00:05', 'TEST-K10-REALSOFT', '139154900', 'SUCCESS', null, 'PAYMENT', :'p1') ->> 'status' = 'SUCCESS',
                        'payment SUCCESS');
select ti_bonus_test.ok(ti_bonus_test.cards_st(:'p1') = 'ACTIVE,ACTIVE,ACTIVE,ACTIVE'
                            and (select count(distinct card_number) = 4 and sum(balance_usd) = 110
                                 from project.ti_bonus_cards where payment_id = :'p1')
                            and (select count(*) = 4
                                 from project.ti_bonus_card_ledger l
                                          join project.ti_bonus_cards c on c.id = l.card_id
                                 where c.payment_id = :'p1' and l.op_type = 'ISSUE'),
                        'оплата прошла — все 4 карты активны, номера разные, $110, 4 записи ISSUE');
select ti_bonus_test.ok((select (x.j ->> 'balance_usd')::numeric = 110 and jsonb_array_length(x.j -> 'items') = 4
                         from (select project.ti_bonus_app_my_cards(:'u1') as j) x), 'my-cards: 4 карты, $110');
select ti_bonus_test.ok(project.ti_bonus_rp_info(:'p1', 'TEST-K10-REALSOFT', '139154900') ->> 'response_code' = '-2', 'info оплаченного — −2');
select ti_bonus_test.ok((select (x.j ->> 'amount')::numeric = 139154900 and x.j ->> 'status' = 'SUCCESS' and x.j ->> 'external_id' = :'p1'
                         from (select project.ti_bonus_rp_check_status('T10-A') as j) x), 'check-status: заказ — одна транзакция на всю сумму');
select ti_bonus_test.ok((select count(*) = 1
                         from jsonb_array_elements(project.ti_bonus_rp_reconciliation('2026-12-14 00:00:00', '2026-12-14 23:59:59') -> 'transactions') x
                         where x ->> 'transaction_id' = 'T10-A' and (x ->> 'amount')::numeric = 139154900),
                        'reconciliation: заказ нескольких карт — одной строкой');
select ti_bonus_test.ok((select reason = 'CARD_PAYMENT' from project.ti_bonus_app_discount_apply(:'u1', :'p2')),
                        'скидку к заказу карт применить нельзя');
-- отказ банка
select ti_bonus_test.buy(:'u2', null, 'X2', '2') ->> 'payment_id' as p3 \gset
select ti_bonus_test.ok(project.ti_bonus_rp_payment('T10-E', null, 'TEST-K10-REALSOFT', '50601800', 'ERROR', 'rad etildi', 'PAYMENT', :'p3') ->> 'status' = 'ERROR'
                            and ti_bonus_test.cards_st(:'p3') = 'CANCELLED,CANCELLED', 'payment ERROR — отменены обе карты заказа');

-- ---------------------------------------------------------------- 8. cancel
select ti_bonus_test.buy(:'u4', '["X2", "X5"]') as b4 \gset
select :'b4'::jsonb ->> 'payment_id' as p4 \gset
select ti_bonus_test.pay(:'b4'::jsonb, 'T10-C');
select ti_bonus_test.ok(ti_bonus_test.cards_st(:'p4') = 'ACTIVE,ACTIVE', 'заказ X2 + X5 оплачен');
select ti_bonus_test.ok(ti_bonus_test.cancel_refused_for_each_card(:'p4', 'T10-C'),
                        'cancel, когда пользовались хоть одной картой заказа (по очереди каждой) — −3');
select ti_bonus_test.ok(ti_bonus_test.st(:'p4') = 'SUCCESS' and ti_bonus_test.cards_st(:'p4') = 'ACTIVE,ACTIVE', 'после отказов всё на месте');
select project.ti_bonus_rp_cancel('T10-C') as j \gset
select ti_bonus_test.ok(:'j'::jsonb ->> 'response_code' = '0' and :'j'::jsonb ->> 'status' = 'CANCELLED' and :'j'::jsonb ->> 'external_id' = :'p4',
                        'cancel неиспользованного заказа — CANCELLED');
select ti_bonus_test.ok(ti_bonus_test.cards_st(:'p4') = 'REVOKED,REVOKED'
                            and (select sum(balance_usd) = 0 from project.ti_bonus_cards where payment_id = :'p4')
                            and (select count(*) = 2
                                 from project.ti_bonus_card_ledger l
                                          join project.ti_bonus_cards c on c.id = l.card_id
                                 where c.payment_id = :'p4' and l.op_type = 'REVOKE'),
                        'возврат — отозваны обе карты, остатки списаны');
select ti_bonus_test.ok(project.ti_bonus_rp_cancel('T10-C') ->> 'status' = 'CANCELLED', 'повторная отмена — тот же успех');
select ti_bonus_test.new_pay(:'u1', :'pl_hotel', 10000000) as p_use \gset
select ti_bonus_test.ok((select discount_amount = 1000000 from project.ti_bonus_app_discount_apply(:'u1', :'p_use')),
                        'U1 платит в отеле со скидкой 10 % с карт заказа');
select ti_bonus_test.ok(project.ti_bonus_rp_cancel('T10-A') ->> 'response_code' = '-3', 'cancel заказа, когда скидка с его карт в резерве — −3');
select ti_bonus_test.ok(ti_bonus_test.st(:'p1') = 'SUCCESS' and ti_bonus_test.cards_st(:'p1') = 'ACTIVE,ACTIVE,ACTIVE,ACTIVE',
                        'заказ и карты остались');

-- ---------------------------------------------------------------- 9. ti_bonus_sync
select ti_bonus_test.buy(:'u5', '[{"code": "X2", "quantity": 2}]') ->> 'payment_id' as p5 \gset
alter table project.realpay_transaction disable trigger ti_trg_bonus_payment_status;
update project.realpay_transaction set status = 'SUCCESS' where id = :'p5';
alter table project.realpay_transaction enable trigger ti_trg_bonus_payment_status;
select ti_bonus_test.ok(ti_bonus_test.cards_st(:'p5') = 'PENDING,PENDING', 'триггер выключен — карты оплаченного заказа ещё ждут');
select ti_bonus_test.buy(:'u5', '["X5", "X5"]') ->> 'payment_id' as p6 \gset
update project.ti_bonus_cards set created_at = now() - interval '31 minutes' where payment_id = :'p6';
select project.ti_bonus_sync() as sync \gset
select ti_bonus_test.ok(ti_bonus_test.cards_st(:'p5') = 'ACTIVE,ACTIVE' and ti_bonus_test.cards_st(:'p6') = 'CANCELLED,CANCELLED',
                        'ti_bonus_sync: оплаченный заказ — обе карты активны, брошенный — обе отменены');

-- ---------------------------------------------------------------- 10. Итог
select ti_bonus_test.ok(not exists (select 1 from project.ti_bonus_card_mismatches), 'итог: кеш остатков совпадает с журналом');
select ti_bonus_test.ok((select count(*) = 0 from project.ti_bonus_errors where created_at > now() - interval '1 hour'),
                        'итог: сбоев не записано');

rollback;

\echo '=== ВСЕ ПРОВЕРКИ 10 ПРОЙДЕНЫ ==='
