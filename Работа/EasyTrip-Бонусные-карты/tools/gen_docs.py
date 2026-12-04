"""Справочник модуля бонусных карт из каталога базы: таблицы, функции, триггеры и вью, API и cron.

  python -I tools/gen_docs.py [база microservice] [база platon] [папка]

Базы — локальные копии сервера на PostgreSQL 17 (127.0.0.1:5435): microservice с миграциями 01, 07, 08, 09 и
platon с P01–P04. По умолчанию ms_doc, pl_doc и папка «Документация» рядом с tools. Пишет 01-Таблицы.md,
02-Функции.md, 03-Триггеры-и-представления.md и 04-API-и-cron.md. Описания — из comment on в базе и из
комментариев над create function в SQL-файлах модуля; чего там нет — из словарей ниже.

Секреты не выводит: значение random_org_api_key не читается; у задач cron берутся только имя, расписание,
адрес и состояние; у HTTP-стадий — адрес, метод и тело (ключ random.org туда подставляет стадия prep).
"""
import collections
import json
import os
import re
import subprocess
import sys

sys.stdout.reconfigure(encoding='utf-8')
TOOLS = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(TOOLS)
REPO = os.path.dirname(os.path.dirname(MOD))
REL = os.path.relpath(MOD, REPO).replace(os.sep, '/')
MS = sys.argv[1] if len(sys.argv) > 1 else 'ms_doc'
PL = sys.argv[2] if len(sys.argv) > 2 else 'pl_doc'
OUT = sys.argv[3] if len(sys.argv) > 3 else os.path.join(MOD, 'Документация')
PSQL = 'D:/tools/pgsql17/bin/psql.exe'
ENV = dict(os.environ, PGHOST='127.0.0.1', PGPORT='5435', PGCLIENTENCODING='UTF8', PGUSER='postgres')
MIGRATIONS = ['01-DDL.sql', '06-Возврат-сумм-по-статье.sql', '07-Розыгрыши-cron-и-админка.sql',
              '08-Тийины-и-API-приложения.sql', '09-Покупка-карты-и-касса-Realsoft.sql']
PLATON = ['P01-Platon-cron-курсы-и-синхронизация.sql', 'P02-Platon-розыгрыши-и-админка.sql',
          'P03-Platon-приложение.sql', 'P04-Platon-покупка-карты.sql']
API_WHERE = "e.path like 'v1/ti/bonus/%' or e.path like 'v1/ti/real-pay/%' or e.path = 'v1/ti/currency/load'"
HEADER = ('> Сгенерировано `tools/gen_docs.py` из копии сервера ({src}). Руками не править — пересобрать после '
          'миграции. Обзор и навигация — [00-Документация](00-Документация.md).\n')

# ---------------------------------------------------------------------------------------------------------
# Словари: то, чего нет в комментариях базы и SQL-файлов
# ---------------------------------------------------------------------------------------------------------

