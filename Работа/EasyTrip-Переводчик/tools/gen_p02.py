"""Генератор P02-Platon-все-языки.sql (база platon): код стадии tr у POST v1/ti/translator/translate.

  python -I tools/gen_p02.py P02-Platon-все-языки.sql

Сам код — в gen_p01.py (JS_TRANSLATE): он один и для новой установки (P01), и для обновления (P02).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[1]

# Всё до списка эндпоинтов: JS_TRANSLATE, js_code, esc. Запись файла P01 — ниже этой строки
src = open(os.path.join(HERE, 'gen_p01.py'), encoding='utf-8').read()
p01 = {'__name__': 'gen_p01'}
exec(compile(src[:src.index("\nU = '$user.id::uuid'")], 'gen_p01.py', 'exec'), p01)

ATTRS = p01['js_code'](p01['JS_TRANSLATE']).replace("'", "''")
NOTE = 'Переводчик: перевести текст (text, source, target — коды языков из phrases) и сохранить в историю. ' \
       'MyMemory, при сбое — rs-voice'
assert NOTE in src.replace("'\n     '", ''), 'описание эндпоинта разошлось с gen_p01.py'

SQL = f"""-- =====================================================================================
-- Platon, 24.12.2026 (P02): переводчик easy-trip — две поправки стадии tr под все языки.
--
-- 1. Какой перевод брать из ответа MyMemory.
--    Было: translatedText — лучшее совпадение из общей памяти переводов. Для uz, ru, en это почти
--    всегда нормальный перевод, а на других языках часто обрывок чужой фразы: «Where is the bank?»
--    на португальский — «Poker maquina», на румынский — «A perfect co...».
--    Стало: машинный перевод (в ответе он подписан MT!), а память — только при точном совпадении.
--    Нет ни того ни другого — переводит следующий в очереди (rs-voice, если знает пару).
-- 2. Узбекская кириллица.
--    Было: MyMemory на неё отвечает пустым переводом (проверено 24.12: «Бозор қачон очилади?» —
--    null, «Bozor qachon ochiladi?» — «When does the market open?»). Сайт по умолчанию кириллический.
--    Стало: переводчикам уходит латиница. В истории остаётся текст, который ввёл пользователь.
--
-- База — platon, после P01. В microservice до этого — 05-Все-языки.sql.
-- Запуск: DataGrip, консоль на базе platon → весь файл (Ctrl+A, Ctrl+Enter). Повторный запуск
-- ничего не изменит. Генератор — tools/gen_p02.py, проверка — tools/emu_tr.py.
-- =====================================================================================

begin;

do
$$
    begin
        if not exists (select 1
                       from api_stages s
                                join api_endpoints e on e.id = s.endpoint_id
                       where e.method = 'POST' and e.path = 'v1/ti/translator/translate' and s.alias = 'tr') then
            raise exception 'Стадии tr нет: сначала запустите P01 в этой базе';
        end if;
    end
$$;

update api_stages s
set attributes = v.attributes::json,
    updated_at = now()
from api_endpoints e,
     (values ('{ATTRS}')) v(attributes)
where e.id = s.endpoint_id
  and e.method = 'POST'
  and e.path = 'v1/ti/translator/translate'
  and s.alias = 'tr'
  and s.attributes::jsonb is distinct from v.attributes::jsonb;

update api_endpoints e
set note       = '{NOTE}',
    updated_at = now()
where e.method = 'POST'
  and e.path = 'v1/ti/translator/translate'
  and e.note is distinct from '{NOTE}';

commit;

-- Проверка: одна строка, new_code = true
select e.path, s.alias, strpos(s.attributes ->> 'js_eval', 'function uzLatin') > 0 as new_code, s.updated_at
from api_endpoints e
         join api_stages s on s.endpoint_id = e.id
where e.method = 'POST'
  and e.path = 'v1/ti/translator/translate'
  and s.alias = 'tr';
"""

with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
    f.write(SQL)
print('written', OUT)
