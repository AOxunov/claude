-- =====================================================================================
-- Переводчик easy-trip, 02 (23.12.2026): «Sayohatchi iboralari» — разделы и фразы.
--
-- Файл — источник правды для фраз: повторный запуск обновляет разделы и фразы по code (правки,
-- сделанные прямо в таблице, перезапишутся). Фраза, убранная из файла, из таблицы не удаляется —
-- её скрывают: update project.ti_translator_phrases set state = 0 where code = '...';
--
-- names раздела — подпись по локали сайта: uz (кириллица), la (латиница), ru, en.
-- texts фразы — uz (латиница, как сам перевод), ru, en. Остальные языки — 05-Все-языки.sql, повторный
-- запуск этого файла их не трогает.
-- Апостроф узбекской латиницы — ‘ (o‘, g‘) и ’ (тутуқ белгиси), как в аудиогиде.
--
-- Запуск: база microservice, после 01-DDL.sql, весь файл одним прогоном.
-- =====================================================================================

begin;
set local lock_timeout = '5s';
set local role project;

insert into project.ti_translator_phrase_categories (code, sort_order, names)
values ('greeting', 10, '{"uz": "Саломлашиш", "la": "Salomlashish", "ru": "Приветствие", "en": "Greetings"}'),
       ('restaurant', 20, '{"uz": "Ресторанда", "la": "Restoranda", "ru": "В ресторане", "en": "Restaurant"}'),
       ('taxi', 30, '{"uz": "Таксида", "la": "Taksida", "ru": "В такси", "en": "Taxi"}'),
       ('hotel', 40, '{"uz": "Меҳмонхонада", "la": "Mehmonxonada", "ru": "В отеле", "en": "Hotel"}'),
       ('shopping', 50, '{"uz": "Харидда", "la": "Xaridda", "ru": "Покупки", "en": "Shopping"}'),
       ('sights', 60, '{"uz": "Саёҳатда", "la": "Sayohatda", "ru": "Экскурсии", "en": "Sightseeing"}'),
       ('emergency', 70, '{"uz": "Фавқулодда", "la": "Favqulodda", "ru": "Экстренная помощь", "en": "Emergency"}')
on conflict (code) do update
    set sort_order = excluded.sort_order,
        names      = excluded.names,
        state      = 1,
        updated_at = now();