COL = {
    'id': 'Первичный ключ',
    'state': '1 — действует, 0 — выключено (поле платформы)',
    'version': 'Версия строки (поле платформы)',
    'created_at': 'Когда создана',
    'updated_at': 'Когда изменена',
    'created_by': 'Кто создал (id пользователя)',
    'updated_by': 'Кто изменил (id пользователя)',
    'update_id': 'Служебное поле платформы',
    'attributes': 'Дополнительные данные, JSON (поле платформы)',
    'user_id': 'Турист: `auth_users.user_id` (внешнего ключа нет)',
    'card_id': 'Карта: `ti_bonus_cards.id`',
    'place_id': 'Объект: `places.id`',
    'payment_id': 'Платёж RealPay: `realpay_transaction.id`',
    'discount_id': 'Чек со скидкой: `ti_bonus_discounts.id`',
    'draw_id': 'Розыгрыш: `ti_bonus_draws.id`',
    'comment': 'Пояснение',
    'name_uz': 'Название на узбекском',
    'name_ru': 'Название на русском',
    'name_en': 'Название на английском',
    'ti_bonus_admins.user_id': 'Пользователь платформы (`$user.id` из токена), которому открыта админка',
    'ti_bonus_admins.state': '1 — доступ есть, 0 — снят',
    'ti_bonus_admins.note': 'Кто это — для себя',
    'ti_bonus_admins.created_at': 'Когда добавлен',
    'ti_bonus_card_ledger.created_at': 'Когда записана строка',
    'ti_bonus_card_ledger.created_by': 'Кто сделал (ручные операции)',
    'ti_bonus_card_ledger.user_id': 'Владелец карты',
    'ti_bonus_card_ledger.amount_usd': 'Движение, $: плюс у ISSUE, ACCRUAL, RELEASE, REFUND; минус у SPEND, BURN, '
                                      'REVOKE; ADJUST — любой знак',
    'ti_bonus_card_ledger.balance_after_usd': 'Остаток карты после движения, $',
    'ti_bonus_card_ledger.discount_id': 'Чек: у SPEND, RELEASE, REFUND обязателен, у остальных пусто',
    'ti_bonus_card_types.code': 'Код типа: X2, X5, X10',
    'ti_bonus_card_types.accrual_interval': 'Как часто начисление',
    'ti_bonus_card_types.is_on_sale': 'Продаётся ли сейчас',
    'ti_bonus_card_types.sort_order': 'Порядок в списке',
    'ti_bonus_cards.card_type_id': 'Тип карты: `ti_bonus_card_types.id`',
    'ti_bonus_cards.price_usd': 'Условия типа на момент покупки (копия из `ti_bonus_card_types`): цена, $',
    'ti_bonus_cards.total_usd': 'То же: всего средств после полного накопления, $',
    'ti_bonus_cards.initial_usd': 'То же: сразу после оплаты, $',
    'ti_bonus_cards.accrual_usd': 'То же: прибавка за каждый `accrual_interval`, $',
    'ti_bonus_cards.accrual_interval': 'То же: как часто начисление',
    'ti_bonus_cards.burn_usd': 'То же: сгорает за раз, $',
    'ti_bonus_cards.burn_interval': 'То же: как часто сгорание после полного накопления',
    'ti_bonus_cards.pay_currency': 'Валюта оплаты: UZS',
    'ti_bonus_cards.rate': 'Курс ЦБ, по которому посчитана цена, сумов за $1',
    'ti_bonus_cards.rate_date': 'Дата этого курса',
    'ti_bonus_cards.activated_at': 'Когда оплачена и активирована',
    'ti_bonus_cards.next_accrual_at': 'Следующее начисление по графику; NULL — всё начислено',
    'ti_bonus_cards.fully_accrued_at': 'Когда начислено всё (`total_usd`): от этой даты считается сгорание',
    'ti_bonus_cards.last_burned_at': 'Последнее сгорание',
    'ti_bonus_cards.closed_at': 'Когда закрыта: оплата не прошла (CANCELLED) или платёж отменён (REVOKED); '
                                'активация сбрасывает',
    'ti_bonus_discounts.user_id': 'Турист — владелец платежа',
    'ti_bonus_discounts.place_id': 'Объект, которому платят',
    'ti_bonus_discounts.payment_id': 'Платёж RealPay: одна скидка на платёж',
    'ti_bonus_discounts.currency': 'Валюта цены: UZS',
    'ti_bonus_discounts.rate': 'Курс ЦБ на момент резерва, сумов за $1',
    'ti_bonus_discounts.rate_date': 'Дата этого курса',
    'ti_bonus_discounts.reserved_at': 'Когда средства карт зарезервированы',
    'ti_bonus_discounts.confirmed_at': 'Когда оплата подтверждена',
    'ti_bonus_discounts.released_at': 'Когда резерв снят',
    'ti_bonus_discounts.refunded_at': 'Когда оплату отменили',
    'ti_bonus_draw_entries.entry_no': 'Номер участника по порядку: 1, 2, …',
    'ti_bonus_draw_entries.user_id': 'Турист — в розыгрыше TOURIST',
    'ti_bonus_draw_entries.place_id': 'Объект — в розыгрыше OBJECT',
    'ti_bonus_draw_entries.weight_cents': 'Вес в центах = число билетов',
    'ti_bonus_draw_entries.range_from': 'Первый билет участника',
    'ti_bonus_draw_entries.range_to': 'Последний билет участника',
    'ti_bonus_draw_prizes.place_no': 'Место: 1, 2, …',
    'ti_bonus_draw_prizes.amount_usd': 'Приз, $',
    'ti_bonus_draw_winners.prize_id': 'Приз: `ti_bonus_draw_prizes.id`',
    'ti_bonus_draw_winners.entry_no': 'Участник: `ti_bonus_draw_entries.entry_no`',
    'ti_bonus_draw_winners.user_id': 'Победитель-турист',
    'ti_bonus_draw_winners.place_id': 'Победитель-объект',
    'ti_bonus_draw_winners.amount_usd': 'Приз, $',
    'ti_bonus_draw_winners.round_no': 'Тур: 1 — первое место, 2 — второе, …',
    'ti_bonus_draw_winners.payout_status': 'PENDING — не выплачен, PAID — выплачен, CANCELLED — выплата отменена',
    'ti_bonus_draw_winners.paid_at': 'Когда выплачен',
    'ti_bonus_draw_winners.paid_amount': 'Сколько выплачено',
    'ti_bonus_draw_winners.paid_currency': 'Валюта выплаты',
    'ti_bonus_draw_winners.paid_rate': 'Курс выплаты, если не в $',
    'ti_bonus_draw_winners.payout_ref': 'Номер платёжки',
    'ti_bonus_draws.audience': 'TOURIST — туристы, OBJECT — объекты',
    'ti_bonus_draws.kind': 'DAILY — ежедневный, PERIOD — за период',
    'ti_bonus_draws.title': 'Название',
    'ti_bonus_draws.period_from': 'Начало периода, включительно',
    'ti_bonus_draws.entries_count': 'Участников (после фиксации)',
    'ti_bonus_draws.total_weight_cents': 'Сумма весов участников, центов',
    'ti_bonus_draws.frozen_at': 'Когда зафиксирован',
    'ti_bonus_draws.drawn_at': 'Когда проведён',
    'ti_bonus_errors.created_at': 'Когда',
    'ti_bonus_errors.payment_id': 'Платёж, если ошибка о нём',
    'ti_bonus_errors.message': 'Текст ошибки',
    'ti_bonus_errors.detail': 'Подробности',
    'ti_bonus_place_discount_history.created_at': 'Когда изменили',
    'ti_bonus_place_discount_history.discount_percent': '% скидки держателям карт; 0 — скидки нет',
    'ti_bonus_place_discount_history.max_discount_usd': 'Потолок за чек, $; NULL — без потолка',
    'ti_bonus_place_discount_history.changed_by': 'Кто изменил: `updated_by` или `created_by` строки `places`',
    'ti_bonus_prize_fund_ledger.created_at': 'Когда записана строка',
    'ti_bonus_prize_fund_ledger.created_by': 'Кто сделал (ADJUST)',
    'ti_bonus_prize_fund_ledger.fund': 'Фонд: TOURIST или OBJECT',
    'ti_bonus_prize_fund_ledger.amount_usd': 'Движение, $: плюс у SPEND, BURN, PRIZE_RETURN; минус у REFUND, PRIZE; '
                                            'ADJUST — любой знак',
    'ti_bonus_prize_fund_ledger.card_id': 'Карта, с которой взнос',
    'ti_bonus_prize_fund_ledger.discount_id': 'Чек (SPEND, REFUND)',
    'ti_bonus_prize_fund_ledger.card_ledger_id': 'Строка журнала карты (BURN)',
    'ti_bonus_prize_fund_ledger.draw_id': 'Розыгрыш (PRIZE, PRIZE_RETURN)',
    'ti_bonus_prize_fund_ledger.occurred_at': 'Время по бизнес-смыслу',
    'ti_bonus_prize_fund_ledger.comment': 'Пояснение; у ADJUST обязательно',
    'ti_bonus_settings.code': 'Ключ настройки',
    'ti_bonus_settings.value': 'Значение; пустая строка — как NULL',
    'ti_bonus_settings.comment': 'Что это',
    'ti_currency_rates.currency': 'Код валюты, как в ответе cbu.uz: USD, EUR, …',
    'ti_currency_rates.rate': 'Сумов за 1 единицу',
    'ti_currency_rates.source': 'Источник: CBU',
    'ti_bonus_card_mismatches.id': 'Карта',
    'ti_bonus_card_mismatches.user_id': 'Владелец',
    'ti_bonus_card_mismatches.balance_usd': 'Остаток в карте (кеш)',
    'ti_bonus_card_mismatches.ledger_balance_usd': 'Остаток по журналу',
    'ti_bonus_card_mismatches.accrued_usd': 'Начислено в карте (кеш)',
    'ti_bonus_card_mismatches.ledger_accrued_usd': 'Начислено по журналу: ISSUE + ACCRUAL',
    'ti_bonus_prize_fund_balance.fund': 'TOURIST или OBJECT',
    'ti_bonus_prize_fund_balance.balance_usd': 'Остаток, $',
    'ti_bonus_prize_fund_balance.collected_usd': 'Взносы: SPEND + BURN + REFUND, $',
    'ti_bonus_prize_fund_balance.prizes_usd': 'На призы: PRIZE − PRIZE_RETURN, $',
    'ti_bonus_prize_fund_balance.adjusted_usd': 'Ручные движения ADJUST, $',
}

FUNC_NOTE = {
    'ti_bonus_is_admin': 'Есть ли у пользователя доступ к админке: строка в `ti_bonus_admins` с `state = 1`.',
    'ti_bonus_to_tiyin': 'Сумы → тийины: × 100 до целого. Обратная — `ti_bonus_to_sum`.',
    'ti_bonus_to_sum': 'Тийины → сумы: ÷ 100. В `realpay_transaction.amount` и в запросах RealPay — тийины, '
                       'в таблицах `ti_bonus_*` — сумы.',
    'ti_bonus_trg_append_only': 'Запрещает UPDATE и DELETE: в журналах строки только добавляются, исправление — '
                                'новой строкой.',
    'ti_bonus_trg_draws_guard': 'Проведённый розыгрыш (DONE) не меняют и не удаляют; удалить можно только '
                                'черновик (DRAFT).',
    'ti_bonus_trg_place_discount_history': 'Пишет строку в `ti_bonus_place_discount_history`, когда у объекта '
                                           'меняется % скидки или потолок; при вставке — если скидка задана.',
    'ti_bonus_trg_prizes_guard': 'Призы меняются, только пока розыгрыш DRAFT; приз нельзя перенести в другой '
                                 'розыгрыш.',
    'ti_bonus_trg_winners_guard': 'Победителей не удаляют; у победителя меняются только поля выплаты.',
}

TRG_NOTE = {
    'ti_trg_bonus_payment_status': 'Главная связка модуля с оплатами. Когда у платежа меняется `status`, вызывает '
                                   '`ti_bonus_on_payment_status`: платёж за карту активирует, отменяет или отзывает '
                                   'карту, платёж со скидкой подтверждает, снимает или возвращает скидку. Ошибка '
                                   'бонусов не мешает сохранить статус платежа: она пишется в `ti_bonus_errors` '
                                   '(`source = payment_status`, в `detail` — «старый -> новый статус»), расхождение '
                                   'потом исправляет `ti_bonus_sync`.',
    'ti_trg_bonus_place_discount_history': 'История скидки объекта: новая строка в `ti_bonus_place_discount_history` '
                                           'при каждом изменении `card_discount_percentage` или '
                                           '`card_discount_max_usd`; при вставке — если скидка задана.',
    'ti_trg_bonus_card_ledger_append_only': 'Журнал карт только дополняется: UPDATE и DELETE — ошибка.',
    'ti_trg_bonus_prize_fund_ledger_append_only': 'Журнал фондов только дополняется: UPDATE и DELETE — ошибка.',
    'ti_trg_bonus_draw_entries_append_only': 'Зафиксированных участников не меняют и не удаляют.',
    'ti_trg_bonus_draws_guard': 'Проведённый розыгрыш (DONE) не меняют и не удаляют; удалить можно только '
                                'черновик (DRAFT).',
    'ti_trg_bonus_draw_prizes_guard': 'Призы меняются, только пока розыгрыш DRAFT; приз нельзя перенести в другой '
                                      'розыгрыш.',
    'ti_trg_bonus_draw_winners_guard': 'Победителей не удаляют; меняются только поля выплаты (`payout_status`, '
                                       '`paid_*`, `payout_ref`).',
}

