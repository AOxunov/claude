-- =====================================================================================
-- easy-trip, бонусные карты, 02.12.2026 (10): касса Realsoft — строка в merchant и настройка card_kassa_id.
--
-- База — microservice, после 09. DataGrip под jahongir: консоль на microservice → весь файл
-- (Ctrl+A, Ctrl+Enter).
--
-- Зачем. Касса «Easy-trip BonuseCard kassa» создана вручную в кабинете RealPay (мерчант «REALSOFT» MChJ),
-- а не через create/merchant, поэтому строки в project.merchant у неё нет и сама она не появится. Без
-- строки покупка карты отвечает NO_KASSA, а callback info не знает кодов для чека. Файл добавляет строку
-- кассы без объекта (place_id пусто) и вписывает kassa_id в ti_bonus_settings.card_kassa_id — с этого
-- момента продажа карт открыта.
--
-- Перед запуском заполнить пять значений в блоке «ЗАПОЛНИТЬ» ниже, между кавычками. Пока хоть одно пустое
-- или не по формату, блок останавливается с ошибкой и ничего не меняет. Остановился — выполнить
-- rollback; поправить значение и запустить файл снова.
--
-- Повторный запуск безопасен: строка с тем же kassa_id обновляется, вторая не появляется. Другой
-- kassa_id (касса пересоздана) — новая строка, настройка переключается на неё, старая строка остаётся.
-- kassa_id кассы объекта файл не примет.
--
-- Другие эндпоинты строку без объекта не видят: кассу объекта они ищут по place_id. Только сверка
-- статусов мерчантов (v1/real-pay/merchant/status) спросит RealPay по ИНН и может обновить в строке
-- status и поля договора — продажу карт это не трогает.
-- =====================================================================================

begin;
set local role project;

do
$$
declare
    -- ЗАПОЛНИТЬ -------------------------------------------------------------------------------
    v_kassa   text := '';  -- kassa_id кассы из кабинета RealPay: UUID, 36 знаков
    v_tin     text := '';  -- ИНН ООО «REALSOFT»: 9 цифр
    v_spic    text := '';  -- ИКПУ (MXIK) для продажи карты: 17 цифр, от бухгалтерии
    v_package text := '';  -- код упаковки к этому ИКПУ: цифры, от бухгалтерии
    v_vat     text := '';  -- ставка НДС в процентах: 12 или 0, от бухгалтерии
    -- КОНЕЦ -----------------------------------------------------------------------------------
    v_rows    int;
begin
    v_kassa := lower(btrim(v_kassa));
    v_tin := btrim(v_tin);
    v_spic := btrim(v_spic);
    v_package := btrim(v_package);
    v_vat := btrim(v_vat);

    if not exists (select 1 from project.ti_bonus_settings s where s.code = 'card_kassa_id') then
        raise exception 'Сначала миграция 09: нет настройки card_kassa_id';
    end if;
    if v_kassa !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
        raise exception 'kassa_id: нужен UUID из кабинета RealPay, сейчас «%»', v_kassa;
    end if;
    if v_tin !~ '^([0-9]{9}|[0-9]{14})$' then
        raise exception 'ИНН: нужно 9 цифр, сейчас «%»', v_tin;
    end if;
    if v_spic !~ '^[0-9]{17}$' then
        raise exception 'ИКПУ: нужно 17 цифр, сейчас «%»', v_spic;
    end if;
    if v_package !~ '^[0-9]{1,20}$' then
        raise exception 'Код упаковки: нужны цифры, сейчас «%»', v_package;
    end if;
    if v_vat !~ '^[0-9]{1,2}$' then
        raise exception 'НДС: нужно число процентов (12 или 0), сейчас «%»', v_vat;
    end if;
    -- вставили kassa_id кассы объекта, а не кассы карт
    if exists (select 1 from project.merchant m where m.kassa_id = v_kassa and m.place_id is not null) then
        raise exception 'kassa_id % — касса объекта в merchant, а не касса карт', v_kassa;
    end if;

    -- поля — как у create/merchant, но без объекта, владельца и банка: callback-и карт их не читают
    update project.merchant m
    set state        = 1,
        tin_or_pinfl = v_tin::bigint,
        spic         = v_spic,
        package_code = v_package,
        vat_percent  = v_vat::numeric,
        updated_at   = now(),
        update_id    = nextval('project.seq_update_id')
    where m.kassa_id = v_kassa
      and m.place_id is null;
    get diagnostics v_rows = row_count;

    if v_rows = 0 then
        insert into project.merchant (place_id, kassa_id, state, name, brand_name, name_uz, name_ru, name_en,
                                      tin_or_pinfl, spic, package_code, vat_percent)
        values (null, v_kassa, 1, 'REALSOFT MChJ', 'Easy-trip', 'Easy-trip BonuseCard kassa',
                'Easy-trip BonuseCard kassa', 'Easy-trip BonuseCard kassa', v_tin::bigint, v_spic, v_package,
                v_vat::numeric);
    end if;

    update project.ti_bonus_settings s
    set value      = v_kassa,
        updated_at = now()
    where s.code = 'card_kassa_id';

    raise notice 'Касса карт %: строка merchant %', v_kassa, case when v_rows = 0 then 'добавлена' else 'обновлена' end;
end
$$;

commit;

-- Проверка 1: касса вписана, строка в merchant одна (merchant_rows = 1), коды для чека на месте
select s.value                                                                 as card_kassa_id,
       (select count(*) from project.merchant x where x.kassa_id = s.value)    as merchant_rows,
       m.state,
       m.place_id,
       m.tin_or_pinfl,
       m.spic,
       m.package_code,
       m.vat_percent
from project.ti_bonus_settings s
         left join project.merchant m on m.kassa_id = s.value and m.state = 1
where s.code = 'card_kassa_id';

-- Проверка 2: что проверяет покупка до создания платежа — ждём «да», «да» и цену X2 в сумах
select exists (select 1
               from project.merchant m
               where m.kassa_id = project.ti_bonus_setting('card_kassa_id')
                 and m.state = 1)                                                          as kassa_ok,
       exists (select 1
               from project.places p
               where p.id = project.ti_bonus_try_uuid(project.ti_bonus_setting('card_place_id'))) as place_ok,
       (select q.pay_amount from project.ti_bonus_card_quote('X2') q)                     as x2_price_uzs;