insert into project.ti_translator_phrases (code, category_code, sort_order, texts)
values
    -- Salomlashish
    ('greeting.hello', 'greeting', 10, '{"uz": "Assalomu alaykum!", "ru": "Здравствуйте!", "en": "Hello!"}'),
    ('greeting.thanks', 'greeting', 20, '{"uz": "Rahmat!", "ru": "Спасибо!", "en": "Thank you!"}'),
    ('greeting.sorry', 'greeting', 30, '{"uz": "Kechirasiz", "ru": "Извините", "en": "Excuse me"}'),
    ('greeting.bye', 'greeting', 40, '{"uz": "Xayr, ko‘rishguncha!", "ru": "До свидания!", "en": "Goodbye!"}'),
    ('greeting.not_understand', 'greeting', 50, '{"uz": "Tushunmadim", "ru": "Я не понимаю", "en": "I don’t understand"}'),
    ('greeting.speak_ru', 'greeting', 60, '{"uz": "Ruscha gapira olasizmi?", "ru": "Вы говорите по-русски?", "en": "Do you speak Russian?"}'),
    ('greeting.speak_en', 'greeting', 70, '{"uz": "Inglizcha gapira olasizmi?", "ru": "Вы говорите по-английски?", "en": "Do you speak English?"}'),
    ('greeting.slowly', 'greeting', 80, '{"uz": "Iltimos, sekinroq gapiring", "ru": "Говорите, пожалуйста, медленнее", "en": "Please speak more slowly"}'),

    -- Restoranda
    ('restaurant.menu', 'restaurant', 10, '{"uz": "Menyuni bering, iltimos", "ru": "Дайте, пожалуйста, меню", "en": "Could I have the menu, please?"}'),
    ('restaurant.halal', 'restaurant', 20, '{"uz": "Bu taom halolmi?", "ru": "Это блюдо халяль?", "en": "Is this dish halal?"}'),
    ('restaurant.not_spicy', 'restaurant', 30, '{"uz": "Achchiq bo‘lmasin, iltimos", "ru": "Не острое, пожалуйста", "en": "Not spicy, please"}'),
    ('restaurant.local_food', 'restaurant', 40, '{"uz": "Qanday milliy taomlaringiz bor?", "ru": "Какие национальные блюда у вас есть?", "en": "What local dishes do you have?"}'),
    ('restaurant.plov', 'restaurant', 50, '{"uz": "Oshingiz bormi?", "ru": "У вас есть плов?", "en": "Do you have plov?"}'),
    ('restaurant.tea', 'restaurant', 60, '{"uz": "Bir choynak ko‘k choy bering", "ru": "Чайник зелёного чая, пожалуйста", "en": "A pot of green tea, please"}'),
    ('restaurant.bill', 'restaurant', 70, '{"uz": "Hisobni olib keling, iltimos", "ru": "Принесите, пожалуйста, счёт", "en": "The bill, please"}'),
    ('restaurant.card', 'restaurant', 80, '{"uz": "Karta bilan to‘lasam bo‘ladimi?", "ru": "Можно оплатить картой?", "en": "Can I pay by card?"}'),

    -- Taksida
    ('taxi.address', 'taxi', 10, '{"uz": "Meni shu manzilga olib boring", "ru": "Отвезите меня по этому адресу", "en": "Please take me to this address"}'),
    ('taxi.price_registan', 'taxi', 20, '{"uz": "Registon maydonigacha qancha bo‘ladi?", "ru": "Сколько стоит доехать до площади Регистан?", "en": "How much is it to Registan Square?"}'),
    ('taxi.agree_price', 'taxi', 30, '{"uz": "Narxini oldindan kelishib olaylik", "ru": "Давайте заранее договоримся о цене", "en": "Let’s agree on the price first"}'),
    ('taxi.airport', 'taxi', 40, '{"uz": "Aeroportga olib boring", "ru": "В аэропорт, пожалуйста", "en": "To the airport, please"}'),
    ('taxi.station', 'taxi', 50, '{"uz": "Vokzalga olib boring", "ru": "На вокзал, пожалуйста", "en": "To the railway station, please"}'),
    ('taxi.stop', 'taxi', 60, '{"uz": "Shu yerda to‘xtang", "ru": "Остановите здесь, пожалуйста", "en": "Please stop here"}'),
    ('taxi.slower', 'taxi', 70, '{"uz": "Iltimos, sekinroq haydang", "ru": "Езжайте, пожалуйста, помедленнее", "en": "Please drive more slowly"}'),
    ('taxi.wait', 'taxi', 80, '{"uz": "Meni kutib turing, iltimos", "ru": "Подождите меня, пожалуйста", "en": "Please wait for me"}'),

    -- Mehmonxonada
    ('hotel.booked', 'hotel', 10, '{"uz": "Men xona band qilganman", "ru": "У меня забронирован номер", "en": "I have a reservation"}'),
    ('hotel.free_room', 'hotel', 20, '{"uz": "Bo‘sh xonangiz bormi?", "ru": "У вас есть свободный номер?", "en": "Do you have a room available?"}'),
    ('hotel.breakfast', 'hotel', 30, '{"uz": "Nonushta soat nechada?", "ru": "Во сколько завтрак?", "en": "What time is breakfast?"}'),
    ('hotel.wifi', 'hotel', 40, '{"uz": "Wi-Fi paroli qanday?", "ru": "Какой пароль от Wi-Fi?", "en": "What is the Wi-Fi password?"}'),
    ('hotel.clean', 'hotel', 50, '{"uz": "Xonamni tozalab bering, iltimos", "ru": "Уберите, пожалуйста, в номере", "en": "Please clean my room"}'),
    ('hotel.ac', 'hotel', 60, '{"uz": "Konditsioner ishlamayapti", "ru": "Не работает кондиционер", "en": "The air conditioning doesn’t work"}'),
    ('hotel.checkout', 'hotel', 70, '{"uz": "Xonani soat nechada bo‘shatishim kerak?", "ru": "Во сколько нужно освободить номер?", "en": "What time is check-out?"}'),
    ('hotel.luggage', 'hotel', 80, '{"uz": "Yuklarimni qoldirib tursam bo‘ladimi?", "ru": "Можно оставить у вас багаж?", "en": "Can I leave my luggage here?"}'),

    -- Xaridda
    ('shopping.how_much', 'shopping', 10, '{"uz": "Bu qancha turadi?", "ru": "Сколько это стоит?", "en": "How much is this?"}'),
    ('shopping.cheaper', 'shopping', 20, '{"uz": "Qimmat ekan, arzonroq bering", "ru": "Дороговато, можно дешевле?", "en": "That’s expensive, can you make it cheaper?"}'),
    ('shopping.look', 'shopping', 30, '{"uz": "Ko‘rsam bo‘ladimi?", "ru": "Можно посмотреть?", "en": "May I have a look?"}'),
    ('shopping.color', 'shopping', 40, '{"uz": "Boshqa rangi bormi?", "ru": "Есть другой цвет?", "en": "Do you have it in another color?"}'),
    ('shopping.receipt', 'shopping', 50, '{"uz": "Chek bering, iltimos", "ru": "Дайте, пожалуйста, чек", "en": "Can I have a receipt, please?"}'),
    ('shopping.exchange', 'shopping', 60, '{"uz": "Pulni qayerda almashtirsam bo‘ladi?", "ru": "Где можно обменять деньги?", "en": "Where can I exchange money?"}'),
    ('shopping.atm', 'shopping', 70, '{"uz": "Eng yaqin bankomat qayerda?", "ru": "Где ближайший банкомат?", "en": "Where is the nearest ATM?"}'),

    -- Sayohatda
    ('sights.open', 'sights', 10, '{"uz": "Muzey soat nechada ochiladi?", "ru": "Во сколько открывается музей?", "en": "What time does the museum open?"}'),
    ('sights.ticket', 'sights', 20, '{"uz": "Kirish chiptasi qancha turadi?", "ru": "Сколько стоит входной билет?", "en": "How much is the entrance ticket?"}'),
    ('sights.photo_allowed', 'sights', 30, '{"uz": "Bu yerda suratga olsa bo‘ladimi?", "ru": "Здесь можно фотографировать?", "en": "Can I take photos here?"}'),
    ('sights.audioguide', 'sights', 40, '{"uz": "Audiogid bormi?", "ru": "Здесь есть аудиогид?", "en": "Is there an audio guide?"}'),
    ('sights.metro', 'sights', 50, '{"uz": "Eng yaqin metro bekati qayerda?", "ru": "Где ближайшая станция метро?", "en": "Where is the nearest metro station?"}'),
    ('sights.toilet', 'sights', 60, '{"uz": "Hojatxona qayerda?", "ru": "Где туалет?", "en": "Where is the toilet?"}'),
    ('sights.photo_me', 'sights', 70, '{"uz": "Meni suratga olib bera olasizmi?", "ru": "Можете меня сфотографировать?", "en": "Could you take a photo of me?"}'),

    -- Favqulodda
    ('emergency.help', 'emergency', 10, '{"uz": "Yordam bering!", "ru": "Помогите!", "en": "Help!"}'),
    ('emergency.ambulance', 'emergency', 20, '{"uz": "Tez yordam chaqiring!", "ru": "Вызовите скорую помощь!", "en": "Call an ambulance!"}'),
    ('emergency.police', 'emergency', 30, '{"uz": "Militsiyani chaqiring!", "ru": "Вызовите полицию!", "en": "Call the police!"}'),
    ('emergency.doctor', 'emergency', 40, '{"uz": "Menga shifokor kerak", "ru": "Мне нужен врач", "en": "I need a doctor"}'),
    ('emergency.pharmacy', 'emergency', 50, '{"uz": "Eng yaqin dorixona qayerda?", "ru": "Где ближайшая аптека?", "en": "Where is the nearest pharmacy?"}'),
    ('emergency.lost', 'emergency', 60, '{"uz": "Men adashib qoldim", "ru": "Я не знаю, где нахожусь", "en": "I’m lost"}'),
    ('emergency.passport', 'emergency', 70, '{"uz": "Pasportimni yo‘qotib qo‘ydim", "ru": "У меня пропал паспорт", "en": "I’ve lost my passport"}')
on conflict (code) do update
    set category_code = excluded.category_code,
        sort_order    = excluded.sort_order,
        texts         = project.ti_translator_phrases.texts || excluded.texts,
        state         = 1,
        updated_at    = now();

commit;

-- Проверка: 7 разделов, 53 фразы, у каждой все три языка (ждём 0).
-- select count(*) from project.ti_translator_phrase_categories where state = 1;
-- select count(*) from project.ti_translator_phrases where state = 1;
-- select code from project.ti_translator_phrases
-- where state = 1 and not (texts ? 'uz' and texts ? 'ru' and texts ? 'en');