GROUPS = [
    ('Курсы валют', 'Курс ЦБ нужен для цены карты и для пересчёта скидки в $. Курсы загружает cron `TiCurrencyLoad`.',
     ['ti_currency_rates_load_cbu', 'ti_currency_rate']),
    ('Карты', 'Заказ, активация, начисления и сгорания. Остаток карты — сумма журнала `ti_bonus_card_ledger`, '
              'в `ti_bonus_cards` — кеш.',
     ['ti_bonus_card_quote', 'ti_bonus_card_order', 'ti_bonus_card_activate', 'ti_bonus_card_cancel',
      'ti_bonus_card_revoke', 'ti_bonus_card_process', 'ti_bonus_cards_process_due', 'ti_bonus_user_cards',
      'ti_bonus_lock_user_cards', 'ti_bonus_card_number_new', 'ti_bonus_luhn_digit', 'ti_bonus_next_burn',
      'ti_bonus_add_interval']),
    ('Скидки', 'Резерв средств карт под платёж объекту, подтверждение, снятие резерва и возврат.',
     ['ti_bonus_discount_calc', 'ti_bonus_discount_apply', 'ti_bonus_discount_confirm', 'ti_bonus_discount_release',
      'ti_bonus_discount_refund', 'ti_bonus_debit_cards', 'ti_bonus_credit_back']),
    ('Платежи и сверка', 'Реакция на статус платежа RealPay и cron-сверка `TiBonusSync`.',
     ['ti_bonus_on_payment_status', 'ti_bonus_sync']),
    ('Фонды', 'Взносы в призовые фонды и ручные движения.',
     ['ti_bonus_fund_contribute', 'ti_bonus_fund_adjust']),
    ('Розыгрыши', 'Создание, фиксация, проведение по ответу random.org, цепочка хешей, выплаты.',
     ['ti_bonus_draw_create', 'ti_bonus_draw_create_daily', 'ti_bonus_draw_set_prizes', 'ti_bonus_draw_freeze',
      'ti_bonus_draw_prepare', 'ti_bonus_draw_finish', 'ti_bonus_draw_run', 'ti_bonus_draw_cancel',
      'ti_bonus_draw_entries_hash', 'ti_bonus_draw_payload', 'ti_bonus_draw_chain_check', 'ti_bonus_winner_paid']),
    ('Cron ежедневных розыгрышей', 'Вызывает `POST v1/ti/bonus/draws/daily` (задача `TiBonusDrawsDaily`).',
     ['ti_bonus_draw_daily_next', 'ti_bonus_draw_daily_finish', 'ti_bonus_draw_auto_error']),
    ('API приложения', 'Вызывают эндпоинты приложения (`bearer`); `p_user_id` — из токена.',
     ['ti_bonus_app_card_types', 'ti_bonus_app_my_cards', 'ti_bonus_app_card_history', 'ti_bonus_app_draws',
      'ti_bonus_app_discount', 'ti_bonus_app_discount_apply', 'ti_bonus_app_card_buy']),
    ('Callback-и RealPay кассы Realsoft', 'Платежи за карты. Отвечают как боевые `v1/real-pay/callback/*`, но видят '
                                          'только платежи за карты.',
     ['ti_bonus_rp_info', 'ti_bonus_rp_payment', 'ti_bonus_rp_check_status', 'ti_bonus_rp_cancel',
      'ti_bonus_rp_reconciliation', 'ti_bonus_rp_tx_json', 'ti_bonus_rp_card_payment', 'ti_bonus_rp_fail']),
    ('Админка', 'Первая строка каждой функции `ti_bonus_admin_*` — `ti_bonus_admin_check`: доступ только '
                'пользователям из `ti_bonus_admins`.',
     ['ti_bonus_is_admin', 'ti_bonus_admin_check', 'ti_bonus_admin_draws', 'ti_bonus_admin_draw',
      'ti_bonus_admin_draw_create', 'ti_bonus_admin_draw_prizes', 'ti_bonus_admin_draw_prepare',
      'ti_bonus_admin_draw_finish', 'ti_bonus_admin_draw_cancel', 'ti_bonus_admin_fund', 'ti_bonus_admin_fund_ledger',
      'ti_bonus_admin_fund_adjust', 'ti_bonus_admin_winners', 'ti_bonus_admin_winner_paid', 'ti_bonus_admin_errors',
      'ti_bonus_admin_health', 'ti_bonus_draw_rows']),
    ('Помощники', 'Настройки, единицы, разбор параметров запросов, переводы, имена.',
     ['ti_bonus_setting', 'ti_bonus_to_sum', 'ti_bonus_to_tiyin', 'ti_bonus_tr', 'ti_bonus_user_info',
      'ti_bonus_mask_name', 'ti_bonus_parse_amounts', 'ti_bonus_parse_date', 'ti_bonus_try_jsonb', 'ti_bonus_try_uuid',
      'ti_bonus_try_tiyin', 'ti_bonus_try_page', 'ti_bonus_try_timestamp']),
    ('Триггерные', 'Функции триггеров; сами триггеры — [03-Триггеры-и-представления](03-Триггеры-и-представления.md).',
     ['ti_bonus_trg_payment_status', 'ti_bonus_trg_place_discount_history', 'ti_bonus_trg_append_only',
      'ti_bonus_trg_draws_guard', 'ti_bonus_trg_prizes_guard', 'ti_bonus_trg_winners_guard']),
]

API_GROUPS = [('Bonus cards app (Mutalib)', 'Приложение', 'Токен пользователя (`bearer`), `$user.id` — из него.'),
              ('Bonus cards RealPay (Mutalib)', 'Callback-и RealPay кассы Realsoft',
               'Вызывает RealPay (`basic` — пользователь платформы, как у боевых callback-ов).'),
              ('Bonus cards (Mutalib)', 'Cron', 'Вызывают задачи cron платформы (`basic`).'),
              ('Bonus cards admin (Mutalib)', 'Админка',
               'Токен пользователя (`bearer`); доступ — только пользователям из `ti_bonus_admins`.')]

PARAM = {
    'code': 'тип карты: X2, X5, X10', 'referrer_id': 'кто привёл: id пользователя, необязательно',
    'locale': 'язык ответа: uz, ru, en', 'place_id': 'объект: `places.id`', 'amount': 'сумма, тийины',
    'payment_id': 'платёж: `realpay_transaction.id`', 'card_id': 'одна карта, необязательно',
    'page': 'страница, с 1', 'size': 'размер страницы', 'id': 'id розыгрыша (или победителя у winner/paid)',
    'audience': 'TOURIST или OBJECT', 'kind': 'DAILY или PERIOD', 'winners': '`true` — только с победителями',
    'status': 'статус', 'limit': 'сколько строк', 'offset': 'сколько пропустить',
    'date_from': 'дата: 2026-11-01 или 01.11.2026', 'date_to': 'дата, включительно',
    'prizes': 'призы, $: [10, 5, 1] или «10, 5, 1»', 'title': 'название', 'reason': 'причина, обязательно',
    'fund': 'TOURIST или OBJECT', 'amount_usd': 'сумма, $: плюс — пополнение, минус — списание',
    'comment': 'пояснение, обязательно', 'op_type': 'тип движения', 'payout_status': 'PENDING, PAID или CANCELLED',
    'paid_amount': 'сколько выплачено', 'paid_currency': 'валюта выплаты', 'paid_rate': 'курс, необязательно',
    'payout_ref': 'номер платёжки, необязательно', 'transaction_id': 'id транзакции RealPay',
    'time': 'время RealPay: 2026-12-02 12:00:00', 'kassa_id': 'касса RealPay',
    'description': 'текст RealPay', 'payment_type': 'способ оплаты RealPay',
    'body.payment_id': 'наш `payment_id` из реквизитов кассы', 'from_date': 'начало периода', 'to_date': 'конец периода',
}
STATUS_PARAM = {'v1/ti/bonus/admin/draws': 'статус розыгрыша: DRAFT, FROZEN, DONE, CANCELLED',
                'v1/ti/real-pay/callback/payment': 'IN_PROGRESS, SUCCESS или ERROR'}
CRON_HUMAN = {'*/10 * * * *': 'каждые 10 минут', '15 */3 * * *': 'в 15 минут каждого третьего часа (00:15, 03:15, …)'}
STOP = {'JSON', 'SQL', 'API', 'URL', 'UTC', 'HTTP', 'HTTPS', 'SDK', 'GET', 'POST', 'PUT', 'ID', 'UUID', 'ISO', 'CBU'}

# ---------------------------------------------------------------------------------------------------------
# База и файлы
# ---------------------------------------------------------------------------------------------------------


def q(db, sql):
    r = subprocess.run([PSQL, '-X', '-q', '-At', '-v', 'ON_ERROR_STOP=1', '-d', db], input=sql.encode('utf-8'),
                       env=ENV, capture_output=True)
    if r.returncode != 0:
        sys.exit(db + ': ' + r.stderr.decode('utf-8', 'replace')[-800:])
    out = r.stdout.decode('utf-8').strip()
    return json.loads(out) if out else []


def module_file(name):
    """Файл модуля; пустой в рабочей копии — из последнего коммита."""
    text = open(os.path.join(MOD, name), encoding='utf-8').read()
    if not text.strip():
        r = subprocess.run(['git', '-C', REPO, 'show', 'HEAD:%s/%s' % (REL, name)], capture_output=True)
        text = r.stdout.decode('utf-8') if r.returncode == 0 else ''
    return text


TABLES = q(MS, r"""
select coalesce(json_agg(t order by t ->> 'name'), '[]')
from (select json_build_object(
                     'name', c.relname, 'kind', c.relkind, 'comment', obj_description(c.oid, 'pg_class'),
                     'owner', pg_get_userbyid(c.relowner),
                     'viewdef', case when c.relkind = 'v' then pg_get_viewdef(c.oid, true) end,
                     'columns', (select json_agg(json_build_object(
                                         'name', a.attname, 'type', format_type(a.atttypid, a.atttypmod),
                                         'notnull', a.attnotnull, 'default', pg_get_expr(d.adbin, d.adrelid),
                                         'generated', a.attgenerated, 'comment', col_description(c.oid, a.attnum))
                                                 order by a.attnum)
                                 from pg_attribute a
                                          left join pg_attrdef d on d.adrelid = a.attrelid and d.adnum = a.attnum
                                 where a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped),
                     'constraints', (select json_agg(json_build_object('name', k.conname, 'type', k.contype,
                                                                       'def', pg_get_constraintdef(k.oid),
                                                                       'cols', (select json_agg(a.attname)
                                                                                from pg_attribute a
                                                                                where a.attrelid = k.conrelid
                                                                                  and a.attnum = any (k.conkey)),
                                                                       'ref', k.confrelid::regclass::text)
                                                     order by k.contype desc, k.conname)
                                     from pg_constraint k where k.conrelid = c.oid),
                     'indexes', (select json_agg(json_build_object('name', i.relname, 'def', pg_get_indexdef(x.indexrelid))
                                                 order by i.relname)
                                 from pg_index x join pg_class i on i.oid = x.indexrelid
                                 where x.indrelid = c.oid
                                   and not exists (select 1 from pg_constraint k where k.conindid = x.indexrelid
                                                                                   and k.conrelid = c.oid))) t
      from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where n.nspname = 'project' and c.relkind in ('r', 'p', 'v') and c.relname like 'ti\_bonus\_%'
         or n.nspname = 'project' and c.relname = 'ti_currency_rates') s;
""")
FUNCS = q(MS, r"""
select coalesce(json_agg(json_build_object(
        'name', p.proname, 'args', pg_get_function_arguments(p.oid), 'result', pg_get_function_result(p.oid),
        'lang', l.lanname, 'volatility', p.provolatile, 'secdef', p.prosecdef, 'retset', p.proretset,
        'comment', obj_description(p.oid, 'pg_proc'), 'owner', pg_get_userbyid(p.proowner), 'src', p.prosrc)
                         order by p.proname), '[]')
from pg_proc p
         join pg_namespace n on n.oid = p.pronamespace
         join pg_language l on l.oid = p.prolang
where n.nspname = 'project' and (p.proname like 'ti\_bonus\_%' or p.proname like 'ti\_currency\_%');
""")
TRIGGERS = q(MS, r"""
select coalesce(json_agg(json_build_object('name', t.tgname, 'table', c.relname, 'def', pg_get_triggerdef(t.oid, true),
                                           'func', p.proname, 'enabled', t.tgenabled) order by c.relname, t.tgname), '[]')
from pg_trigger t
         join pg_class c on c.oid = t.tgrelid
         join pg_proc p on p.oid = t.tgfoid
where not t.tgisinternal and p.proname like 'ti\_bonus\_%';
""")
EXT_COLS = q(MS, r"""
select coalesce(json_agg(json_build_object('table', c.relname, 'name', a.attname, 'type', format_type(a.atttypid, a.atttypmod),
                                           'notnull', a.attnotnull, 'comment', col_description(c.oid, a.attnum))
                         order by c.relname, a.attnum), '[]')
from pg_attribute a
         join pg_class c on c.oid = a.attrelid
         join pg_namespace n on n.oid = c.relnamespace
where n.nspname = 'project' and c.relname in ('places', 'realpay_transaction', 'merchant')
  and a.attnum > 0 and not a.attisdropped;
""")
SETTINGS = q(MS, r"""
select coalesce(json_agg(json_build_object('code', code, 'comment', comment,
                                           'value', case when code in ('card_kassa_id', 'daily_draws') then value end,
                                           'empty', coalesce(value, '') = '') order by code), '[]')
from project.ti_bonus_settings;
""")
CARD_TYPES = q(MS, "select coalesce(json_agg(to_jsonb(t) order by t.sort_order, t.code), '[]') "
                   "from project.ti_bonus_card_types t;")
ENDPOINTS = q(PL, r"""
select coalesce(json_agg(json_build_object(
        'id', e.id, 'method', e.method, 'path', e.path, 'auth', e.auth_handler, 'tx', e.has_transaction,
        'group', e.group_by, 'note', e.note, 'state', e.state,
        'stages', (select json_agg(json_build_object(
                                   'sort', s.sort_order, 'alias', s.alias, 'handler', s.handler, 'state', s.state,
                                   'cond', s.access_condition, 'sql', s.attributes ->> 'sql',
                                   'js', s.attributes ->> 'js_eval', 'type', s.attributes ->> 'sql_result_type',
                                   'url', s.attributes ->> 'resource_url', 'http_method', s.attributes ->> 'http_method',
                                   'http_body', s.attributes ->> 'request_body') order by s.sort_order)
                   from api_stages s where s.endpoint_id = e.id)) order by e.path, e.method), '[]')
from api_endpoints e
where """ + API_WHERE + ";")
CRON = q(PL, r"""
select coalesce(json_agg(json_build_object('id', id, 'name', name, 'cron', cron_expression, 'url', url,
                                           'methods', methods, 'state', state) order by name, id), '[]')
from cron_schedules where name like 'Ti%';
""")

# комментарии над create ... в SQL-файлах; последний файл — текущая версия
DEFS = {'function': {}, 'table': {}, 'view': {}, 'trigger': {}}
CREATE = re.compile(r'^create\s+(?:or\s+replace\s+)?(function|table|trigger|view)\s+(?:if\s+not\s+exists\s+)?'
                    r'(?:project\.)?(\w+)', re.I)
for fn in MIGRATIONS:
    lines = module_file(fn).split('\n')
    for i, line in enumerate(lines):
        m = CREATE.match(line)
        if not m:
            continue
        j, block = i - 1, []
        while j >= 0 and lines[j].startswith('--') and not re.match(r'^--\s*=+\s*$', lines[j]):
            block.insert(0, lines[j][2:].strip())
            j -= 1
        entry = {'file': fn, 'line': i + 1, 'comment': '\n'.join(block)}
        if m.group(1).lower() == 'view':  # текст вью — как написан в миграции, а не как его печатает pg
            k = i
            while k < len(lines) - 1 and not lines[k].rstrip().endswith(';'):
                k += 1
            entry['text'] = '\n'.join(lines[i:k + 1])
        DEFS[m.group(1).lower()].setdefault(m.group(2), []).append(entry)
P_TEXT = {fn: module_file(fn) for fn in PLATON}

# ---------------------------------------------------------------------------------------------------------
# Текст
# ---------------------------------------------------------------------------------------------------------

TOKEN = re.compile(r"(?<![\w./`\\])(v\d/[\w/\-]+[\w]|[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?:\.[a-z_][a-z0-9_]*)?(?:\(\))?|"
                   r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*)(?![\w`])")


def code_tokens(s):
    def rep(m):
        t = m.group(1)
        if re.fullmatch(r'[A-Z][A-Z0-9_]*', t) and (len(t) < 3 or t in STOP or re.fullmatch(r'X\d+', t)):
            return t
        return '`' + t + '`'
    out = []
    for k, part in enumerate(re.split(r'(`[^`]*`)', s)):
        out.append(part if k % 2 else TOKEN.sub(rep, part))
    return ''.join(out)


def esc(s):
    s = re.sub(r'(?<!`)\*', r'\\*', s)
    return re.sub(r'<(?=[A-Za-zА-Яа-я])', '&lt;', s)


def prose(text):
    """Комментарий SQL → абзацы Markdown: строки склеиваются, разрыв — после «:» или «;» в конце строки."""
    lines = [re.sub(r'\s+', ' ', x).strip() for x in (text or '').split('\n')]
    paras, cur = [], ''
    for k, line in enumerate(lines):
        if not line:
            if cur:
                paras.append(cur)
            cur = ''
            continue
        cur = (cur + ' ' + line).strip()
        if cur.endswith((':', ';')):
            paras.append(cur)
            cur = ''
    if cur:
        paras.append(cur)
    if paras and not paras[-1].endswith(('.', '!', '?', ':', ';')):
        paras[-1] += '.'
    return '\n\n'.join(code_tokens(esc(p)) for p in paras)


def cell(s):
    return code_tokens(esc(re.sub(r'\s+', ' ', s or '').strip())).replace('|', '\\|')


def ty(s):
    s = s.replace('character varying', 'varchar').replace('timestamp with time zone', 'timestamptz')
    return s.replace('timestamp without time zone', 'timestamp').replace('character(', 'char(')


def clean_expr(s):
    s = re.sub(r"\('((?:[^']|'')*)'::character varying\)::text", r"'\1'", s)
    s = re.sub(r"'((?:[^']|'')*)'::(?:character varying|text|interval|numeric|date)(?:::text)?", r"'\1'", s)
    s = re.sub(r"\((\w+)\)::(?:text|numeric|integer|bigint)", r"\1", s)
    s = re.sub(r"\((-?\d+(?:\.\d+)?)\)::numeric", r"\1", s)
    s = re.sub(r"::(?:text|character varying|numeric|integer|bigint|smallint)\b", "", s)
    s = re.sub(r"(\w+) = ANY \(ARRAY\[([^\]]*)\]\)", r"\1 in (\2)", s)
    s = re.sub(r"(\w+) <> ALL \(ARRAY\[([^\]]*)\]\)", r"\1 not in (\2)", s)
    return unwrap(re.sub(r'\s+', ' ', s).strip())


def unwrap(s):
    while s.startswith('(') and s.endswith(')'):
        depth = 0
        for k, ch in enumerate(s):
            depth += ch == '('
            depth -= ch == ')'
            if depth == 0 and k < len(s) - 1:
                return s
        s = s[1:-1].strip()
    return s


def default(c):
    d = c['default']
    if d is None:
        return ''
    if c.get('generated') == 's':
        return 'вычисляется: `%s`' % clean_expr(d)
    return '`%s`' % clean_expr(d)


def split_args(a):
    return [x.strip() for x in re.split(r',\s(?=(?:OUT\s+|INOUT\s+)?[a-z_][a-z0-9_]*\s)', a)] if a else []


def fmt_arg(a):
    a = re.sub(r"\s+DEFAULT\s+NULL::[\w\s\[\]]+$", " = null", a)
    a = re.sub(r"\s+DEFAULT\s+'([^']*)'::[\w\s]+$", r" = '\1'", a)
    a = re.sub(r"\s+DEFAULT\s+", " = ", a)
    return ty(a)


def strip_sql(s):
    out, i, n = [], 0, len(s)
    while i < n:
        if s[i] == "'":
            j = i + 1
            while j < n:
                if s[j] == "'":
                    if j + 1 < n and s[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            out.append("''")
            i = j + 1
        elif s.startswith('--', i):
            j = s.find('\n', i)
            i = n if j < 0 else j
        elif s.startswith('/*', i):
            j = s.find('*/', i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(s[i])
            i += 1
    return ''.join(out)


def flink(name, here=False):
    return '[`%s`](%s#%s)' % (name, '' if here else '02-Функции.md', name)


def tlink(name, here=False):
    return '[`%s`](%s#%s)' % (name, '' if here else '01-Таблицы.md', name)


def olink(name):
    """Таблица или вью из «Пишет / Читает»: таблицы описаны в 01, вью — в 03, чужие — без ссылки."""
    if name in TB and TB[name]['kind'] == 'v':
        return '[`%s`](03-Триггеры-и-представления.md#%s)' % (name, name)
    return tlink(name) if name in LINKED else '`%s`' % name


def short_file(fn):
    return fn.split('-')[0]


def write(name, text):
    path = os.path.join(OUT, name)
    open(path, 'w', encoding='utf-8', newline='\n').write(text.rstrip() + '\n')
    print('wrote', name, len(text.split('\n')), 'lines')

# ---------------------------------------------------------------------------------------------------------
# Перекрёстные ссылки
# ---------------------------------------------------------------------------------------------------------


FN = {f['name']: f for f in FUNCS}
TB = {t['name']: t for t in TABLES}
LINKED = set(TB) | {'places', 'realpay_transaction', 'merchant'}  # у кого есть раздел в 01
assigned = [n for _, _, names in GROUPS for n in names]
missing, extra = sorted(set(FN) - set(assigned)), sorted(set(assigned) - set(FN))
dup = sorted(n for n, k in collections.Counter(assigned).items() if k > 1)
if missing or extra or dup:
    sys.exit('группы функций не сходятся: нет в группах %s, нет в базе %s, дважды %s' % (missing, extra, dup))

calls, callers = {}, collections.defaultdict(set)
writes, reads = {}, {}
for f in FUNCS:
    s = strip_sql(f['src'])
    calls[f['name']] = sorted(set(re.findall(r'\b(ti_\w+)\s*\(', s)) & set(FN) - {f['name']})
    for c in calls[f['name']]:
        callers[c].add(('f', f['name']))
    w = set()
    for pat in (r'insert\s+into\s+(?:project|auth)\.(\w+)', r'update\s+(?:project|auth)\.(\w+)',
                r'delete\s+from\s+(?:project|auth)\.(\w+)'):
        w |= set(re.findall(pat, s, re.I))
    writes[f['name']] = sorted(w)
    reads[f['name']] = sorted(set(re.findall(r'(?:from|join)\s+(?:project|auth)\.(\w+)\b(?!\s*\()', s, re.I)) - set(FN))

ep_funcs = {}
for e in ENDPOINTS:
    used = []
    for st in e['stages'] or []:
        for n in re.findall(r'\b(ti_\w+)\s*\(', (st['sql'] or '') + (st['js'] or '')):
            if n in FN and n not in used:
                used.append(n)
    ep_funcs[(e['method'], e['path'])] = used
    for n in used:
        callers[n].add(('e', '%s %s' % (e['method'], e['path'])))
for t in TRIGGERS:
    callers[t['func']].add(('t', t['name']))

trg_by_table = collections.defaultdict(list)
for t in TRIGGERS:
    trg_by_table[t['table']].append(t)
table_writers, table_readers = collections.defaultdict(set), collections.defaultdict(set)
for n in FN:
    for t in writes[n]:
        table_writers[t].add(n)
    for t in reads[n]:
        table_readers[t].add(n)


def top_split(s):
    parts, depth, cur = [], 0, ''
    for ch in s:
        depth += ch == '('
        depth -= ch == ')'
        if ch == ',' and depth == 0:
            parts.append(cur)
            cur = ''
        else:
            cur += ch
    return parts + [cur]


def written_cols(table):
    """Какие колонки таблицы функции модуля вставляют (insert) и меняют (update ... set)."""
    out = {}
    for n, f in FN.items():
        s = strip_sql(f['src'])
        cols = []
        for m in re.finditer(r'insert\s+into\s+(?:project\.)%s\s*\(([^)]*)\)' % table, s, re.I):
            cols += [c.strip() for c in m.group(1).split(',')]
        for m in re.finditer(r'update\s+(?:project\.)%s\b(?:\s+\w+)?\s+set\s+(.*?)(?:\bwhere\b|\breturning\b|;|$)'
                             % table, s, re.I | re.S):
            for part in top_split(m.group(1)):
                mm = re.match(r'\s*(\w+)\s*=', part)
                if mm:
                    cols.append(mm.group(1))
        if cols:
            out[n] = sorted(set(cols))
    return out


def ep_file(path):
    for fn, text in P_TEXT.items():
        if "'%s'" % path in text:
            return short_file(fn)
    return '?'


cron_by_url = collections.defaultdict(list)
for c in CRON:
    cron_by_url[c['url']].append(c)

src = 'microservice — %s, platon — %s' % (MS, PL)
os.makedirs(OUT, exist_ok=True)

# ---------------------------------------------------------------------------------------------------------
# 01 — таблицы
# ---------------------------------------------------------------------------------------------------------

L = ['# Бонусные карты — таблицы', '', HEADER.format(src=src),
     'База `microservice`, схема `project`, владелец объектов — роль `project`. Суммы карт и фондов — в $, цены и '
     'скидки в `ti_bonus_*` — в сумах, `realpay_transaction.amount` — в тийинах (1 сум = 100 тийинов). Время — '
     '`timestamptz`, дни считаются по Ташкенту. Колонки `state`, `version`, `created_*`, `updated_*`, `update_id`, '
     '`attributes` — стандартные поля платформы.', '']
real = [t for t in TABLES if t['kind'] != 'v']
L += ['| Таблица | Что хранит | Создана |', '|---|---|---|']
for t in real:
    d = DEFS['table'].get(t['name'], [{}])
    L.append('| %s | %s | %s |' % (tlink(t['name'], True), cell(t['comment']), short_file(d[0].get('file', '?'))))
L += ['', 'Представления — в [03-Триггеры-и-представления](03-Триггеры-и-представления.md).', '',
      '## Связи', '', 'Внешние ключи. `user_id` ссылается на пользователей платформы без внешнего ключа.', '',
      '```mermaid', 'erDiagram']
for t in real:
    for k in t['constraints'] or []:
        if k['type'] != 'f':
            continue
        parent = k['ref'].replace('project.', '')
        nn = all(c['notnull'] for c in t['columns'] if c['name'] in (k['cols'] or []))
        L.append('    %s %s %s : "%s"' % (parent, '||--o{' if nn else '|o--o{', t['name'], ', '.join(k['cols'])))
L += ['```', '']

KIND = {'p': 'первичный ключ', 'u': 'уникальность', 'f': 'внешний ключ', 'c': 'проверка'}
for t in real:
    d = DEFS['table'].get(t['name'], [{}])
    L += ['## %s' % t['name'], '', prose(t['comment']), '',
          'Создана: `%s`, строка %s. Владелец — `%s`.' % (d[0].get('file', '?'), d[0].get('line', '?'), t['owner']), '',
          '| Колонка | Тип | Обяз. | По умолчанию | Описание |', '|---|---|---|---|---|']
    for c in t['columns']:
        note = c['comment'] or COL.get(t['name'] + '.' + c['name']) or COL.get(c['name'], '')
        L.append('| `%s` | `%s` | %s | %s | %s |' % (c['name'], ty(c['type']), 'да' if c['notnull'] else '',
                                                     default(c).replace('|', '\\|'), cell(note)))
    L += ['', '**Ограничения**', '']
    for k in t['constraints'] or []:
        if k['type'] == 'f':
            parent = k['ref'].replace('project.', '')
            target = tlink(parent, True) if parent in LINKED else '`%s`' % parent
            body = '%s → %s' % (', '.join('`%s`' % x for x in k['cols']), target)
            if 'ON DELETE CASCADE' in k['def']:
                body += ', при удалении объекта строки удаляются'
        elif k['type'] in ('p', 'u'):
            body = ', '.join('`%s`' % x for x in k['cols'])
        else:
            body = '`%s`' % clean_expr(k['def'][len('CHECK '):]).replace('|', '\\|')
        L.append('- %s: %s' % (KIND.get(k['type'], k['type']), body))
    if t['indexes']:
        L += ['', '**Индексы**', '']
        for i in t['indexes']:
            m = re.match(r'CREATE (UNIQUE )?INDEX (\w+) ON [\w.]+ USING (\w+) \((.*?)\)(?: WHERE \((.*)\))?$', i['def'])
            if not m:
                L.append('- `%s`' % i['def'])
                continue
            line = '- `%s` — (%s)%s' % (m.group(2), m.group(4), ', уникальный' if m.group(1) else '')
            if m.group(5):
                line += ', только где `%s`' % clean_expr(m.group(5)).replace('|', '\\|')
            L.append(line)
    if trg_by_table.get(t['name']):
        L += ['', '**Триггеры:** ' + ', '.join('[`%s`](03-Триггеры-и-представления.md#%s)' % (x['name'], x['name'])
                                             for x in trg_by_table[t['name']])]
    w = sorted(table_writers.get(t['name'], ()))
    r = sorted(table_readers.get(t['name'], set()) - set(w))
    L += ['', '**Пишут:** ' + (', '.join(flink(x) for x in w) or '—'),
          '', '**Только читают:** ' + (', '.join(flink(x) for x in r) or '—'), '']

L += ['## Существующие таблицы платформы', '',
      'Модуль добавил одну колонку в `places` и два триггера; остальное только читает или пишет через функции.', '']
for name, intro in [('places', 'Объекты. Модуль добавил `card_discount_max_usd`; процент скидки держателям карт — '
                               'существующая `card_discount_percentage`. Триггер истории — '
                               '[`ti_trg_bonus_place_discount_history`](03-Триггеры-и-представления.md'
                               '#ti_trg_bonus_place_discount_history).'),
                    ('realpay_transaction', 'Платежи RealPay. `amount` — в тийинах. Платёж за карту создаёт '
                                            '`ti_bonus_app_card_buy`, скидка уменьшает `amount` до суммы к оплате. '
                                            'Смену `status` ловит [`ti_trg_bonus_payment_status`]'
                                            '(03-Триггеры-и-представления.md#ti_trg_bonus_payment_status).'),
                    ('merchant', 'Кассы RealPay объектов. По `kassa_id` из настройки `card_kassa_id` находится касса '
                                 'карт, её мерчант и объект; `spic`, `package_code`, `vat_percent` идут в чек.')]:
    cols = [c for c in EXT_COLS if c['table'] == name]
    L += ['### %s' % name, '', intro, '']
    if name == 'places':
        c = next(x for x in cols if x['name'] == 'card_discount_max_usd')
        L += ['| Колонка | Тип | Описание |', '|---|---|---|',
              '| `card_discount_max_usd` | `%s` | %s |' % (ty(c['type']), cell(c['comment'])), '']
    wc = written_cols(name)
    if wc:
        L += ['Модуль пишет колонки: ' + '; '.join('%s — `%s`' % (flink(f), '`, `'.join(cs))
                                                   for f, cs in sorted(wc.items())) + '.', '']
    L += ['**Пишут:** ' + (', '.join(flink(x) for x in sorted(table_writers.get(name, ()))) or '—'), '',
          '**Читают:** ' + (', '.join(flink(x) for x in sorted(table_readers.get(name, set()) -
                                                                 table_writers.get(name, set()))) or '—'), '']
others = sorted(t for t in set(table_writers) | set(table_readers)
                if t not in TB and t not in ('places', 'realpay_transaction', 'merchant'))
for name in others:
    L.append('- `%s` — читают %s' % (name, ', '.join(flink(x) for x in sorted(table_readers.get(name, ())))))
L += ['', '## Справочные данные', '', '### Типы карт (`ti_bonus_card_types`)', '',
      '| Код | Название (ru) | Цена | Всего | Сразу | Начисление | Сгорание | В фонд туристов | В фонд объектов | В продаже |',
      '|---|---|---|---|---|---|---|---|---|---|']
for c in CARD_TYPES:
    L.append('| %s | %s | $%g | $%g | $%g | +$%g / %s | $%g / %s | %g | %g | %s |' % (
        c['code'], c['name_ru'], c['price_usd'], c['total_usd'], c['initial_usd'], c['accrual_usd'],
        c['accrual_interval'], c['burn_usd'], c['burn_interval'], c['fund_tourist_rate'], c['fund_object_rate'],
        'да' if c['is_on_sale'] else 'нет'))
L += ['', '### Настройки (`ti_bonus_settings`)', '', '| Код | Что это | Значение на копии |', '|---|---|---|']
for s in SETTINGS:
    val = '`%s`' % s['value'] if s['value'] else ('пусто' if s['empty'] else 'задано, не показывается')
    L.append('| `%s` | %s | %s |' % (s['code'], cell(s['comment']), val))
write('01-Таблицы.md', '\n'.join(L))

# ---------------------------------------------------------------------------------------------------------
# 02 — функции
# ---------------------------------------------------------------------------------------------------------

VOL = {'s': 'STABLE', 'v': 'VOLATILE', 'i': 'IMMUTABLE'}
L = ['# Бонусные карты — функции', '', HEADER.format(src=src),
     'Все функции — в схеме `project`, владелец `project`, `SECURITY INVOKER`: работают с правами того, кто вызвал '
     '(у platon это пользователь источника данных). «Вызывает» и «Пишет / читает» найдены по тексту функции.', '',
     '> [!warning] Не вызывать из приложения', '> `ti_bonus_card_activate`, `_card_cancel`, `_card_revoke`, '
     '`_card_process`, `ti_bonus_discount_apply`, `_confirm`, `_release`, `_refund` вызывают только триггер, cron и '
     'админка. Приложению — только `ti_bonus_app_*`: они проверяют владельца по токену.', '']
for title, intro, names in GROUPS:
    L.append('- [%s](#%s) — %s' % (title, title.replace(' ', '%20'), ', '.join('`%s`' % n for n in names)))
L.append('')
for title, intro, names in GROUPS:
    L += ['## %s' % title, '', intro, '']
    for n in names:
        f = FN[n]
        d = DEFS['function'][n]
        args = split_args(f['args'])
        ins = [fmt_arg(a) for a in args if not a.startswith('OUT ')]
        outs = [ty(a[4:]) for a in args if a.startswith('OUT ')]
        res = f['result']
        if res.startswith('TABLE('):
            cols = split_args(res[6:-1])
            res_txt = 'таблица: ' + ', '.join('`%s`' % ty(c) for c in cols)
        elif res.startswith('SETOF '):
            res_txt = 'строки ' + tlink(res[6:].replace('project.', '')) if res[6:].replace('project.', '') in TB \
                else 'строки `%s`' % res[6:]
        elif res == 'record' and outs:
            res_txt = 'запись: ' + ', '.join('`%s`' % o for o in outs)
        elif res == 'trigger':
            res_txt = 'триггерная функция'
        elif res == 'void':
            res_txt = 'ничего'
        else:
            res_txt = '`%s`' % ty(res)
        L += ['### %s' % n, '', '```sql', '%s(%s)' % (n, ', '.join(ins)), '```', '']
        text = FUNC_NOTE.get(n) or f['comment'] or d[-1]['comment']
        L += [prose(text) if n not in FUNC_NOTE else FUNC_NOTE[n], '']
        L.append('- **Возвращает:** ' + res_txt)
        L.append('- **Вид:** %s, %s' % (f['lang'], VOL[f['volatility']]) + (', SECURITY DEFINER' if f['secdef'] else ''))
        hist = ' → '.join('`%s`' % x['file'] for x in d)
        L.append('- **Где:** %s, строка %s' % (hist, d[-1]['line']) + (' (текущая версия — в последнем)' if len(d) > 1 else ''))
        if calls[n]:
            L.append('- **Вызывает:** ' + ', '.join(flink(x, True) for x in calls[n]))
        by = sorted(callers.get(n, ()))
        if by:
            parts = []
            for kind, who in by:
                if kind == 'f':
                    parts.append(flink(who, True))
                elif kind == 'e':
                    parts.append('эндпоинт `%s`' % who)
                else:
                    parts.append('триггер [`%s`](03-Триггеры-и-представления.md#%s)' % (who, who))
            L.append('- **Вызывают:** ' + ', '.join(parts))
        if writes[n]:
            L.append('- **Пишет:** ' + ', '.join(olink(x) for x in writes[n]))
        rr = [x for x in reads[n] if x not in writes[n]]
        if rr:
            L.append('- **Читает:** ' + ', '.join(olink(x) for x in rr))
        L.append('')
write('02-Функции.md', '\n'.join(L))

# ---------------------------------------------------------------------------------------------------------
# 03 — триггеры и представления
# ---------------------------------------------------------------------------------------------------------

L = ['# Бонусные карты — триггеры и представления', '', HEADER.format(src=src),
     '| Триггер | Таблица | Когда | Функция |', '|---|---|---|---|']
for t in TRIGGERS:
    m = re.search(r'(BEFORE|AFTER) (.+?) ON', t['def'])
    L.append('| [`%s`](#%s) | %s | %s | %s |' % (t['name'], t['name'],
                                                tlink(t['table']) if t['table'] in LINKED else '`%s`' % t['table'],
                                                (m.group(1) + ' ' + m.group(2)) if m else '', flink(t['func'])))
L.append('')
for t in TRIGGERS:
    d = DEFS['trigger'].get(t['name'], [{}])
    L += ['## %s' % t['name'], '', TRG_NOTE.get(t['name'], ''), '', '```sql', t['def'].replace(' ON ', '\n    ON ')
          .replace(' FOR EACH', '\n    FOR EACH').replace(' WHEN', '\n    WHEN').replace(' EXECUTE', '\n    EXECUTE'),
          '```', '', '- **Функция:** ' + flink(t['func']),
          '- **Где:** `%s`, строка %s' % (d[0].get('file', '?'), d[0].get('line', '?')),
          '- **Включён:** ' + ('да' if t['enabled'] == 'O' else 'нет (%s)' % t['enabled']), '']
L += ['# Представления', '']
for t in [x for x in TABLES if x['kind'] == 'v']:
    d = DEFS['view'].get(t['name'], [{}])
    L += ['## %s' % t['name'], '', prose(t['comment']), '',
          'Создано: `%s`, строка %s.' % (d[0].get('file', '?'), d[0].get('line', '?')), '',
          '| Колонка | Тип | Описание |', '|---|---|---|']
    for c in t['columns']:
        L.append('| `%s` | `%s` | %s |' % (c['name'], ty(c['type']),
                                          cell(c['comment'] or COL.get(t['name'] + '.' + c['name'], ''))))
    L += ['', '```sql', (d[-1].get('text') or t['viewdef']).strip(), '```', '']
    readers = sorted(table_readers.get(t['name'], ()))
    if readers:
        L += ['**Читают:** ' + ', '.join(flink(x) for x in readers), '']
write('03-Триггеры-и-представления.md', '\n'.join(L))

# ---------------------------------------------------------------------------------------------------------
# 04 — API и cron
# ---------------------------------------------------------------------------------------------------------

L = ['# Бонусные карты — API в platon и cron', '', HEADER.format(src=src),
     'Адрес на сервере — `https://easy-trip.com/endpoint/api/` + путь. Подстановки platon в SQL стадий: '
     '`$user.id` — пользователь из токена; `#имя` — параметр запроса (GET — в строке запроса, POST/PUT — в теле '
     'JSON; `#body.payment_id` — поле `payment_id` внутри `body`); `:стадия.поле` — результат прошлой стадии. '
     'Ответ — стадия `_body`. «Транзакция» — `has_transaction`: все стадии в одной транзакции.', '',
     '| Метод | Путь | Доступ | Транзакция | Функция | Файл |', '|---|---|---|---|---|---|']
by_group = collections.defaultdict(list)
for e in ENDPOINTS:
    by_group[e['group']].append(e)
known = [g for g, _, _ in API_GROUPS]
for g in list(by_group):
    if g not in known:
        API_GROUPS.append((g, g, ''))
for g, _, _ in API_GROUPS:
    for e in by_group.get(g, []):
        fs = ep_funcs[(e['method'], e['path'])]
        L.append('| %s | `%s` | %s | %s | %s | %s |' % (e['method'], e['path'], e['auth'], 'да' if e['tx'] else '',
                                                       ', '.join(flink(x) for x in fs) or '—', ep_file(e['path'])))
L.append('')
for g, title, intro in API_GROUPS:
    if not by_group.get(g):
        continue
    L += ['## %s' % title, '', intro, '']
    for e in by_group[g]:
        note = re.sub(r'^[^:]*:\s*', '', e['note'] or '')
        note = re.sub(r'\s*\([a-z_]+(?:, [a-z_]+)*\)\s*$', '', note)
        if re.match(r'[a-zа-яё]+\s', note):  # обычное слово, а не имя функции вида ti_…
            note = note[:1].upper() + note[1:]
        note = note if note.endswith('.') else note + '.'
        L += ['### %s %s' % (e['method'], e['path']), '', code_tokens(esc(note)), '']
        L.append('- **Доступ:** `%s`%s. id `%s`, файл `%s`%s.' % (
            e['auth'], ', в транзакции' if e['tx'] else '', e['id'], ep_file(e['path']),
            '' if e['state'] == 1 else ', **выключен** (state = %s)' % e['state']))
        params = []
        for st in e['stages'] or []:
            for m in re.finditer(r'#([a-z_]+(?:\.[a-z_]+)?)::(\w+)', (st['sql'] or '') + (st['http_body'] or '')):
                if m.group(1) not in [p for p, _ in params]:
                    params.append((m.group(1), m.group(2)))
        if params:
            descr = []
            for p, t in params:
                text = STATUS_PARAM.get(e['path']) if p == 'status' and e['path'] in STATUS_PARAM else PARAM.get(p, '')
                if p == 'id':
                    text = 'id победителя' if 'winner' in e['path'] else 'id розыгрыша'
                descr.append('`%s` (%s)%s' % (p, t, ' — ' + text if text else ''))
            L.append('- **Параметры:** ' + '; '.join(descr) + '.')
        fs = ep_funcs[(e['method'], e['path'])]
        if fs:
            L.append('- **Функции:** ' + ', '.join(flink(x) for x in fs))
        for c in cron_by_url.get(e['path'], []):
            L.append('- **Cron:** `%s` (id %s) — %s, %s' % (c['name'], c['id'], CRON_HUMAN.get(c['cron'], c['cron']),
                                                           'включена' if c['state'] == 1 else 'выключена'))
        body = next((s for s in e['stages'] or [] if s['alias'] == '_body'), None)
        if body:
            if body['handler'] == 'sql_select':
                kind = {'map': 'объект — одна строка', 'list': 'массив строк', 'object': 'значение'}.get(body['type'], body['type'])
                L.append('- **Ответ (`data`):** %s.' % kind)
            elif 'JSON.parse' in (body['js'] or ''):
                L.append('- **Ответ (`data`):** JSON, который вернула функция.')
            else:
                L.append('- **Ответ (`data`):** результат JS-стадии `_body`.')
        L += ['', '| № | Стадия | Обработчик | Условие | Что делает |', '|---|---|---|---|---|']
        blocks = []
        for st in e['stages'] or []:
            if st['handler'] == 'http_request_handler':
                what = '%s %s' % (st['http_method'], st['url'])
                blocks.append(('json', 'Стадия %s `%s` — тело запроса (`:prep.*` подставляет platon):'
                               % (st['sort'], st['alias']), st['http_body']))
            elif st['handler'] == 'js_eval_handler':
                js = json.loads(st['js'])['code'] if st['js'] and st['js'].startswith('{') else (st['js'] or '')
                what = 'разбор JSON прошлой стадии' if js.startswith('return JSON.parse') else 'JS (ниже)'
                if not js.startswith('return JSON.parse'):
                    blocks.append(('js', 'Стадия %s `%s`:' % (st['sort'], st['alias']), js))
            else:
                fs = [n for n in re.findall(r'\b(ti_\w+)\s*\(', st['sql'] or '') if n in FN]
                what = ', '.join('`%s`' % x for x in fs) if fs else 'SQL (ниже)'
                if not fs or len((st['sql'] or '').split()) > 12:
                    blocks.append(('sql', 'Стадия %s `%s` (%s):' % (st['sort'], st['alias'], st['type']), st['sql']))
            L.append('| %s | `%s` | %s | %s | %s |' % (st['sort'], st['alias'], st['handler'],
                                                       '`%s`' % st['cond'] if st['cond'] else '', what))
        for lang, head, body_text in blocks:
            if body_text:
                L += ['', head, '', '```%s' % lang, re.sub(r'\n\s*\n', '\n', body_text.strip()), '```']
        L.append('')
L += ['## Задачи cron', '', 'Расписание — по Ташкенту. Задача шлёт запрос на эндпоинт с `basic` пользователя '
      'платформы; заголовки и тело задач здесь не показываются.', '',
      '| Задача | id | Расписание | Эндпоинт | Состояние |', '|---|---|---|---|---|']
for c in CRON:
    L.append('| `%s` | %s | `%s` — %s | `%s %s` | %s |' % (c['name'], c['id'], c['cron'], CRON_HUMAN.get(c['cron'], ''),
                                                          c['methods'], c['url'], 'включена' if c['state'] == 1 else 'выключена'))
write('04-API-и-cron.md', '\n'.join(L))

print('tables', len(real), 'views', len(TABLES) - len(real), 'functions', len(FUNCS), 'triggers', len(TRIGGERS),
      'endpoints', len(ENDPOINTS), 'cron', len(CRON))
by_file = collections.Counter(d[0]['file'] for d in DEFS['function'].values())
print('functions created by file:', dict(by_file),
      'redefined:', {n: [x['file'][:2] for x in d] for n, d in DEFS['function'].items() if len(d) > 1})
