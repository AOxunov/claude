-- =====================================================================================
-- Переводчик easy-trip, миграция 05 (24.12.2026): все языки вместо трёх.
--
-- Что было: языки uz, ru, en зашиты в функцию ti_translator_langs, перевод на другие отвечал BAD_LANG.
--
-- Что меняется:
--   - новая таблица ti_translator_languages — 133 языка. Каждый проверен в MyMemory 24.12.2026: перевод
--     с английского и обратно на узбекский работает. Скрыть язык: update … set state = 0 where code = '…';
--   - ti_translator_translate_prepare берёт языки из таблицы. rs-voice знает только 10 из них: для
--     остальных пар он из очереди переводчиков убирается, иначе каждый сбой MyMemory писал бы второй;
--   - ti_translator_stt_prepare — голосовой ввод только для языков с stt = true (их 6: столько умеет
--     распознавать rs-voice);
--   - ti_translator_phrases отдаёт langs списком объектов с названиями на четырёх языках сайта;
--   - «Sayohatchi iboralari» — ещё на 24 языках: tr kk ky tg tk az zh ko ja de fr es it ar fa hi pl pt uk nl he ur id ms.
--     Переводы сделаны без носителей языка: перед рекламой в этих странах их стоит вычитать;
--   - функция ti_translator_langs больше не нужна и удаляется.
--
-- Запуск: база microservice, после 01, 02 и 04, весь файл одним прогоном (DataGrip: консоль на
-- microservice, Ctrl+A, Ctrl+Enter). Скрипт сам переходит на роль project. Повторный запуск ничего
-- не задвоит и скрытые языки не откроет. Потом — P02 в базе platon.
-- 01 и 04 после этого файла не запускать: они вернут старые функции. Если запустили — 05 ещё раз. После 05 — снова 06.
-- Эндпоинт phrases кэшируется на 5 минут: столько после накатки страница может видеть старый ответ.
-- =====================================================================================

begin;
set local lock_timeout = '5s';
set local role project;


-- =====================================================================================
-- 1. Языки
-- =====================================================================================

create table if not exists project.ti_translator_languages
(
    code          varchar(10) not null primary key,
    native_name   varchar(60) not null,
    popular_order integer,
    stt           boolean     not null default false,
    rsvoice       boolean     not null default false,
    names         jsonb       not null,
    state         smallint    not null default 1,
    updated_at    timestamptz not null default now(),
    constraint ti_translator_languages_code_chk check (code ~ '^[a-z]{2,3}(-[a-z]{2,8})?$'),
    constraint ti_translator_languages_state_chk check (state in (0, 1)),
    constraint ti_translator_languages_names_chk check (jsonb_typeof(names) = 'object')
);
comment on table project.ti_translator_languages is 'Языки переводчика. code — код MyMemory. state = 0 — скрыт';
comment on column project.ti_translator_languages.native_name is 'Самоназвание: его видит на кнопке выбора и тот, кто не знает языка сайта';
comment on column project.ti_translator_languages.popular_order is 'Место в списке «Популярные»; пусто — язык в общем списке по алфавиту';
comment on column project.ti_translator_languages.stt is 'rs-voice распознаёт речь на этом языке (POST /v1/stt/transcribe)';
comment on column project.ti_translator_languages.rsvoice is 'rs-voice переводит с этого языка и на него (POST /v1/translate) — запасной переводчик';
comment on column project.ti_translator_languages.names is 'Название по локали сайта: uz (кириллица), la, ru, en';

insert into project.ti_translator_languages (code, native_name, popular_order, stt, rsvoice, names)
values ('uz', 'O‘zbekcha', 1, true, true, '{"uz": "Ўзбекча", "la": "O‘zbekcha", "ru": "Узбекский", "en": "Uzbek"}'),
       ('ru', 'Русский', 2, true, true, '{"uz": "Русча", "la": "Ruscha", "ru": "Русский", "en": "Russian"}'),
       ('en', 'English', 3, true, true, '{"uz": "Инглизча", "la": "Inglizcha", "ru": "Английский", "en": "English"}'),
       ('tr', 'Türkçe', 4, false, true, '{"uz": "Туркча", "la": "Turkcha", "ru": "Турецкий", "en": "Turkish"}'),
       ('kk', 'Қазақша', 5, false, true, '{"uz": "Қозоқча", "la": "Qozoqcha", "ru": "Казахский", "en": "Kazakh"}'),
       ('ky', 'Кыргызча', 6, false, false, '{"uz": "Қирғизча", "la": "Qirg‘izcha", "ru": "Киргизский", "en": "Kyrgyz"}'),
       ('tg', 'Тоҷикӣ', 7, false, false, '{"uz": "Тожикча", "la": "Tojikcha", "ru": "Таджикский", "en": "Tajik"}'),
       ('tk', 'Türkmençe', 8, false, false, '{"uz": "Туркманча", "la": "Turkmancha", "ru": "Туркменский", "en": "Turkmen"}'),
       ('az', 'Azərbaycanca', 9, false, false, '{"uz": "Озарбайжонча", "la": "Ozarbayjoncha", "ru": "Азербайджанский", "en": "Azerbaijani"}'),
       ('zh', '中文（简体）', 10, false, true, '{"uz": "Хитойча (соддалашган)", "la": "Xitoycha (soddalashgan)", "ru": "Китайский (упрощённый)", "en": "Chinese (Simplified)"}'),
       ('ko', '한국어', 11, false, false, '{"uz": "Корейсча", "la": "Koreyscha", "ru": "Корейский", "en": "Korean"}'),
       ('ja', '日本語', 12, false, false, '{"uz": "Японча", "la": "Yaponcha", "ru": "Японский", "en": "Japanese"}'),
       ('de', 'Deutsch', 13, false, true, '{"uz": "Немисча", "la": "Nemischa", "ru": "Немецкий", "en": "German"}'),
       ('fr', 'Français', 14, true, true, '{"uz": "Французча", "la": "Fransuzcha", "ru": "Французский", "en": "French"}'),
       ('es', 'Español', 15, true, true, '{"uz": "Испанча", "la": "Ispancha", "ru": "Испанский", "en": "Spanish"}'),
       ('it', 'Italiano', 16, true, true, '{"uz": "Италянча", "la": "Italyancha", "ru": "Итальянский", "en": "Italian"}'),
       ('ar', 'العربية', 17, false, false, '{"uz": "Арабча", "la": "Arabcha", "ru": "Арабский", "en": "Arabic"}'),
       ('fa', 'فارسی', 18, false, false, '{"uz": "Форсча", "la": "Forscha", "ru": "Персидский", "en": "Persian"}'),
       ('hi', 'हिन्दी', 19, false, false, '{"uz": "Ҳиндча", "la": "Hindcha", "ru": "Хинди", "en": "Hindi"}'),
       ('af', 'Afrikaans', null, false, false, '{"uz": "Африкаансча", "la": "Afrikaanscha", "ru": "Африкаанс", "en": "Afrikaans"}'),
       ('ak', 'Akan', null, false, false, '{"uz": "Аканча", "la": "Akancha", "ru": "Акан", "en": "Akan"}'),
       ('am', 'አማርኛ', null, false, false, '{"uz": "Амхарча", "la": "Amxarcha", "ru": "Амхарский", "en": "Amharic"}'),
       ('as', 'অসমীয়া', null, false, false, '{"uz": "Ассамча", "la": "Assamcha", "ru": "Ассамский", "en": "Assamese"}'),
       ('ay', 'Aymar aru', null, false, false, '{"uz": "Аймарача", "la": "Aymaracha", "ru": "Аймара", "en": "Aymara"}'),
       ('ba', 'Башҡортса', null, false, false, '{"uz": "Бошқирдча", "la": "Boshqirdcha", "ru": "Башкирский", "en": "Bashkir"}'),
       ('be', 'Беларуская', null, false, false, '{"uz": "Беларусча", "la": "Belaruscha", "ru": "Белорусский", "en": "Belarusian"}'),
       ('bg', 'Български', null, false, false, '{"uz": "Болгарча", "la": "Bolgarcha", "ru": "Болгарский", "en": "Bulgarian"}'),
       ('bho', 'भोजपुरी', null, false, false, '{"uz": "Бхожпурича", "la": "Bhojpuricha", "ru": "Бходжпури", "en": "Bhojpuri"}'),
       ('bm', 'Bamanankan', null, false, false, '{"uz": "Бамбарача", "la": "Bambaracha", "ru": "Бамбара", "en": "Bambara"}'),
       ('bn', 'বাংলা', null, false, false, '{"uz": "Бенгалча", "la": "Bengalcha", "ru": "Бенгальский", "en": "Bengali"}'),
       ('bs', 'Bosanski', null, false, false, '{"uz": "Боснийча", "la": "Bosniycha", "ru": "Боснийский", "en": "Bosnian"}'),
       ('ca', 'Català', null, false, false, '{"uz": "Каталанча", "la": "Katalancha", "ru": "Каталанский", "en": "Catalan"}'),
       ('ceb', 'Cebuano', null, false, false, '{"uz": "Себуанча", "la": "Sebuancha", "ru": "Себуанский", "en": "Cebuano"}'),
       ('ckb', 'کوردیی ناوەندی', null, false, false, '{"uz": "Курдча (сорани)", "la": "Kurdcha (sorani)", "ru": "Курдский (сорани)", "en": "Kurdish (Sorani)"}'),
       ('co', 'Corsu', null, false, false, '{"uz": "Корсиканча", "la": "Korsikancha", "ru": "Корсиканский", "en": "Corsican"}'),
       ('crh', 'Qırımtatarca', null, false, false, '{"uz": "Қрим-татарча", "la": "Qrim-tatarcha", "ru": "Крымскотатарский", "en": "Crimean Tatar"}'),
       ('cs', 'Čeština', null, false, false, '{"uz": "Чехча", "la": "Chexcha", "ru": "Чешский", "en": "Czech"}'),
       ('cv', 'Чӑвашла', null, false, false, '{"uz": "Чувашча", "la": "Chuvashcha", "ru": "Чувашский", "en": "Chuvash"}'),
       ('cy', 'Cymraeg', null, false, false, '{"uz": "Уэлсча", "la": "Uelscha", "ru": "Валлийский", "en": "Welsh"}'),
       ('da', 'Dansk', null, false, false, '{"uz": "Датча", "la": "Datcha", "ru": "Датский", "en": "Danish"}'),
       ('doi', 'डोगरी', null, false, false, '{"uz": "Догрича", "la": "Dogricha", "ru": "Догри", "en": "Dogri"}'),
       ('dv', 'ދިވެހި', null, false, false, '{"uz": "Мальдивча", "la": "Maldivcha", "ru": "Мальдивский", "en": "Dhivehi"}'),
       ('ee', 'Eʋegbe', null, false, false, '{"uz": "Эвеча", "la": "Evecha", "ru": "Эве", "en": "Ewe"}'),
       ('el', 'Ελληνικά', null, false, false, '{"uz": "Юнонча", "la": "Yunoncha", "ru": "Греческий", "en": "Greek"}'),
       ('eo', 'Esperanto', null, false, false, '{"uz": "Эсперанто", "la": "Esperanto", "ru": "Эсперанто", "en": "Esperanto"}'),
       ('et', 'Eesti', null, false, false, '{"uz": "Эстонча", "la": "Estoncha", "ru": "Эстонский", "en": "Estonian"}'),
       ('eu', 'Euskara', null, false, false, '{"uz": "Баскча", "la": "Baskcha", "ru": "Баскский", "en": "Basque"}'),
       ('fi', 'Suomi', null, false, false, '{"uz": "Финча", "la": "Fincha", "ru": "Финский", "en": "Finnish"}'),
       ('fy', 'Frysk', null, false, false, '{"uz": "Фризча", "la": "Frizcha", "ru": "Фризский", "en": "Frisian"}'),
       ('ga', 'Gaeilge', null, false, false, '{"uz": "Ирландча", "la": "Irlandcha", "ru": "Ирландский", "en": "Irish"}'),
       ('gd', 'Gàidhlig', null, false, false, '{"uz": "Шотландча (гэл)", "la": "Shotlandcha (gel)", "ru": "Шотландский (гэльский)", "en": "Scottish Gaelic"}'),
       ('gl', 'Galego', null, false, false, '{"uz": "Галисийча", "la": "Galisiycha", "ru": "Галисийский", "en": "Galician"}'),
       ('gn', 'Avañe’ẽ', null, false, false, '{"uz": "Гуаранича", "la": "Guaranicha", "ru": "Гуарани", "en": "Guarani"}'),
       ('gu', 'ગુજરાતી', null, false, false, '{"uz": "Гужаратча", "la": "Gujaratcha", "ru": "Гуджарати", "en": "Gujarati"}'),
       ('ha', 'Hausa', null, false, false, '{"uz": "Хаусача", "la": "Xausacha", "ru": "Хауса", "en": "Hausa"}'),
       ('haw', 'ʻŌlelo Hawaiʻi', null, false, false, '{"uz": "Гавайча", "la": "Gavaycha", "ru": "Гавайский", "en": "Hawaiian"}'),
       ('he', 'עברית', null, false, false, '{"uz": "Ивритча", "la": "Ivritcha", "ru": "Иврит", "en": "Hebrew"}'),
       ('hmn', 'Hmoob', null, false, false, '{"uz": "Хмонгча", "la": "Xmongcha", "ru": "Хмонг", "en": "Hmong"}'),
       ('hr', 'Hrvatski', null, false, false, '{"uz": "Хорватча", "la": "Xorvatcha", "ru": "Хорватский", "en": "Croatian"}'),
       ('ht', 'Kreyòl ayisyen', null, false, false, '{"uz": "Гаитича", "la": "Gaiticha", "ru": "Гаитянский креольский", "en": "Haitian Creole"}'),
       ('hu', 'Magyar', null, false, false, '{"uz": "Венгерча", "la": "Vengercha", "ru": "Венгерский", "en": "Hungarian"}'),
       ('hy', 'Հայերեն', null, false, false, '{"uz": "Арманча", "la": "Armancha", "ru": "Армянский", "en": "Armenian"}'),
       ('id', 'Bahasa Indonesia', null, false, false, '{"uz": "Индонезча", "la": "Indonezcha", "ru": "Индонезийский", "en": "Indonesian"}'),
       ('ig', 'Igbo', null, false, false, '{"uz": "Игбоча", "la": "Igbocha", "ru": "Игбо", "en": "Igbo"}'),
       ('ilo', 'Ilokano', null, false, false, '{"uz": "Илоканча", "la": "Ilokancha", "ru": "Илоканский", "en": "Ilocano"}'),
       ('is', 'Íslenska', null, false, false, '{"uz": "Исландча", "la": "Islandcha", "ru": "Исландский", "en": "Icelandic"}'),
       ('ka', 'ქართული', null, false, false, '{"uz": "Грузинча", "la": "Gruzincha", "ru": "Грузинский", "en": "Georgian"}'),
       ('km', 'ខ្មែរ', null, false, false, '{"uz": "Кхмерча", "la": "Kxmercha", "ru": "Кхмерский", "en": "Khmer"}'),
       ('kn', 'ಕನ್ನಡ', null, false, false, '{"uz": "Каннадача", "la": "Kannadacha", "ru": "Каннада", "en": "Kannada"}'),
       ('ku', 'Kurmancî', null, false, false, '{"uz": "Курдча (курманжи)", "la": "Kurdcha (kurmanji)", "ru": "Курдский (курманджи)", "en": "Kurdish (Kurmanji)"}'),
       ('la', 'Latina', null, false, false, '{"uz": "Лотинча", "la": "Lotincha", "ru": "Латинский", "en": "Latin"}'),
       ('lb', 'Lëtzebuergesch', null, false, false, '{"uz": "Люксембургча", "la": "Lyuksemburgcha", "ru": "Люксембургский", "en": "Luxembourgish"}'),
       ('lg', 'Luganda', null, false, false, '{"uz": "Лугандача", "la": "Lugandacha", "ru": "Луганда", "en": "Luganda"}'),
       ('ln', 'Lingála', null, false, false, '{"uz": "Лингалача", "la": "Lingalacha", "ru": "Лингала", "en": "Lingala"}'),
       ('lo', 'ລາວ', null, false, false, '{"uz": "Лаосча", "la": "Laoscha", "ru": "Лаосский", "en": "Lao"}'),
       ('lt', 'Lietuvių', null, false, false, '{"uz": "Литвача", "la": "Litvacha", "ru": "Литовский", "en": "Lithuanian"}'),
       ('lus', 'Mizo ṭawng', null, false, false, '{"uz": "Мизоча", "la": "Mizocha", "ru": "Мизо", "en": "Mizo"}'),
       ('lv', 'Latviešu', null, false, false, '{"uz": "Латишча", "la": "Latishcha", "ru": "Латышский", "en": "Latvian"}'),
       ('mai', 'मैथिली', null, false, false, '{"uz": "Майтхилича", "la": "Maythilicha", "ru": "Майтхили", "en": "Maithili"}'),
       ('mg', 'Malagasy', null, false, false, '{"uz": "Малагасийча", "la": "Malagasiycha", "ru": "Малагасийский", "en": "Malagasy"}'),
       ('mi', 'Te reo Māori', null, false, false, '{"uz": "Маорича", "la": "Maoricha", "ru": "Маори", "en": "Maori"}'),
       ('mk', 'Македонски', null, false, false, '{"uz": "Македонча", "la": "Makedoncha", "ru": "Македонский", "en": "Macedonian"}'),
       ('ml', 'മലയാളം', null, false, false, '{"uz": "Малаяламча", "la": "Malayalamcha", "ru": "Малаялам", "en": "Malayalam"}'),
       ('mn', 'Монгол', null, false, false, '{"uz": "Мўғулча", "la": "Mo‘g‘ulcha", "ru": "Монгольский", "en": "Mongolian"}'),
       ('mr', 'मराठी', null, false, false, '{"uz": "Маратхича", "la": "Maratxicha", "ru": "Маратхи", "en": "Marathi"}'),
       ('ms', 'Bahasa Melayu', null, false, false, '{"uz": "Малайча", "la": "Malaycha", "ru": "Малайский", "en": "Malay"}'),
       ('mt', 'Malti', null, false, false, '{"uz": "Мальтача", "la": "Maltacha", "ru": "Мальтийский", "en": "Maltese"}'),
       ('my', 'မြန်မာ', null, false, false, '{"uz": "Бирманча", "la": "Birmancha", "ru": "Бирманский", "en": "Burmese"}'),
       ('ne', 'नेपाली', null, false, false, '{"uz": "Непалча", "la": "Nepalcha", "ru": "Непальский", "en": "Nepali"}'),
       ('nl', 'Nederlands', null, false, false, '{"uz": "Голландча", "la": "Gollandcha", "ru": "Нидерландский", "en": "Dutch"}'),
       ('no', 'Norsk', null, false, false, '{"uz": "Норвегча", "la": "Norvegcha", "ru": "Норвежский", "en": "Norwegian"}'),
       ('nso', 'Sesotho sa Leboa', null, false, false, '{"uz": "Шимолий соточа", "la": "Shimoliy sotocha", "ru": "Северный сото", "en": "Northern Sotho"}'),
       ('ny', 'Chichewa', null, false, false, '{"uz": "Чичевача", "la": "Chichevacha", "ru": "Чичева", "en": "Chichewa"}'),
       ('om', 'Afaan Oromoo', null, false, false, '{"uz": "Оромоча", "la": "Oromocha", "ru": "Оромо", "en": "Oromo"}'),
       ('or', 'ଓଡ଼ିଆ', null, false, false, '{"uz": "Орияча", "la": "Oriyacha", "ru": "Ория", "en": "Odia"}'),
       ('pa', 'ਪੰਜਾਬੀ', null, false, false, '{"uz": "Панжобча", "la": "Panjobcha", "ru": "Панджаби", "en": "Punjabi"}'),
       ('pl', 'Polski', null, false, false, '{"uz": "Полякча", "la": "Polyakcha", "ru": "Польский", "en": "Polish"}'),
       ('ps', 'پښتو', null, false, false, '{"uz": "Пуштуча", "la": "Pushtucha", "ru": "Пушту", "en": "Pashto"}'),
       ('pt', 'Português', null, false, false, '{"uz": "Португалча", "la": "Portugalcha", "ru": "Португальский", "en": "Portuguese"}'),
       ('qu', 'Runasimi', null, false, false, '{"uz": "Кечуача", "la": "Kechuacha", "ru": "Кечуа", "en": "Quechua"}'),
       ('ro', 'Română', null, false, false, '{"uz": "Руминча", "la": "Rumincha", "ru": "Румынский", "en": "Romanian"}'),
       ('rw', 'Ikinyarwanda', null, false, false, '{"uz": "Руандача", "la": "Ruandacha", "ru": "Киньяруанда", "en": "Kinyarwanda"}'),
       ('sa', 'संस्कृतम्', null, false, false, '{"uz": "Санскритча", "la": "Sanskritcha", "ru": "Санскрит", "en": "Sanskrit"}'),
       ('sd', 'سنڌي', null, false, false, '{"uz": "Синдхича", "la": "Sindxicha", "ru": "Синдхи", "en": "Sindhi"}'),
       ('si', 'සිංහල', null, false, false, '{"uz": "Сингалча", "la": "Singalcha", "ru": "Сингальский", "en": "Sinhala"}'),
       ('sk', 'Slovenčina', null, false, false, '{"uz": "Словакча", "la": "Slovakcha", "ru": "Словацкий", "en": "Slovak"}'),
       ('sl', 'Slovenščina', null, false, false, '{"uz": "Словенча", "la": "Slovencha", "ru": "Словенский", "en": "Slovenian"}'),
       ('sm', 'Gagana Samoa', null, false, false, '{"uz": "Самоача", "la": "Samoacha", "ru": "Самоанский", "en": "Samoan"}'),
       ('sn', 'chiShona', null, false, false, '{"uz": "Шонача", "la": "Shonacha", "ru": "Шона", "en": "Shona"}'),
       ('so', 'Soomaali', null, false, false, '{"uz": "Сомалича", "la": "Somalicha", "ru": "Сомалийский", "en": "Somali"}'),
       ('sq', 'Shqip', null, false, false, '{"uz": "Албанча", "la": "Albancha", "ru": "Албанский", "en": "Albanian"}'),
       ('sr', 'Srpski', null, false, false, '{"uz": "Сербча", "la": "Serbcha", "ru": "Сербский", "en": "Serbian"}'),
       ('st', 'Sesotho', null, false, false, '{"uz": "Соточа", "la": "Sotocha", "ru": "Сото", "en": "Sesotho"}'),
       ('su', 'Basa Sunda', null, false, false, '{"uz": "Сунданча", "la": "Sundancha", "ru": "Сунданский", "en": "Sundanese"}'),
       ('sv', 'Svenska', null, false, false, '{"uz": "Шведча", "la": "Shvedcha", "ru": "Шведский", "en": "Swedish"}'),
       ('sw', 'Kiswahili', null, false, false, '{"uz": "Суахилича", "la": "Suaxilicha", "ru": "Суахили", "en": "Swahili"}'),
       ('ta', 'தமிழ்', null, false, false, '{"uz": "Тамилча", "la": "Tamilcha", "ru": "Тамильский", "en": "Tamil"}'),
       ('te', 'తెలుగు', null, false, false, '{"uz": "Телугуча", "la": "Telugucha", "ru": "Телугу", "en": "Telugu"}'),
       ('th', 'ไทย', null, false, false, '{"uz": "Тайча", "la": "Taycha", "ru": "Тайский", "en": "Thai"}'),
       ('ti', 'ትግርኛ', null, false, false, '{"uz": "Тигриняча", "la": "Tigrinyacha", "ru": "Тигринья", "en": "Tigrinya"}'),
       ('tl', 'Filipino', null, false, false, '{"uz": "Филиппинча", "la": "Filippincha", "ru": "Филиппинский", "en": "Filipino"}'),
       ('ts', 'Xitsonga', null, false, false, '{"uz": "Тсонгача", "la": "Tsongacha", "ru": "Тсонга", "en": "Tsonga"}'),
       ('tt', 'Татарча', null, false, false, '{"uz": "Татарча", "la": "Tatarcha", "ru": "Татарский", "en": "Tatar"}'),
       ('ug', 'ئۇيغۇرچە', null, false, false, '{"uz": "Уйғурча", "la": "Uyg‘urcha", "ru": "Уйгурский", "en": "Uyghur"}'),
       ('uk', 'Українська', null, false, false, '{"uz": "Украинча", "la": "Ukraincha", "ru": "Украинский", "en": "Ukrainian"}'),
       ('ur', 'اردو', null, false, false, '{"uz": "Урдуча", "la": "Urducha", "ru": "Урду", "en": "Urdu"}'),
       ('vi', 'Tiếng Việt', null, false, false, '{"uz": "Вьетнамча", "la": "Vyetnamcha", "ru": "Вьетнамский", "en": "Vietnamese"}'),
       ('xh', 'isiXhosa', null, false, false, '{"uz": "Косача", "la": "Kosacha", "ru": "Коса", "en": "Xhosa"}'),
       ('yi', 'ייִדיש', null, false, false, '{"uz": "Идишча", "la": "Idishcha", "ru": "Идиш", "en": "Yiddish"}'),
       ('yo', 'Yorùbá', null, false, false, '{"uz": "Йорубача", "la": "Yorubacha", "ru": "Йоруба", "en": "Yoruba"}'),
       ('yue', '粵語', null, false, false, '{"uz": "Кантонча", "la": "Kantoncha", "ru": "Кантонский", "en": "Cantonese"}'),
       ('zh-tw', '中文（繁體）', null, false, false, '{"uz": "Хитойча (анъанавий)", "la": "Xitoycha (an’anaviy)", "ru": "Китайский (традиционный)", "en": "Chinese (Traditional)"}'),
       ('zu', 'isiZulu', null, false, false, '{"uz": "Зулуча", "la": "Zulucha", "ru": "Зулу", "en": "Zulu"}')
on conflict (code) do update
    set native_name   = excluded.native_name,
        popular_order = excluded.popular_order,
        stt           = excluded.stt,
        rsvoice       = excluded.rsvoice,
        names         = excluded.names,
        updated_at    = now();


-- =====================================================================================
-- 2. Функции
-- =====================================================================================

-- Стадия 10 перевода. Отличия от 01: языки — из таблицы; rsvoice остаётся в очереди переводчиков
-- только для пары, которую он знает. none — переводчиков не осталось: пустую строку JS-стадия
-- заменила бы порядком по умолчанию.
create or replace function project.ti_translator_translate_prepare(p_user uuid, p_text text,
                                                                  p_source text, p_target text)
    returns table
            (
                reason    varchar,
                q         text,
                src       varchar,
                dst       varchar,
                cached    text,
                providers text,
                mm_url    text,
                mm_email  text,
                mm_query  text,
                rsv_url   text,
                rsv_key   text
            )
    language plpgsql
as
$$
declare
    v_text text    := btrim(replace(coalesce(p_text, ''), E'\r\n', E'\n'), E' \t\r\n');
    v_src  varchar := lower(btrim(coalesce(p_source, '')));
    v_dst  varchar := lower(btrim(coalesce(p_target, '')));
    v_ok   boolean;
    v_rsv  boolean;
begin
    if p_user is null then
        reason := 'NO_USER';
        return next;
        return;
    end if;
    select bool_and(l.code is not null), bool_and(coalesce(l.rsvoice, false))
    into v_ok, v_rsv
    from (values (v_src), (v_dst)) v(code)
             left join project.ti_translator_languages l on l.code = v.code and l.state = 1;
    if not v_ok then
        reason := 'BAD_LANG';
        return next;
        return;
    end if;
    if v_src = v_dst then
        reason := 'SAME_LANG';
        return next;
        return;
    end if;
    if v_text = '' then
        reason := 'EMPTY';
        return next;
        return;
    end if;
    if length(v_text) > project.ti_translator_setting_int('max_text_length', 500) then
        reason := 'TOO_LONG';
        return next;
        return;
    end if;

    reason := project.ti_translator_usage_hit(p_user, 'translate', length(v_text),
                                              project.ti_translator_setting_int('translate_per_minute', 30),
                                              project.ti_translator_setting_int('translate_per_day', 500));
    if reason is not null then
        return next;
        return;
    end if;

    q := v_text;
    src := v_src;
    dst := v_dst;
    select h.translated_text
    into cached
    from project.ti_translator_history h
    where h.user_id = p_user
      and h.source_lang = v_src
      and h.target_lang = v_dst
      and md5(h.source_text) = md5(v_text)
      and h.source_text = v_text;

    providers := coalesce(project.ti_translator_setting('providers'), 'mymemory,rsvoice');
    if not v_rsv then
        providers := array_to_string(array_remove(string_to_array(replace(providers, ' ', ''), ','), 'rsvoice'), ',');
        if providers = '' then
            providers := 'none';
        end if;
    end if;
    mm_url := project.ti_translator_setting('mymemory_url');
    mm_email := project.ti_translator_setting('mymemory_email');
    mm_query := coalesce(project.ti_translator_setting('mymemory_query'), 'auto');
    rsv_url := project.ti_translator_setting('rsvoice_url');
    rsv_key := project.ti_translator_setting('rsvoice_api_key');
    return next;
end
$$;

-- Стадия 10 распознавания. Отличие от 04: язык должен быть с stt = true.
create or replace function project.ti_translator_stt_prepare(p_user uuid, p_file_id text, p_lang text)
    returns table
            (
                reason    varchar,
                lang      varchar,
                audio_url text,
                rsv_url   text,
                rsv_key   text
            )
    language plpgsql
as
$$
declare
    v_lang  varchar := lower(btrim(coalesce(p_lang, '')));
    v_day   date    := (now() at time zone 'Asia/Tashkent')::date;
    v_user  numeric;
    v_total numeric;
    f       project.files;
begin
    if p_user is null then
        reason := 'NO_USER';
        return next;
        return;
    end if;
    if not exists (select 1
                   from project.ti_translator_languages l
                   where l.code = v_lang
                     and l.state = 1
                     and l.stt) then
        reason := 'BAD_LANG';
        return next;
        return;
    end if;
    if project.ti_translator_setting('rsvoice_api_key') is null
        or not project.ti_translator_flag(project.ti_translator_setting('stt_enabled')) then
        reason := 'STT_OFF';
        return next;
        return;
    end if;
    if btrim(coalesce(p_file_id, '')) !~ '^[0-9A-Za-z_-]{8,64}$' then
        reason := 'STT_FILE';
        return next;
        return;
    end if;

    -- Чужая, не звук, не из папки записей или уже распознавалась
    f := project.ti_translator_voice_file(p_user, p_file_id);
    if f.id is null or exists (select 1 from project.ti_translator_stt_log l where l.file_id = f.id) then
        reason := 'STT_FILE';
        return next;
        return;
    end if;
    if coalesce(f.size, 0) > project.ti_translator_setting_int('stt_max_bytes', 1048576) then
        reason := 'STT_TOO_BIG';
        return next;
        return;
    end if;

    select coalesce(sum(u.seconds) filter (where u.user_id = p_user), 0), coalesce(sum(u.seconds), 0)
    into v_user, v_total
    from project.ti_translator_usage u
    where u.day = v_day
      and u.kind = 'stt';
    if v_user >= project.ti_translator_setting_int('stt_user_seconds_per_day', 600) then
        reason := 'RATE_DAY';
        return next;
        return;
    end if;
    if v_total >= project.ti_translator_setting_int('stt_total_seconds_per_day', 7200) then
        reason := 'STT_BUSY';
        return next;
        return;
    end if;

    reason := project.ti_translator_usage_hit(p_user, 'stt', 0,
                                              project.ti_translator_setting_int('stt_per_minute', 6),
                                              project.ti_translator_setting_int('stt_per_day', 60));
    if reason is not null then
        return next;
        return;
    end if;

    -- Занять запись. Если два запроса пришли с одной записью одновременно, распознаёт первый
    insert into project.ti_translator_stt_log (file_id, user_id, lang)
    values (f.id, p_user, v_lang)
    on conflict (file_id) do nothing;
    if not found then
        reason := 'STT_FILE';
        return next;
        return;
    end if;

    lang := v_lang;
    audio_url := coalesce(project.ti_translator_setting('file_public_url'), '') || f.id;
    rsv_url := project.ti_translator_setting('rsvoice_url');
    rsv_key := project.ti_translator_setting('rsvoice_api_key');
    return next;
end
$$;

-- {langs, max_text_length, voice_max_bytes, stt, tts, categories}. Отличие от 01 — langs:
-- [{code, name (самоназвание), names: {uz, la, ru, en}, stt, popular}], популярные — первыми.
-- В texts фразы есть не все языки: где перевода нет, компонент предлагает перевести фразу нажатием.
create or replace function project.ti_translator_phrases()
    returns jsonb
    language sql
    stable
as
$$
select jsonb_build_object(
               'langs', coalesce((select jsonb_agg(jsonb_build_object('code', l.code, 'name', l.native_name, 'names', l.names,
                                                                      'stt', l.stt, 'popular', l.popular_order is not null)
                                                   order by l.popular_order, l.code)
                                  from project.ti_translator_languages l
                                  where l.state = 1), '[]'::jsonb),
               'max_text_length', project.ti_translator_setting_int('max_text_length', 500),
               'voice_max_bytes', project.ti_translator_setting_int('stt_max_bytes', 1048576),
               'stt', project.ti_translator_setting('rsvoice_api_key') is not null
                   and project.ti_translator_flag(project.ti_translator_setting('stt_enabled')),
               'tts', project.ti_translator_setting('rsvoice_api_key') is not null
                   and project.ti_translator_flag(project.ti_translator_setting('tts_enabled')),
               'categories', coalesce((select jsonb_agg(jsonb_build_object('code', c.code, 'names', c.names, 'phrases', c.phrases)
                                                        order by c.sort_order, c.code)
                                       from (select pc.code, pc.sort_order, pc.names,
                                                    (select jsonb_agg(jsonb_build_object('code', p.code, 'texts', p.texts)
                                                                      order by p.sort_order, p.code)
                                                     from project.ti_translator_phrases p
                                                     where p.category_code = pc.code
                                                       and p.state = 1) as phrases
                                             from project.ti_translator_phrase_categories pc
                                             where pc.state = 1) c
                                       where c.phrases is not null), '[]'::jsonb))
$$;

drop function if exists project.ti_translator_langs();


-- =====================================================================================
-- 3. «Sayohatchi iboralari» на других языках
-- =====================================================================================
-- Ключ — код фразы из 02. Правится здесь и файлом запускается снова: остальные языки фразы целы.

comment on table project.ti_translator_phrases is 'Фразы путешественника. texts — фраза по языкам: uz (латиница), ru, en — 02, остальные — 05. state = 0 — скрыта';

update project.ti_translator_phrases p
set texts      = p.texts || t.texts,
    updated_at = now()
from (select x.key as code, jsonb_object_agg(v.lang, x.value) as texts
      from (values
      -- Турецкий
      ('tr', '{
  "greeting.hello": "Merhaba!",
  "greeting.thanks": "Teşekkür ederim!",
  "greeting.sorry": "Affedersiniz",
  "greeting.bye": "Hoşça kalın!",
  "greeting.not_understand": "Anlamıyorum",
  "greeting.speak_ru": "Rusça biliyor musunuz?",
  "greeting.speak_en": "İngilizce biliyor musunuz?",
  "greeting.slowly": "Lütfen daha yavaş konuşun",
  "restaurant.menu": "Menüyü alabilir miyim, lütfen?",
  "restaurant.halal": "Bu yemek helal mi?",
  "restaurant.not_spicy": "Acı olmasın, lütfen",
  "restaurant.local_food": "Hangi yöresel yemekleriniz var?",
  "restaurant.plov": "Özbek pilavı var mı?",
  "restaurant.tea": "Bir demlik yeşil çay, lütfen",
  "restaurant.bill": "Hesap, lütfen",
  "restaurant.card": "Kartla ödeyebilir miyim?",
  "taxi.address": "Beni bu adrese götürün, lütfen",
  "taxi.price_registan": "Registan Meydanı’na ne kadar tutar?",
  "taxi.agree_price": "Önce fiyatta anlaşalım",
  "taxi.airport": "Havalimanına, lütfen",
  "taxi.station": "Tren garına, lütfen",
  "taxi.stop": "Burada durun, lütfen",
  "taxi.slower": "Daha yavaş gidin, lütfen",
  "taxi.wait": "Beni bekleyin, lütfen",
  "hotel.booked": "Rezervasyonum var",
  "hotel.free_room": "Boş odanız var mı?",
  "hotel.breakfast": "Kahvaltı saat kaçta?",
  "hotel.wifi": "Wi-Fi şifresi nedir?",
  "hotel.clean": "Odamı temizleyin, lütfen",
  "hotel.ac": "Klima çalışmıyor",
  "hotel.checkout": "Odayı saat kaçta boşaltmam gerekiyor?",
  "hotel.luggage": "Bavulumu burada bırakabilir miyim?",
  "shopping.how_much": "Bu ne kadar?",
  "shopping.cheaper": "Pahalıymış, daha ucuz olur mu?",
  "shopping.look": "Bakabilir miyim?",
  "shopping.color": "Başka rengi var mı?",
  "shopping.receipt": "Fiş alabilir miyim, lütfen?",
  "shopping.exchange": "Nerede para bozdurabilirim?",
  "shopping.atm": "En yakın ATM nerede?",
  "sights.open": "Müze saat kaçta açılıyor?",
  "sights.ticket": "Giriş bileti ne kadar?",
  "sights.photo_allowed": "Burada fotoğraf çekebilir miyim?",
  "sights.audioguide": "Sesli rehber var mı?",
  "sights.metro": "En yakın metro istasyonu nerede?",
  "sights.toilet": "Tuvalet nerede?",
  "sights.photo_me": "Fotoğrafımı çeker misiniz?",
  "emergency.help": "İmdat!",
  "emergency.ambulance": "Ambulans çağırın!",
  "emergency.police": "Polis çağırın!",
  "emergency.doctor": "Doktora ihtiyacım var",
  "emergency.pharmacy": "En yakın eczane nerede?",
  "emergency.lost": "Kayboldum",
  "emergency.passport": "Pasaportumu kaybettim"
}'::jsonb),
      -- Казахский
      ('kk', '{
  "greeting.hello": "Сәлеметсіз бе!",
  "greeting.thanks": "Рақмет!",
  "greeting.sorry": "Кешіріңіз",
  "greeting.bye": "Сау болыңыз!",
  "greeting.not_understand": "Түсінбедім",
  "greeting.speak_ru": "Орысша сөйлейсіз бе?",
  "greeting.speak_en": "Ағылшынша сөйлейсіз бе?",
  "greeting.slowly": "Баяуырақ сөйлеңізші",
  "restaurant.menu": "Мәзірді беріңізші",
  "restaurant.halal": "Бұл тағам халал ма?",
  "restaurant.not_spicy": "Ащы болмасын, өтінемін",
  "restaurant.local_food": "Қандай ұлттық тағамдарыңыз бар?",
  "restaurant.plov": "Палау бар ма?",
  "restaurant.tea": "Бір шәйнек көк шай беріңізші",
  "restaurant.bill": "Есепшотты әкеліңізші",
  "restaurant.card": "Картамен төлеуге бола ма?",
  "taxi.address": "Мені мына мекенжайға апарыңызшы",
  "taxi.price_registan": "Регистан алаңына дейін қанша болады?",
  "taxi.agree_price": "Алдымен бағасын келісіп алайық",
  "taxi.airport": "Әуежайға апарыңызшы",
  "taxi.station": "Теміржол вокзалына апарыңызшы",
  "taxi.stop": "Осы жерге тоқтаңызшы",
  "taxi.slower": "Баяуырақ жүріңізші",
  "taxi.wait": "Мені күте тұрыңызшы",
  "hotel.booked": "Мен бөлме брондап қойғанмын",
  "hotel.free_room": "Бос бөлмеңіз бар ма?",
  "hotel.breakfast": "Таңғы ас сағат нешеде?",
  "hotel.wifi": "Wi-Fi құпиясөзі қандай?",
  "hotel.clean": "Бөлмемді жинап беріңізші",
  "hotel.ac": "Кондиционер істемейді",
  "hotel.checkout": "Бөлмені сағат нешеде босату керек?",
  "hotel.luggage": "Жүгімді осында қалдыра тұрсам бола ма?",
  "shopping.how_much": "Бұл қанша тұрады?",
  "shopping.cheaper": "Қымбат екен, арзандатасыз ба?",
  "shopping.look": "Көруге бола ма?",
  "shopping.color": "Басқа түсі бар ма?",
  "shopping.receipt": "Чек беріңізші",
  "shopping.exchange": "Ақшаны қайда айырбастауға болады?",
  "shopping.atm": "Ең жақын банкомат қайда?",
  "sights.open": "Мұражай сағат нешеде ашылады?",
  "sights.ticket": "Кіру билеті қанша тұрады?",
  "sights.photo_allowed": "Мұнда суретке түсіруге бола ма?",
  "sights.audioguide": "Аудиогид бар ма?",
  "sights.metro": "Ең жақын метро станциясы қайда?",
  "sights.toilet": "Дәретхана қайда?",
  "sights.photo_me": "Мені суретке түсіріп бере аласыз ба?",
  "emergency.help": "Көмектесіңіздер!",
  "emergency.ambulance": "Жедел жәрдем шақырыңыз!",
  "emergency.police": "Полиция шақырыңыз!",
  "emergency.doctor": "Маған дәрігер керек",
  "emergency.pharmacy": "Ең жақын дәріхана қайда?",
  "emergency.lost": "Мен адасып қалдым",
  "emergency.passport": "Паспортымды жоғалтып алдым"
}'::jsonb),
      -- Киргизский
      ('ky', '{
  "greeting.hello": "Саламатсызбы!",
  "greeting.thanks": "Рахмат!",
  "greeting.sorry": "Кечиресиз",
  "greeting.bye": "Жакшы калыңыз!",
  "greeting.not_understand": "Түшүнбөдүм",
  "greeting.speak_ru": "Орусча сүйлөйсүзбү?",
  "greeting.speak_en": "Англисче сүйлөйсүзбү?",
  "greeting.slowly": "Жайыраак сүйлөңүзчү",
  "restaurant.menu": "Менюну бериңизчи",
  "restaurant.halal": "Бул тамак халалбы?",
  "restaurant.not_spicy": "Ачуу болбосун, суранам",
  "restaurant.local_food": "Кандай улуттук тамактарыңыз бар?",
  "restaurant.plov": "Палоо барбы?",
  "restaurant.tea": "Бир чайнек көк чай бериңизчи",
  "restaurant.bill": "Эсепти алып келиңизчи",
  "restaurant.card": "Карта менен төлөсөм болобу?",
  "taxi.address": "Мени ушул дарекке жеткирип коюңузчу",
  "taxi.price_registan": "Регистан аянтына чейин канча болот?",
  "taxi.agree_price": "Адегенде баасын макулдашып алалы",
  "taxi.airport": "Аэропортко жеткирип коюңузчу",
  "taxi.station": "Темир жол вокзалына жеткирип коюңузчу",
  "taxi.stop": "Ушул жерге токтоңузчу",
  "taxi.slower": "Жайыраак айдаңызчы",
  "taxi.wait": "Мени күтө туруңузчу",
  "hotel.booked": "Мен бөлмө брондоп койгом",
  "hotel.free_room": "Бош бөлмөңүз барбы?",
  "hotel.breakfast": "Эртең мененки тамак саат канчада?",
  "hotel.wifi": "Wi-Fi сырсөзү кандай?",
  "hotel.clean": "Бөлмөмдү тазалап бериңизчи",
  "hotel.ac": "Кондиционер иштебей жатат",
  "hotel.checkout": "Бөлмөнү саат канчада бошотуш керек?",
  "hotel.luggage": "Жүгүмдү ушул жерге калтырып турсам болобу?",
  "shopping.how_much": "Бул канча турат?",
  "shopping.cheaper": "Кымбат экен, арзандатасызбы?",
  "shopping.look": "Көрсөм болобу?",
  "shopping.color": "Башка түсү барбы?",
  "shopping.receipt": "Чек бериңизчи",
  "shopping.exchange": "Акчаны кайдан алмаштырса болот?",
  "shopping.atm": "Эң жакын банкомат кайда?",
  "sights.open": "Музей саат канчада ачылат?",
  "sights.ticket": "Кирүү билети канча турат?",
  "sights.photo_allowed": "Бул жерде сүрөткө тартса болобу?",
  "sights.audioguide": "Аудиогид барбы?",
  "sights.metro": "Эң жакын метро станциясы кайда?",
  "sights.toilet": "Даараткана кайда?",
  "sights.photo_me": "Мени сүрөткө тартып бере аласызбы?",
  "emergency.help": "Жардам бергиле!",
  "emergency.ambulance": "Тез жардам чакырыңыз!",
  "emergency.police": "Милиция чакырыңыз!",
  "emergency.doctor": "Мага дарыгер керек",
  "emergency.pharmacy": "Эң жакын дарыкана кайда?",
  "emergency.lost": "Мен адашып калдым",
  "emergency.passport": "Паспортумду жоготуп койдум"
}'::jsonb),
      -- Таджикский
      ('tg', '{
  "greeting.hello": "Салом!",
  "greeting.thanks": "Ташаккур!",
  "greeting.sorry": "Бубахшед",
  "greeting.bye": "Хайр, то дидан!",
  "greeting.not_understand": "Ман намефаҳмам",
  "greeting.speak_ru": "Шумо русӣ гап мезанед?",
  "greeting.speak_en": "Шумо англисӣ гап мезанед?",
  "greeting.slowly": "Лутфан, оҳистатар гап занед",
  "restaurant.menu": "Лутфан, менюро диҳед",
  "restaurant.halal": "Ин хӯрок ҳалол аст?",
  "restaurant.not_spicy": "Лутфан, тунд набошад",
  "restaurant.local_food": "Кадом хӯрокҳои миллӣ доред?",
  "restaurant.plov": "Оши палав доред?",
  "restaurant.tea": "Лутфан, як чойник чойи кабуд",
  "restaurant.bill": "Лутфан, ҳисобро биёред",
  "restaurant.card": "Бо корт пардохт кардан мумкин аст?",
  "taxi.address": "Лутфан, маро ба ин суроға баред",
  "taxi.price_registan": "То майдони Регистон чанд пул мешавад?",
  "taxi.agree_price": "Биёед, аввал нархро маслиҳат кунем",
  "taxi.airport": "Лутфан, ба фурудгоҳ",
  "taxi.station": "Лутфан, ба вокзали роҳи оҳан",
  "taxi.stop": "Лутфан, дар ин ҷо нигоҳ доред",
  "taxi.slower": "Лутфан, оҳистатар ронед",
  "taxi.wait": "Лутфан, маро интизор шавед",
  "hotel.booked": "Ман ҳуҷра банд кардаам",
  "hotel.free_room": "Ҳуҷраи холӣ доред?",
  "hotel.breakfast": "Наҳорӣ соати чанд аст?",
  "hotel.wifi": "Рамзи Wi-Fi чист?",
  "hotel.clean": "Лутфан, ҳуҷраи маро тоза кунед",
  "hotel.ac": "Кондитсионер кор намекунад",
  "hotel.checkout": "Ҳуҷраро соати чанд бояд холӣ кунам?",
  "hotel.luggage": "Бори худро дар ин ҷо гузоштан мумкин аст?",
  "shopping.how_much": "Ин чанд пул аст?",
  "shopping.cheaper": "Қимат аст, арзонтар мешавад?",
  "shopping.look": "Дидан мумкин аст?",
  "shopping.color": "Ранги дигараш ҳаст?",
  "shopping.receipt": "Лутфан, чек диҳед",
  "shopping.exchange": "Пулро дар куҷо иваз кардан мумкин аст?",
  "shopping.atm": "Наздиктарин банкомат дар куҷост?",
  "sights.open": "Осорхона соати чанд кушода мешавад?",
  "sights.ticket": "Чиптаи даромад чанд пул аст?",
  "sights.photo_allowed": "Дар ин ҷо сурат гирифтан мумкин аст?",
  "sights.audioguide": "Аудиогид ҳаст?",
  "sights.metro": "Наздиктарин истгоҳи метро дар куҷост?",
  "sights.toilet": "Ҳоҷатхона дар куҷост?",
  "sights.photo_me": "Маро сурат гирифта метавонед?",
  "emergency.help": "Ёрӣ диҳед!",
  "emergency.ambulance": "Ёрии таъҷилиро ҷеғ занед!",
  "emergency.police": "Милитсияро ҷеғ занед!",
  "emergency.doctor": "Ба ман духтур лозим аст",
  "emergency.pharmacy": "Наздиктарин дорухона дар куҷост?",
  "emergency.lost": "Ман роҳро гум кардам",
  "emergency.passport": "Шиносномаамро гум кардам"
}'::jsonb),
      -- Туркменский
      ('tk', '{
  "greeting.hello": "Salam!",
  "greeting.thanks": "Sag boluň!",
  "greeting.sorry": "Bagyşlaň",
  "greeting.bye": "Hoş galyň!",
  "greeting.not_understand": "Men düşünmedim",
  "greeting.speak_ru": "Siz rusça gepleýärsiňizmi?",
  "greeting.speak_en": "Siz iňlisçe gepleýärsiňizmi?",
  "greeting.slowly": "Haýyş edýärin, haýalrak gepläň",
  "restaurant.menu": "Menýuny beriň, haýyş edýärin",
  "restaurant.halal": "Bu nahar halalmy?",
  "restaurant.not_spicy": "Ajy bolmasyn, haýyş edýärin",
  "restaurant.local_food": "Nähili milli tagamlaryňyz bar?",
  "restaurant.plov": "Palaw barmy?",
  "restaurant.tea": "Bir çäýnek gök çaý beriň",
  "restaurant.bill": "Hasaby getiriň, haýyş edýärin",
  "restaurant.card": "Kart bilen töläp bolýarmy?",
  "taxi.address": "Meni şu salga äkidiň, haýyş edýärin",
  "taxi.price_registan": "Registan meýdanyna çenli näçe bolýar?",
  "taxi.agree_price": "Ilki bahasyny ylalaşalyň",
  "taxi.airport": "Aeroporta, haýyş edýärin",
  "taxi.station": "Demir ýol wokzalyna, haýyş edýärin",
  "taxi.stop": "Şu ýerde saklaň, haýyş edýärin",
  "taxi.slower": "Haýalrak sürüň, haýyş edýärin",
  "taxi.wait": "Maňa garaşyň, haýyş edýärin",
  "hotel.booked": "Men otag bronladym",
  "hotel.free_room": "Boş otagyňyz barmy?",
  "hotel.breakfast": "Ertirlik sagat näçede?",
  "hotel.wifi": "Wi-Fi paroly näme?",
  "hotel.clean": "Otagymy arassalap beriň, haýyş edýärin",
  "hotel.ac": "Kondisioner işlemeýär",
  "hotel.checkout": "Otagy sagat näçede boşatmaly?",
  "hotel.luggage": "Goşumy şu ýerde goýup bolarmy?",
  "shopping.how_much": "Bu näçe durýar?",
  "shopping.cheaper": "Gymmat eken, arzanrak bolarmy?",
  "shopping.look": "Görüp bolarmy?",
  "shopping.color": "Başga reňki barmy?",
  "shopping.receipt": "Çek beriň, haýyş edýärin",
  "shopping.exchange": "Puly nirede çalşyp bolýar?",
  "shopping.atm": "Iň ýakyn bankomat nirede?",
  "sights.open": "Muzeý sagat näçede açylýar?",
  "sights.ticket": "Giriş petegi näçe durýar?",
  "sights.photo_allowed": "Bu ýerde surata alyp bolýarmy?",
  "sights.audioguide": "Audiogid barmy?",
  "sights.metro": "Iň ýakyn metro bekedi nirede?",
  "sights.toilet": "Hajathana nirede?",
  "sights.photo_me": "Meni surata alyp berip bilersiňizmi?",
  "emergency.help": "Kömek ediň!",
  "emergency.ambulance": "Tiz kömek çagyryň!",
  "emergency.police": "Polisiýa çagyryň!",
  "emergency.doctor": "Maňa lukman gerek",
  "emergency.pharmacy": "Iň ýakyn dermanhana nirede?",
  "emergency.lost": "Men azaşdym",
  "emergency.passport": "Pasportymy ýitirdim"
}'::jsonb),
      -- Азербайджанский
      ('az', '{
  "greeting.hello": "Salam!",
  "greeting.thanks": "Təşəkkür edirəm!",
  "greeting.sorry": "Bağışlayın",
  "greeting.bye": "Sağ olun, görüşənədək!",
  "greeting.not_understand": "Başa düşmürəm",
  "greeting.speak_ru": "Rusca danışırsınız?",
  "greeting.speak_en": "İngiliscə danışırsınız?",
  "greeting.slowly": "Zəhmət olmasa, yavaş danışın",
  "restaurant.menu": "Zəhmət olmasa, menyunu verin",
  "restaurant.halal": "Bu yemək halaldır?",
  "restaurant.not_spicy": "Zəhmət olmasa, acı olmasın",
  "restaurant.local_food": "Hansı milli yeməkləriniz var?",
  "restaurant.plov": "Plov var?",
  "restaurant.tea": "Zəhmət olmasa, bir çaynik yaşıl çay",
  "restaurant.bill": "Zəhmət olmasa, hesabı gətirin",
  "restaurant.card": "Kartla ödəmək olar?",
  "taxi.address": "Zəhmət olmasa, məni bu ünvana aparın",
  "taxi.price_registan": "Registan meydanına qədər neçəyədir?",
  "taxi.agree_price": "Əvvəlcə qiyməti razılaşaq",
  "taxi.airport": "Zəhmət olmasa, hava limanına",
  "taxi.station": "Zəhmət olmasa, dəmir yolu vağzalına",
  "taxi.stop": "Zəhmət olmasa, burada saxlayın",
  "taxi.slower": "Zəhmət olmasa, yavaş sürün",
  "taxi.wait": "Zəhmət olmasa, məni gözləyin",
  "hotel.booked": "Mən otaq sifariş etmişəm",
  "hotel.free_room": "Boş otağınız var?",
  "hotel.breakfast": "Səhər yeməyi saat neçədədir?",
  "hotel.wifi": "Wi-Fi parolu nədir?",
  "hotel.clean": "Zəhmət olmasa, otağımı təmizləyin",
  "hotel.ac": "Kondisioner işləmir",
  "hotel.checkout": "Otağı saat neçədə boşaltmalıyam?",
  "hotel.luggage": "Baqajımı burada qoya bilərəm?",
  "shopping.how_much": "Bu neçəyədir?",
  "shopping.cheaper": "Bahadır, ucuz ola bilər?",
  "shopping.look": "Baxmaq olar?",
  "shopping.color": "Başqa rəngi var?",
  "shopping.receipt": "Zəhmət olmasa, çek verin",
  "shopping.exchange": "Pulu harada dəyişmək olar?",
  "shopping.atm": "Ən yaxın bankomat haradadır?",
  "sights.open": "Muzey saat neçədə açılır?",
  "sights.ticket": "Giriş bileti neçəyədir?",
  "sights.photo_allowed": "Burada şəkil çəkmək olar?",
  "sights.audioguide": "Audiobələdçi var?",
  "sights.metro": "Ən yaxın metro stansiyası haradadır?",
  "sights.toilet": "Tualet haradadır?",
  "sights.photo_me": "Mənim şəklimi çəkə bilərsiniz?",
  "emergency.help": "Kömək edin!",
  "emergency.ambulance": "Təcili yardım çağırın!",
  "emergency.police": "Polis çağırın!",
  "emergency.doctor": "Mənə həkim lazımdır",
  "emergency.pharmacy": "Ən yaxın aptek haradadır?",
  "emergency.lost": "Mən azmışam",
  "emergency.passport": "Pasportumu itirmişəm"
}'::jsonb),
      -- Китайский (упрощённый)
      ('zh', '{
  "greeting.hello": "你好！",
  "greeting.thanks": "谢谢！",
  "greeting.sorry": "不好意思",
  "greeting.bye": "再见！",
  "greeting.not_understand": "我听不懂",
  "greeting.speak_ru": "您会说俄语吗？",
  "greeting.speak_en": "您会说英语吗？",
  "greeting.slowly": "请说慢一点",
  "restaurant.menu": "请给我菜单",
  "restaurant.halal": "这道菜是清真的吗？",
  "restaurant.not_spicy": "请不要放辣",
  "restaurant.local_food": "你们有什么当地特色菜？",
  "restaurant.plov": "有手抓饭吗？",
  "restaurant.tea": "请来一壶绿茶",
  "restaurant.bill": "请结账",
  "restaurant.card": "可以刷卡吗？",
  "taxi.address": "请送我到这个地址",
  "taxi.price_registan": "到列吉斯坦广场多少钱？",
  "taxi.agree_price": "我们先谈好价格吧",
  "taxi.airport": "请去机场",
  "taxi.station": "请去火车站",
  "taxi.stop": "请在这里停车",
  "taxi.slower": "请开慢一点",
  "taxi.wait": "请等我一下",
  "hotel.booked": "我有预订",
  "hotel.free_room": "有空房间吗？",
  "hotel.breakfast": "早餐几点开始？",
  "hotel.wifi": "Wi-Fi密码是多少？",
  "hotel.clean": "请打扫一下我的房间",
  "hotel.ac": "空调坏了",
  "hotel.checkout": "几点退房？",
  "hotel.luggage": "我可以把行李寄存在这里吗？",
  "shopping.how_much": "这个多少钱？",
  "shopping.cheaper": "太贵了，能便宜一点吗？",
  "shopping.look": "我可以看看吗？",
  "shopping.color": "有别的颜色吗？",
  "shopping.receipt": "请给我收据",
  "shopping.exchange": "哪里可以换钱？",
  "shopping.atm": "最近的取款机在哪里？",
  "sights.open": "博物馆几点开门？",
  "sights.ticket": "门票多少钱？",
  "sights.photo_allowed": "这里可以拍照吗？",
  "sights.audioguide": "有语音导览吗？",
  "sights.metro": "最近的地铁站在哪里？",
  "sights.toilet": "洗手间在哪里？",
  "sights.photo_me": "能帮我拍张照吗？",
  "emergency.help": "救命！",
  "emergency.ambulance": "请叫救护车！",
  "emergency.police": "请报警！",
  "emergency.doctor": "我需要看医生",
  "emergency.pharmacy": "最近的药店在哪里？",
  "emergency.lost": "我迷路了",
  "emergency.passport": "我的护照丢了"
}'::jsonb),
      -- Корейский
      ('ko', '{
  "greeting.hello": "안녕하세요!",
  "greeting.thanks": "감사합니다!",
  "greeting.sorry": "실례합니다",
  "greeting.bye": "안녕히 계세요!",
  "greeting.not_understand": "이해하지 못했어요",
  "greeting.speak_ru": "러시아어 하실 수 있어요?",
  "greeting.speak_en": "영어 하실 수 있어요?",
  "greeting.slowly": "조금 더 천천히 말씀해 주세요",
  "restaurant.menu": "메뉴판 좀 주세요",
  "restaurant.halal": "이 음식은 할랄인가요?",
  "restaurant.not_spicy": "맵지 않게 해 주세요",
  "restaurant.local_food": "현지 음식은 어떤 것이 있나요?",
  "restaurant.plov": "플로프 있어요?",
  "restaurant.tea": "녹차 한 주전자 주세요",
  "restaurant.bill": "계산서 주세요",
  "restaurant.card": "카드로 결제할 수 있나요?",
  "taxi.address": "이 주소로 가 주세요",
  "taxi.price_registan": "레기스탄 광장까지 얼마예요?",
  "taxi.agree_price": "먼저 요금을 정하고 가요",
  "taxi.airport": "공항으로 가 주세요",
  "taxi.station": "기차역으로 가 주세요",
  "taxi.stop": "여기서 세워 주세요",
  "taxi.slower": "조금 더 천천히 운전해 주세요",
  "taxi.wait": "잠시 기다려 주세요",
  "hotel.booked": "예약했어요",
  "hotel.free_room": "빈방 있나요?",
  "hotel.breakfast": "아침 식사는 몇 시예요?",
  "hotel.wifi": "와이파이 비밀번호가 뭐예요?",
  "hotel.clean": "방 청소 좀 해 주세요",
  "hotel.ac": "에어컨이 작동하지 않아요",
  "hotel.checkout": "체크아웃은 몇 시예요?",
  "hotel.luggage": "여기에 짐을 맡겨도 될까요?",
  "shopping.how_much": "이거 얼마예요?",
  "shopping.cheaper": "비싸네요. 좀 깎아 주실 수 있어요?",
  "shopping.look": "좀 봐도 될까요?",
  "shopping.color": "다른 색 있어요?",
  "shopping.receipt": "영수증 주세요",
  "shopping.exchange": "환전은 어디에서 할 수 있나요?",
  "shopping.atm": "가장 가까운 ATM이 어디에 있나요?",
  "sights.open": "박물관은 몇 시에 열어요?",
  "sights.ticket": "입장권은 얼마예요?",
  "sights.photo_allowed": "여기서 사진 찍어도 되나요?",
  "sights.audioguide": "오디오 가이드가 있나요?",
  "sights.metro": "가장 가까운 지하철역이 어디예요?",
  "sights.toilet": "화장실이 어디예요?",
  "sights.photo_me": "사진 좀 찍어 주시겠어요?",
  "emergency.help": "도와주세요!",
  "emergency.ambulance": "구급차를 불러 주세요!",
  "emergency.police": "경찰을 불러 주세요!",
  "emergency.doctor": "의사가 필요해요",
  "emergency.pharmacy": "가장 가까운 약국이 어디예요?",
  "emergency.lost": "길을 잃었어요",
  "emergency.passport": "여권을 잃어버렸어요"
}'::jsonb),
      -- Японский
      ('ja', '{
  "greeting.hello": "こんにちは！",
  "greeting.thanks": "ありがとうございます！",
  "greeting.sorry": "すみません",
  "greeting.bye": "さようなら！",
  "greeting.not_understand": "わかりません",
  "greeting.speak_ru": "ロシア語を話せますか？",
  "greeting.speak_en": "英語を話せますか？",
  "greeting.slowly": "もう少しゆっくり話してください",
  "restaurant.menu": "メニューをお願いします",
  "restaurant.halal": "この料理はハラールですか？",
  "restaurant.not_spicy": "辛くしないでください",
  "restaurant.local_food": "どんな郷土料理がありますか？",
  "restaurant.plov": "プロフはありますか？",
  "restaurant.tea": "緑茶をポットでお願いします",
  "restaurant.bill": "お会計をお願いします",
  "restaurant.card": "カードで払えますか？",
  "taxi.address": "この住所までお願いします",
  "taxi.price_registan": "レギスタン広場までいくらですか？",
  "taxi.agree_price": "先に料金を決めましょう",
  "taxi.airport": "空港までお願いします",
  "taxi.station": "駅までお願いします",
  "taxi.stop": "ここで止めてください",
  "taxi.slower": "もう少しゆっくり走ってください",
  "taxi.wait": "ここで待っていてください",
  "hotel.booked": "予約しています",
  "hotel.free_room": "空いている部屋はありますか？",
  "hotel.breakfast": "朝食は何時ですか？",
  "hotel.wifi": "Wi-Fiのパスワードは何ですか？",
  "hotel.clean": "部屋の掃除をお願いします",
  "hotel.ac": "エアコンが動きません",
  "hotel.checkout": "チェックアウトは何時ですか？",
  "hotel.luggage": "荷物を預かってもらえますか？",
  "shopping.how_much": "これはいくらですか？",
  "shopping.cheaper": "高いですね。安くなりますか？",
  "shopping.look": "見てもいいですか？",
  "shopping.color": "ほかの色はありますか？",
  "shopping.receipt": "レシートをください",
  "shopping.exchange": "両替はどこでできますか？",
  "shopping.atm": "一番近いATMはどこですか？",
  "sights.open": "博物館は何時に開きますか？",
  "sights.ticket": "入場券はいくらですか？",
  "sights.photo_allowed": "ここで写真を撮ってもいいですか？",
  "sights.audioguide": "音声ガイドはありますか？",
  "sights.metro": "一番近い地下鉄の駅はどこですか？",
  "sights.toilet": "トイレはどこですか？",
  "sights.photo_me": "写真を撮っていただけますか？",
  "emergency.help": "助けて！",
  "emergency.ambulance": "救急車を呼んでください！",
  "emergency.police": "警察を呼んでください！",
  "emergency.doctor": "医者に診てもらいたいです",
  "emergency.pharmacy": "一番近い薬局はどこですか？",
  "emergency.lost": "道に迷いました",
  "emergency.passport": "パスポートをなくしました"
}'::jsonb),
      -- Немецкий
      ('de', '{
  "greeting.hello": "Hallo!",
  "greeting.thanks": "Danke!",
  "greeting.sorry": "Entschuldigung",
  "greeting.bye": "Auf Wiedersehen!",
  "greeting.not_understand": "Ich verstehe nicht",
  "greeting.speak_ru": "Sprechen Sie Russisch?",
  "greeting.speak_en": "Sprechen Sie Englisch?",
  "greeting.slowly": "Bitte sprechen Sie langsamer",
  "restaurant.menu": "Die Speisekarte, bitte",
  "restaurant.halal": "Ist dieses Gericht halal?",
  "restaurant.not_spicy": "Bitte nicht scharf",
  "restaurant.local_food": "Welche einheimischen Gerichte haben Sie?",
  "restaurant.plov": "Haben Sie Plow?",
  "restaurant.tea": "Eine Kanne grünen Tee, bitte",
  "restaurant.bill": "Die Rechnung, bitte",
  "restaurant.card": "Kann ich mit Karte zahlen?",
  "taxi.address": "Bitte bringen Sie mich zu dieser Adresse",
  "taxi.price_registan": "Was kostet die Fahrt zum Registan-Platz?",
  "taxi.agree_price": "Lassen Sie uns zuerst den Preis vereinbaren",
  "taxi.airport": "Zum Flughafen, bitte",
  "taxi.station": "Zum Bahnhof, bitte",
  "taxi.stop": "Bitte halten Sie hier an",
  "taxi.slower": "Bitte fahren Sie langsamer",
  "taxi.wait": "Bitte warten Sie auf mich",
  "hotel.booked": "Ich habe reserviert",
  "hotel.free_room": "Haben Sie ein freies Zimmer?",
  "hotel.breakfast": "Um wie viel Uhr gibt es Frühstück?",
  "hotel.wifi": "Wie lautet das WLAN-Passwort?",
  "hotel.clean": "Bitte machen Sie mein Zimmer sauber",
  "hotel.ac": "Die Klimaanlage funktioniert nicht",
  "hotel.checkout": "Bis wann muss ich auschecken?",
  "hotel.luggage": "Kann ich mein Gepäck hier lassen?",
  "shopping.how_much": "Was kostet das?",
  "shopping.cheaper": "Das ist teuer, geht es auch günstiger?",
  "shopping.look": "Darf ich mal schauen?",
  "shopping.color": "Haben Sie das in einer anderen Farbe?",
  "shopping.receipt": "Kann ich bitte einen Kassenbon haben?",
  "shopping.exchange": "Wo kann ich Geld wechseln?",
  "shopping.atm": "Wo ist der nächste Geldautomat?",
  "sights.open": "Wann öffnet das Museum?",
  "sights.ticket": "Was kostet die Eintrittskarte?",
  "sights.photo_allowed": "Darf ich hier fotografieren?",
  "sights.audioguide": "Gibt es einen Audioguide?",
  "sights.metro": "Wo ist die nächste U-Bahn-Station?",
  "sights.toilet": "Wo ist die Toilette?",
  "sights.photo_me": "Könnten Sie ein Foto von mir machen?",
  "emergency.help": "Hilfe!",
  "emergency.ambulance": "Rufen Sie einen Krankenwagen!",
  "emergency.police": "Rufen Sie die Polizei!",
  "emergency.doctor": "Ich brauche einen Arzt",
  "emergency.pharmacy": "Wo ist die nächste Apotheke?",
  "emergency.lost": "Ich habe mich verlaufen",
  "emergency.passport": "Ich habe meinen Reisepass verloren"
}'::jsonb),
      -- Французский
      ('fr', '{
  "greeting.hello": "Bonjour !",
  "greeting.thanks": "Merci !",
  "greeting.sorry": "Excusez-moi",
  "greeting.bye": "Au revoir !",
  "greeting.not_understand": "Je ne comprends pas",
  "greeting.speak_ru": "Parlez-vous russe ?",
  "greeting.speak_en": "Parlez-vous anglais ?",
  "greeting.slowly": "Parlez plus lentement, s’il vous plaît",
  "restaurant.menu": "La carte, s’il vous plaît",
  "restaurant.halal": "Ce plat est-il halal ?",
  "restaurant.not_spicy": "Pas épicé, s’il vous plaît",
  "restaurant.local_food": "Quels plats locaux avez-vous ?",
  "restaurant.plov": "Avez-vous du plov ?",
  "restaurant.tea": "Une théière de thé vert, s’il vous plaît",
  "restaurant.bill": "L’addition, s’il vous plaît",
  "restaurant.card": "Puis-je payer par carte ?",
  "taxi.address": "Emmenez-moi à cette adresse, s’il vous plaît",
  "taxi.price_registan": "Combien coûte la course jusqu’à la place du Registan ?",
  "taxi.agree_price": "Mettons-nous d’abord d’accord sur le prix",
  "taxi.airport": "À l’aéroport, s’il vous plaît",
  "taxi.station": "À la gare, s’il vous plaît",
  "taxi.stop": "Arrêtez-vous ici, s’il vous plaît",
  "taxi.slower": "Roulez plus lentement, s’il vous plaît",
  "taxi.wait": "Attendez-moi, s’il vous plaît",
  "hotel.booked": "J’ai une réservation",
  "hotel.free_room": "Avez-vous une chambre libre ?",
  "hotel.breakfast": "À quelle heure est le petit-déjeuner ?",
  "hotel.wifi": "Quel est le mot de passe du Wi-Fi ?",
  "hotel.clean": "Pourriez-vous nettoyer ma chambre, s’il vous plaît ?",
  "hotel.ac": "La climatisation ne marche pas",
  "hotel.checkout": "À quelle heure faut-il libérer la chambre ?",
  "hotel.luggage": "Puis-je laisser mes bagages ici ?",
  "shopping.how_much": "Combien ça coûte ?",
  "shopping.cheaper": "C’est cher, pouvez-vous baisser le prix ?",
  "shopping.look": "Je peux regarder ?",
  "shopping.color": "L’avez-vous dans une autre couleur ?",
  "shopping.receipt": "Puis-je avoir le ticket, s’il vous plaît ?",
  "shopping.exchange": "Où puis-je changer de l’argent ?",
  "shopping.atm": "Où est le distributeur le plus proche ?",
  "sights.open": "À quelle heure ouvre le musée ?",
  "sights.ticket": "Combien coûte le billet d’entrée ?",
  "sights.photo_allowed": "Puis-je prendre des photos ici ?",
  "sights.audioguide": "Y a-t-il un audioguide ?",
  "sights.metro": "Où est la station de métro la plus proche ?",
  "sights.toilet": "Où sont les toilettes ?",
  "sights.photo_me": "Pourriez-vous me prendre en photo ?",
  "emergency.help": "Au secours !",
  "emergency.ambulance": "Appelez une ambulance !",
  "emergency.police": "Appelez la police !",
  "emergency.doctor": "J’ai besoin d’un médecin",
  "emergency.pharmacy": "Où est la pharmacie la plus proche ?",
  "emergency.lost": "Je me suis perdu",
  "emergency.passport": "J’ai perdu mon passeport"
}'::jsonb),
      -- Испанский
      ('es', '{
  "greeting.hello": "¡Hola!",
  "greeting.thanks": "¡Gracias!",
  "greeting.sorry": "Disculpe",
  "greeting.bye": "¡Adiós!",
  "greeting.not_understand": "No entiendo",
  "greeting.speak_ru": "¿Habla ruso?",
  "greeting.speak_en": "¿Habla inglés?",
  "greeting.slowly": "Hable más despacio, por favor",
  "restaurant.menu": "La carta, por favor",
  "restaurant.halal": "¿Este plato es halal?",
  "restaurant.not_spicy": "Sin picante, por favor",
  "restaurant.local_food": "¿Qué platos típicos tienen?",
  "restaurant.plov": "¿Tienen plov?",
  "restaurant.tea": "Una tetera de té verde, por favor",
  "restaurant.bill": "La cuenta, por favor",
  "restaurant.card": "¿Puedo pagar con tarjeta?",
  "taxi.address": "Lléveme a esta dirección, por favor",
  "taxi.price_registan": "¿Cuánto cuesta ir a la plaza de Registán?",
  "taxi.agree_price": "Acordemos primero el precio",
  "taxi.airport": "Al aeropuerto, por favor",
  "taxi.station": "A la estación de tren, por favor",
  "taxi.stop": "Pare aquí, por favor",
  "taxi.slower": "Conduzca más despacio, por favor",
  "taxi.wait": "Espéreme, por favor",
  "hotel.booked": "Tengo una reserva",
  "hotel.free_room": "¿Tienen habitaciones libres?",
  "hotel.breakfast": "¿A qué hora es el desayuno?",
  "hotel.wifi": "¿Cuál es la contraseña del wifi?",
  "hotel.clean": "¿Podrían limpiar mi habitación, por favor?",
  "hotel.ac": "El aire acondicionado no funciona",
  "hotel.checkout": "¿A qué hora hay que dejar la habitación?",
  "hotel.luggage": "¿Puedo dejar mi equipaje aquí?",
  "shopping.how_much": "¿Cuánto cuesta esto?",
  "shopping.cheaper": "Es caro, ¿me lo deja más barato?",
  "shopping.look": "¿Puedo mirar?",
  "shopping.color": "¿Lo tiene en otro color?",
  "shopping.receipt": "¿Me da el recibo, por favor?",
  "shopping.exchange": "¿Dónde puedo cambiar dinero?",
  "shopping.atm": "¿Dónde está el cajero más cercano?",
  "sights.open": "¿A qué hora abre el museo?",
  "sights.ticket": "¿Cuánto cuesta la entrada?",
  "sights.photo_allowed": "¿Puedo hacer fotos aquí?",
  "sights.audioguide": "¿Hay audioguía?",
  "sights.metro": "¿Dónde está la estación de metro más cercana?",
  "sights.toilet": "¿Dónde está el baño?",
  "sights.photo_me": "¿Podría hacerme una foto?",
  "emergency.help": "¡Ayuda!",
  "emergency.ambulance": "¡Llame a una ambulancia!",
  "emergency.police": "¡Llame a la policía!",
  "emergency.doctor": "Necesito un médico",
  "emergency.pharmacy": "¿Dónde está la farmacia más cercana?",
  "emergency.lost": "Me he perdido",
  "emergency.passport": "He perdido mi pasaporte"
}'::jsonb),
      -- Итальянский
      ('it', '{
  "greeting.hello": "Buongiorno!",
  "greeting.thanks": "Grazie!",
  "greeting.sorry": "Mi scusi",
  "greeting.bye": "Arrivederci!",
  "greeting.not_understand": "Non capisco",
  "greeting.speak_ru": "Parla russo?",
  "greeting.speak_en": "Parla inglese?",
  "greeting.slowly": "Parli più lentamente, per favore",
  "restaurant.menu": "Il menù, per favore",
  "restaurant.halal": "Questo piatto è halal?",
  "restaurant.not_spicy": "Non piccante, per favore",
  "restaurant.local_food": "Quali piatti locali avete?",
  "restaurant.plov": "Avete il plov?",
  "restaurant.tea": "Una teiera di tè verde, per favore",
  "restaurant.bill": "Il conto, per favore",
  "restaurant.card": "Posso pagare con la carta?",
  "taxi.address": "Mi porti a questo indirizzo, per favore",
  "taxi.price_registan": "Quanto costa arrivare a piazza Registan?",
  "taxi.agree_price": "Accordiamoci prima sul prezzo",
  "taxi.airport": "All’aeroporto, per favore",
  "taxi.station": "Alla stazione, per favore",
  "taxi.stop": "Si fermi qui, per favore",
  "taxi.slower": "Vada più piano, per favore",
  "taxi.wait": "Mi aspetti, per favore",
  "hotel.booked": "Ho una prenotazione",
  "hotel.free_room": "Avete una camera libera?",
  "hotel.breakfast": "A che ora è la colazione?",
  "hotel.wifi": "Qual è la password del Wi-Fi?",
  "hotel.clean": "Può pulire la mia camera, per favore?",
  "hotel.ac": "L’aria condizionata non funziona",
  "hotel.checkout": "A che ora bisogna lasciare la camera?",
  "hotel.luggage": "Posso lasciare qui i bagagli?",
  "shopping.how_much": "Quanto costa?",
  "shopping.cheaper": "È caro, può farmi uno sconto?",
  "shopping.look": "Posso dare un’occhiata?",
  "shopping.color": "C’è in un altro colore?",
  "shopping.receipt": "Posso avere lo scontrino, per favore?",
  "shopping.exchange": "Dove posso cambiare i soldi?",
  "shopping.atm": "Dov’è il bancomat più vicino?",
  "sights.open": "A che ora apre il museo?",
  "sights.ticket": "Quanto costa il biglietto d’ingresso?",
  "sights.photo_allowed": "Posso fare foto qui?",
  "sights.audioguide": "C’è un’audioguida?",
  "sights.metro": "Dov’è la stazione della metro più vicina?",
  "sights.toilet": "Dov’è il bagno?",
  "sights.photo_me": "Può farmi una foto?",
  "emergency.help": "Aiuto!",
  "emergency.ambulance": "Chiami un’ambulanza!",
  "emergency.police": "Chiami la polizia!",
  "emergency.doctor": "Ho bisogno di un medico",
  "emergency.pharmacy": "Dov’è la farmacia più vicina?",
  "emergency.lost": "Mi sono perso",
  "emergency.passport": "Ho perso il passaporto"
}'::jsonb),
      -- Арабский
      ('ar', '{
  "greeting.hello": "مرحبًا!",
  "greeting.thanks": "شكرًا!",
  "greeting.sorry": "عفوًا",
  "greeting.bye": "مع السلامة!",
  "greeting.not_understand": "لا أفهم",
  "greeting.speak_ru": "هل تتحدث الروسية؟",
  "greeting.speak_en": "هل تتحدث الإنجليزية؟",
  "greeting.slowly": "تحدث ببطء من فضلك",
  "restaurant.menu": "قائمة الطعام من فضلك",
  "restaurant.halal": "هل هذا الطبق حلال؟",
  "restaurant.not_spicy": "بدون فلفل حار من فضلك",
  "restaurant.local_food": "ما الأطباق المحلية لديكم؟",
  "restaurant.plov": "هل لديكم أرز بلوف؟",
  "restaurant.tea": "إبريق شاي أخضر من فضلك",
  "restaurant.bill": "الحساب من فضلك",
  "restaurant.card": "هل يمكنني الدفع بالبطاقة؟",
  "taxi.address": "خذني إلى هذا العنوان من فضلك",
  "taxi.price_registan": "كم الأجرة إلى ساحة ريجستان؟",
  "taxi.agree_price": "لنتفق على السعر أولًا",
  "taxi.airport": "إلى المطار من فضلك",
  "taxi.station": "إلى محطة القطار من فضلك",
  "taxi.stop": "توقف هنا من فضلك",
  "taxi.slower": "قُد ببطء من فضلك",
  "taxi.wait": "انتظرني من فضلك",
  "hotel.booked": "لدي حجز",
  "hotel.free_room": "هل لديكم غرفة شاغرة؟",
  "hotel.breakfast": "متى موعد الإفطار؟",
  "hotel.wifi": "ما كلمة مرور الواي فاي؟",
  "hotel.clean": "نظّفوا غرفتي من فضلكم",
  "hotel.ac": "المكيف لا يعمل",
  "hotel.checkout": "متى يجب إخلاء الغرفة؟",
  "hotel.luggage": "هل يمكنني ترك أمتعتي هنا؟",
  "shopping.how_much": "بكم هذا؟",
  "shopping.cheaper": "هذا غالٍ، هل يمكن تخفيض السعر؟",
  "shopping.look": "هل يمكنني أن أرى؟",
  "shopping.color": "هل يوجد لون آخر؟",
  "shopping.receipt": "الإيصال من فضلك",
  "shopping.exchange": "أين يمكنني صرف النقود؟",
  "shopping.atm": "أين أقرب صراف آلي؟",
  "sights.open": "متى يفتح المتحف؟",
  "sights.ticket": "كم سعر تذكرة الدخول؟",
  "sights.photo_allowed": "هل يمكنني التصوير هنا؟",
  "sights.audioguide": "هل يوجد دليل صوتي؟",
  "sights.metro": "أين أقرب محطة مترو؟",
  "sights.toilet": "أين دورة المياه؟",
  "sights.photo_me": "هل يمكنك أن تلتقط لي صورة؟",
  "emergency.help": "النجدة!",
  "emergency.ambulance": "اتصلوا بالإسعاف!",
  "emergency.police": "اتصلوا بالشرطة!",
  "emergency.doctor": "أحتاج إلى طبيب",
  "emergency.pharmacy": "أين أقرب صيدلية؟",
  "emergency.lost": "لقد تُهت",
  "emergency.passport": "فقدت جواز سفري"
}'::jsonb),
      -- Персидский
      ('fa', '{
  "greeting.hello": "سلام!",
  "greeting.thanks": "متشکرم!",
  "greeting.sorry": "ببخشید",
  "greeting.bye": "خداحافظ!",
  "greeting.not_understand": "متوجه نمی‌شوم",
  "greeting.speak_ru": "روسی صحبت می‌کنید؟",
  "greeting.speak_en": "انگلیسی صحبت می‌کنید؟",
  "greeting.slowly": "لطفاً آهسته‌تر صحبت کنید",
  "restaurant.menu": "لطفاً منو را بیاورید",
  "restaurant.halal": "این غذا حلال است؟",
  "restaurant.not_spicy": "لطفاً تند نباشد",
  "restaurant.local_food": "چه غذاهای محلی دارید؟",
  "restaurant.plov": "پلوی ازبکی دارید؟",
  "restaurant.tea": "لطفاً یک قوری چای سبز",
  "restaurant.bill": "لطفاً صورت‌حساب را بیاورید",
  "restaurant.card": "می‌توانم با کارت پرداخت کنم؟",
  "taxi.address": "لطفاً مرا به این آدرس ببرید",
  "taxi.price_registan": "تا میدان ریگستان چقدر می‌شود؟",
  "taxi.agree_price": "اول سر قیمت توافق کنیم",
  "taxi.airport": "لطفاً به فرودگاه",
  "taxi.station": "لطفاً به ایستگاه راه‌آهن",
  "taxi.stop": "لطفاً همین‌جا نگه دارید",
  "taxi.slower": "لطفاً آهسته‌تر برانید",
  "taxi.wait": "لطفاً منتظر من بمانید",
  "hotel.booked": "من اتاق رزرو کرده‌ام",
  "hotel.free_room": "اتاق خالی دارید؟",
  "hotel.breakfast": "صبحانه ساعت چند است؟",
  "hotel.wifi": "رمز وای‌فای چیست؟",
  "hotel.clean": "لطفاً اتاقم را تمیز کنید",
  "hotel.ac": "کولر کار نمی‌کند",
  "hotel.checkout": "ساعت چند باید اتاق را تحویل بدهم؟",
  "hotel.luggage": "می‌توانم چمدانم را اینجا بگذارم؟",
  "shopping.how_much": "این چند است؟",
  "shopping.cheaper": "گران است، ارزان‌تر می‌دهید؟",
  "shopping.look": "می‌توانم ببینم؟",
  "shopping.color": "رنگ دیگری هم دارید؟",
  "shopping.receipt": "لطفاً رسید بدهید",
  "shopping.exchange": "کجا می‌توانم پول تبدیل کنم؟",
  "shopping.atm": "نزدیک‌ترین خودپرداز کجاست؟",
  "sights.open": "موزه ساعت چند باز می‌شود؟",
  "sights.ticket": "بلیت ورودی چند است؟",
  "sights.photo_allowed": "اینجا می‌توانم عکس بگیرم؟",
  "sights.audioguide": "راهنمای صوتی دارید؟",
  "sights.metro": "نزدیک‌ترین ایستگاه مترو کجاست؟",
  "sights.toilet": "دستشویی کجاست؟",
  "sights.photo_me": "می‌شود از من عکس بگیرید؟",
  "emergency.help": "کمک!",
  "emergency.ambulance": "آمبولانس خبر کنید!",
  "emergency.police": "پلیس خبر کنید!",
  "emergency.doctor": "به پزشک نیاز دارم",
  "emergency.pharmacy": "نزدیک‌ترین داروخانه کجاست؟",
  "emergency.lost": "راهم را گم کرده‌ام",
  "emergency.passport": "گذرنامه‌ام را گم کرده‌ام"
}'::jsonb),
      -- Хинди
      ('hi', '{
  "greeting.hello": "नमस्ते!",
  "greeting.thanks": "धन्यवाद!",
  "greeting.sorry": "माफ़ कीजिए",
  "greeting.bye": "अलविदा!",
  "greeting.not_understand": "मुझे समझ नहीं आया",
  "greeting.speak_ru": "क्या आप रूसी बोलते हैं?",
  "greeting.speak_en": "क्या आप अंग्रेज़ी बोलते हैं?",
  "greeting.slowly": "कृपया धीरे बोलिए",
  "restaurant.menu": "कृपया मेन्यू दीजिए",
  "restaurant.halal": "क्या यह खाना हलाल है?",
  "restaurant.not_spicy": "कृपया मिर्च मत डालिए",
  "restaurant.local_food": "आपके यहाँ कौन-से स्थानीय व्यंजन हैं?",
  "restaurant.plov": "क्या आपके पास पुलाव है?",
  "restaurant.tea": "कृपया एक केतली हरी चाय दीजिए",
  "restaurant.bill": "कृपया बिल लाइए",
  "restaurant.card": "क्या मैं कार्ड से भुगतान कर सकता हूँ?",
  "taxi.address": "कृपया मुझे इस पते पर ले चलिए",
  "taxi.price_registan": "रेगिस्तान चौक तक कितना लगेगा?",
  "taxi.agree_price": "पहले किराया तय कर लेते हैं",
  "taxi.airport": "कृपया हवाई अड्डे चलिए",
  "taxi.station": "कृपया रेलवे स्टेशन चलिए",
  "taxi.stop": "कृपया यहाँ रोकिए",
  "taxi.slower": "कृपया धीरे चलाइए",
  "taxi.wait": "कृपया मेरा इंतज़ार कीजिए",
  "hotel.booked": "मेरी बुकिंग है",
  "hotel.free_room": "क्या कोई कमरा खाली है?",
  "hotel.breakfast": "नाश्ता कितने बजे है?",
  "hotel.wifi": "वाई-फ़ाई का पासवर्ड क्या है?",
  "hotel.clean": "कृपया मेरा कमरा साफ़ कर दीजिए",
  "hotel.ac": "एसी काम नहीं कर रहा है",
  "hotel.checkout": "चेक-आउट कितने बजे है?",
  "hotel.luggage": "क्या मैं अपना सामान यहाँ छोड़ सकता हूँ?",
  "shopping.how_much": "यह कितने का है?",
  "shopping.cheaper": "यह महँगा है, कुछ कम करेंगे?",
  "shopping.look": "क्या मैं देख सकता हूँ?",
  "shopping.color": "क्या यह किसी और रंग में है?",
  "shopping.receipt": "कृपया रसीद दीजिए",
  "shopping.exchange": "मैं पैसे कहाँ बदल सकता हूँ?",
  "shopping.atm": "सबसे नज़दीकी एटीएम कहाँ है?",
  "sights.open": "संग्रहालय कितने बजे खुलता है?",
  "sights.ticket": "प्रवेश टिकट कितने का है?",
  "sights.photo_allowed": "क्या मैं यहाँ फ़ोटो खींच सकता हूँ?",
  "sights.audioguide": "क्या ऑडियो गाइड है?",
  "sights.metro": "सबसे नज़दीकी मेट्रो स्टेशन कहाँ है?",
  "sights.toilet": "शौचालय कहाँ है?",
  "sights.photo_me": "क्या आप मेरी फ़ोटो खींच देंगे?",
  "emergency.help": "मदद कीजिए!",
  "emergency.ambulance": "एम्बुलेंस बुलाइए!",
  "emergency.police": "पुलिस को बुलाइए!",
  "emergency.doctor": "मुझे डॉक्टर की ज़रूरत है",
  "emergency.pharmacy": "सबसे नज़दीकी दवा की दुकान कहाँ है?",
  "emergency.lost": "मैं रास्ता भूल गया हूँ",
  "emergency.passport": "मेरा पासपोर्ट खो गया है"
}'::jsonb),
      -- Польский
      ('pl', '{
  "greeting.hello": "Dzień dobry!",
  "greeting.thanks": "Dziękuję!",
  "greeting.sorry": "Przepraszam",
  "greeting.bye": "Do widzenia!",
  "greeting.not_understand": "Nie rozumiem",
  "greeting.speak_ru": "Czy mówi się tu po rosyjsku?",
  "greeting.speak_en": "Czy mówi się tu po angielsku?",
  "greeting.slowly": "Proszę mówić wolniej",
  "restaurant.menu": "Poproszę menu",
  "restaurant.halal": "Czy to danie jest halal?",
  "restaurant.not_spicy": "Proszę nie na ostro",
  "restaurant.local_food": "Jakie macie lokalne dania?",
  "restaurant.plov": "Czy macie płow?",
  "restaurant.tea": "Poproszę dzbanek zielonej herbaty",
  "restaurant.bill": "Poproszę rachunek",
  "restaurant.card": "Czy mogę zapłacić kartą?",
  "taxi.address": "Proszę mnie zawieźć pod ten adres",
  "taxi.price_registan": "Ile kosztuje przejazd na plac Registan?",
  "taxi.agree_price": "Najpierw ustalmy cenę",
  "taxi.airport": "Na lotnisko, proszę",
  "taxi.station": "Na dworzec kolejowy, proszę",
  "taxi.stop": "Proszę się tu zatrzymać",
  "taxi.slower": "Proszę jechać wolniej",
  "taxi.wait": "Proszę na mnie zaczekać",
  "hotel.booked": "Mam rezerwację",
  "hotel.free_room": "Czy są wolne pokoje?",
  "hotel.breakfast": "O której jest śniadanie?",
  "hotel.wifi": "Jakie jest hasło do Wi-Fi?",
  "hotel.clean": "Proszę posprzątać mój pokój",
  "hotel.ac": "Klimatyzacja nie działa",
  "hotel.checkout": "O której trzeba zwolnić pokój?",
  "hotel.luggage": "Czy mogę zostawić tu bagaż?",
  "shopping.how_much": "Ile to kosztuje?",
  "shopping.cheaper": "To drogo, może być taniej?",
  "shopping.look": "Czy mogę zobaczyć?",
  "shopping.color": "Czy jest w innym kolorze?",
  "shopping.receipt": "Poproszę paragon",
  "shopping.exchange": "Gdzie mogę wymienić pieniądze?",
  "shopping.atm": "Gdzie jest najbliższy bankomat?",
  "sights.open": "O której otwierają muzeum?",
  "sights.ticket": "Ile kosztuje bilet wstępu?",
  "sights.photo_allowed": "Czy można tu robić zdjęcia?",
  "sights.audioguide": "Czy jest audioprzewodnik?",
  "sights.metro": "Gdzie jest najbliższa stacja metra?",
  "sights.toilet": "Gdzie jest toaleta?",
  "sights.photo_me": "Czy mogę prosić o zrobienie mi zdjęcia?",
  "emergency.help": "Pomocy!",
  "emergency.ambulance": "Proszę wezwać karetkę!",
  "emergency.police": "Proszę wezwać policję!",
  "emergency.doctor": "Potrzebuję lekarza",
  "emergency.pharmacy": "Gdzie jest najbliższa apteka?",
  "emergency.lost": "Nie wiem, gdzie jestem",
  "emergency.passport": "Zginął mi paszport"
}'::jsonb),
      -- Португальский
      ('pt', '{
  "greeting.hello": "Olá!",
  "greeting.thanks": "Obrigado!",
  "greeting.sorry": "Com licença",
  "greeting.bye": "Tchau!",
  "greeting.not_understand": "Não entendo",
  "greeting.speak_ru": "Você fala russo?",
  "greeting.speak_en": "Você fala inglês?",
  "greeting.slowly": "Fale mais devagar, por favor",
  "restaurant.menu": "O cardápio, por favor",
  "restaurant.halal": "Este prato é halal?",
  "restaurant.not_spicy": "Sem pimenta, por favor",
  "restaurant.local_food": "Quais pratos típicos vocês têm?",
  "restaurant.plov": "Vocês têm plov?",
  "restaurant.tea": "Um bule de chá verde, por favor",
  "restaurant.bill": "A conta, por favor",
  "restaurant.card": "Posso pagar com cartão?",
  "taxi.address": "Me leve a este endereço, por favor",
  "taxi.price_registan": "Quanto custa ir até a praça Registan?",
  "taxi.agree_price": "Vamos combinar o preço primeiro",
  "taxi.airport": "Para o aeroporto, por favor",
  "taxi.station": "Para a estação ferroviária, por favor",
  "taxi.stop": "Pare aqui, por favor",
  "taxi.slower": "Dirija mais devagar, por favor",
  "taxi.wait": "Espere por mim, por favor",
  "hotel.booked": "Tenho uma reserva",
  "hotel.free_room": "Vocês têm quarto livre?",
  "hotel.breakfast": "A que horas é o café da manhã?",
  "hotel.wifi": "Qual é a senha do Wi-Fi?",
  "hotel.clean": "Limpe meu quarto, por favor",
  "hotel.ac": "O ar-condicionado não funciona",
  "hotel.checkout": "A que horas é o check-out?",
  "hotel.luggage": "Posso deixar minha bagagem aqui?",
  "shopping.how_much": "Quanto custa isto?",
  "shopping.cheaper": "É caro, pode fazer mais barato?",
  "shopping.look": "Posso dar uma olhada?",
  "shopping.color": "Tem em outra cor?",
  "shopping.receipt": "Pode me dar o recibo, por favor?",
  "shopping.exchange": "Onde posso trocar dinheiro?",
  "shopping.atm": "Onde fica o caixa eletrônico mais próximo?",
  "sights.open": "A que horas o museu abre?",
  "sights.ticket": "Quanto custa o ingresso?",
  "sights.photo_allowed": "Posso tirar fotos aqui?",
  "sights.audioguide": "Tem audioguia?",
  "sights.metro": "Onde fica a estação de metrô mais próxima?",
  "sights.toilet": "Onde fica o banheiro?",
  "sights.photo_me": "Você pode tirar uma foto minha?",
  "emergency.help": "Socorro!",
  "emergency.ambulance": "Chame uma ambulância!",
  "emergency.police": "Chame a polícia!",
  "emergency.doctor": "Preciso de um médico",
  "emergency.pharmacy": "Onde fica a farmácia mais próxima?",
  "emergency.lost": "Estou perdido",
  "emergency.passport": "Perdi meu passaporte"
}'::jsonb),
      -- Украинский
      ('uk', '{
  "greeting.hello": "Добрий день!",
  "greeting.thanks": "Дякую!",
  "greeting.sorry": "Перепрошую",
  "greeting.bye": "До побачення!",
  "greeting.not_understand": "Я не розумію",
  "greeting.speak_ru": "Ви говорите російською?",
  "greeting.speak_en": "Ви говорите англійською?",
  "greeting.slowly": "Говоріть, будь ласка, повільніше",
  "restaurant.menu": "Дайте, будь ласка, меню",
  "restaurant.halal": "Ця страва халяль?",
  "restaurant.not_spicy": "Не гостре, будь ласка",
  "restaurant.local_food": "Які національні страви у вас є?",
  "restaurant.plov": "У вас є плов?",
  "restaurant.tea": "Чайник зеленого чаю, будь ласка",
  "restaurant.bill": "Рахунок, будь ласка",
  "restaurant.card": "Можна оплатити карткою?",
  "taxi.address": "Відвезіть мене за цією адресою, будь ласка",
  "taxi.price_registan": "Скільки коштує доїхати до площі Регістан?",
  "taxi.agree_price": "Спершу домовмося про ціну",
  "taxi.airport": "В аеропорт, будь ласка",
  "taxi.station": "На вокзал, будь ласка",
  "taxi.stop": "Зупиніться тут, будь ласка",
  "taxi.slower": "Їдьте, будь ласка, повільніше",
  "taxi.wait": "Зачекайте на мене, будь ласка",
  "hotel.booked": "У мене заброньовано номер",
  "hotel.free_room": "У вас є вільний номер?",
  "hotel.breakfast": "О котрій сніданок?",
  "hotel.wifi": "Який пароль від Wi-Fi?",
  "hotel.clean": "Приберіть, будь ласка, у номері",
  "hotel.ac": "Не працює кондиціонер",
  "hotel.checkout": "О котрій потрібно звільнити номер?",
  "hotel.luggage": "Можна залишити у вас багаж?",
  "shopping.how_much": "Скільки це коштує?",
  "shopping.cheaper": "Дорогувато, можна дешевше?",
  "shopping.look": "Можна подивитися?",
  "shopping.color": "Є інший колір?",
  "shopping.receipt": "Дайте, будь ласка, чек",
  "shopping.exchange": "Де можна обміняти гроші?",
  "shopping.atm": "Де найближчий банкомат?",
  "sights.open": "О котрій відчиняється музей?",
  "sights.ticket": "Скільки коштує вхідний квиток?",
  "sights.photo_allowed": "Тут можна фотографувати?",
  "sights.audioguide": "Тут є аудіогід?",
  "sights.metro": "Де найближча станція метро?",
  "sights.toilet": "Де туалет?",
  "sights.photo_me": "Можете мене сфотографувати?",
  "emergency.help": "Допоможіть!",
  "emergency.ambulance": "Викличте швидку!",
  "emergency.police": "Викличте поліцію!",
  "emergency.doctor": "Мені потрібен лікар",
  "emergency.pharmacy": "Де найближча аптека?",
  "emergency.lost": "Я не знаю, де я",
  "emergency.passport": "У мене зник паспорт"
}'::jsonb),
      -- Нидерландский
      ('nl', '{
  "greeting.hello": "Hallo!",
  "greeting.thanks": "Dank u wel!",
  "greeting.sorry": "Pardon",
  "greeting.bye": "Tot ziens!",
  "greeting.not_understand": "Ik begrijp het niet",
  "greeting.speak_ru": "Spreekt u Russisch?",
  "greeting.speak_en": "Spreekt u Engels?",
  "greeting.slowly": "Kunt u langzamer spreken?",
  "restaurant.menu": "Mag ik de menukaart, alstublieft?",
  "restaurant.halal": "Is dit gerecht halal?",
  "restaurant.not_spicy": "Niet pittig, alstublieft",
  "restaurant.local_food": "Welke lokale gerechten heeft u?",
  "restaurant.plov": "Heeft u plov?",
  "restaurant.tea": "Een pot groene thee, alstublieft",
  "restaurant.bill": "De rekening, alstublieft",
  "restaurant.card": "Kan ik met een kaart betalen?",
  "taxi.address": "Breng me naar dit adres, alstublieft",
  "taxi.price_registan": "Hoeveel kost het naar het Registanplein?",
  "taxi.agree_price": "Laten we eerst de prijs afspreken",
  "taxi.airport": "Naar het vliegveld, alstublieft",
  "taxi.station": "Naar het treinstation, alstublieft",
  "taxi.stop": "Stop hier, alstublieft",
  "taxi.slower": "Rijd langzamer, alstublieft",
  "taxi.wait": "Wacht op mij, alstublieft",
  "hotel.booked": "Ik heb een reservering",
  "hotel.free_room": "Heeft u een kamer vrij?",
  "hotel.breakfast": "Hoe laat is het ontbijt?",
  "hotel.wifi": "Wat is het wifi-wachtwoord?",
  "hotel.clean": "Kunt u mijn kamer schoonmaken?",
  "hotel.ac": "De airco werkt niet",
  "hotel.checkout": "Hoe laat moet ik uitchecken?",
  "hotel.luggage": "Kan ik mijn bagage hier laten?",
  "shopping.how_much": "Hoeveel kost dit?",
  "shopping.cheaper": "Dat is duur, kan het goedkoper?",
  "shopping.look": "Mag ik even kijken?",
  "shopping.color": "Heeft u het in een andere kleur?",
  "shopping.receipt": "Mag ik de bon, alstublieft?",
  "shopping.exchange": "Waar kan ik geld wisselen?",
  "shopping.atm": "Waar is de dichtstbijzijnde geldautomaat?",
  "sights.open": "Hoe laat gaat het museum open?",
  "sights.ticket": "Hoeveel kost een toegangskaartje?",
  "sights.photo_allowed": "Mag ik hier foto’s maken?",
  "sights.audioguide": "Is er een audiogids?",
  "sights.metro": "Waar is het dichtstbijzijnde metrostation?",
  "sights.toilet": "Waar is het toilet?",
  "sights.photo_me": "Kunt u een foto van mij maken?",
  "emergency.help": "Help!",
  "emergency.ambulance": "Bel een ambulance!",
  "emergency.police": "Bel de politie!",
  "emergency.doctor": "Ik heb een dokter nodig",
  "emergency.pharmacy": "Waar is de dichtstbijzijnde apotheek?",
  "emergency.lost": "Ik ben verdwaald",
  "emergency.passport": "Ik ben mijn paspoort kwijt"
}'::jsonb),
      -- Иврит
      ('he', '{
  "greeting.hello": "שלום!",
  "greeting.thanks": "תודה!",
  "greeting.sorry": "סליחה",
  "greeting.bye": "להתראות!",
  "greeting.not_understand": "אני לא מבין",
  "greeting.speak_ru": "אתה מדבר רוסית?",
  "greeting.speak_en": "אתה מדבר אנגלית?",
  "greeting.slowly": "דבר לאט יותר, בבקשה",
  "restaurant.menu": "אפשר תפריט, בבקשה?",
  "restaurant.halal": "המנה הזאת חלאל?",
  "restaurant.not_spicy": "לא חריף, בבקשה",
  "restaurant.local_food": "אילו מאכלים מקומיים יש לכם?",
  "restaurant.plov": "יש לכם פלוב?",
  "restaurant.tea": "קנקן תה ירוק, בבקשה",
  "restaurant.bill": "חשבון, בבקשה",
  "restaurant.card": "אפשר לשלם בכרטיס?",
  "taxi.address": "קח אותי לכתובת הזאת, בבקשה",
  "taxi.price_registan": "כמה עולה הנסיעה לכיכר רגיסטן?",
  "taxi.agree_price": "בוא נסכם קודם על המחיר",
  "taxi.airport": "לשדה התעופה, בבקשה",
  "taxi.station": "לתחנת הרכבת, בבקשה",
  "taxi.stop": "עצור כאן, בבקשה",
  "taxi.slower": "סע לאט יותר, בבקשה",
  "taxi.wait": "חכה לי, בבקשה",
  "hotel.booked": "יש לי הזמנה",
  "hotel.free_room": "יש לכם חדר פנוי?",
  "hotel.breakfast": "באיזו שעה ארוחת הבוקר?",
  "hotel.wifi": "מה הסיסמה של ה-Wi-Fi?",
  "hotel.clean": "אפשר לנקות את החדר שלי, בבקשה?",
  "hotel.ac": "המזגן לא עובד",
  "hotel.checkout": "באיזו שעה צריך לפנות את החדר?",
  "hotel.luggage": "אפשר להשאיר כאן את המזוודות?",
  "shopping.how_much": "כמה זה עולה?",
  "shopping.cheaper": "זה יקר, אפשר יותר בזול?",
  "shopping.look": "אפשר להסתכל?",
  "shopping.color": "יש צבע אחר?",
  "shopping.receipt": "אפשר קבלה, בבקשה?",
  "shopping.exchange": "איפה אפשר להחליף כסף?",
  "shopping.atm": "איפה הכספומט הקרוב?",
  "sights.open": "באיזו שעה נפתח המוזיאון?",
  "sights.ticket": "כמה עולה כרטיס כניסה?",
  "sights.photo_allowed": "מותר לצלם כאן?",
  "sights.audioguide": "יש מדריך קולי?",
  "sights.metro": "איפה תחנת המטרו הקרובה?",
  "sights.toilet": "איפה השירותים?",
  "sights.photo_me": "אפשר לבקש שתצלם אותי?",
  "emergency.help": "הצילו!",
  "emergency.ambulance": "תזמינו אמבולנס!",
  "emergency.police": "תקראו למשטרה!",
  "emergency.doctor": "אני צריך רופא",
  "emergency.pharmacy": "איפה בית המרקחת הקרוב?",
  "emergency.lost": "הלכתי לאיבוד",
  "emergency.passport": "איבדתי את הדרכון"
}'::jsonb),
      -- Урду
      ('ur', '{
  "greeting.hello": "السلام علیکم!",
  "greeting.thanks": "شکریہ!",
  "greeting.sorry": "معاف کیجیے",
  "greeting.bye": "خدا حافظ!",
  "greeting.not_understand": "میں نہیں سمجھا",
  "greeting.speak_ru": "کیا آپ روسی بولتے ہیں؟",
  "greeting.speak_en": "کیا آپ انگریزی بولتے ہیں؟",
  "greeting.slowly": "براہِ کرم آہستہ بولیے",
  "restaurant.menu": "براہِ کرم مینو دیجیے",
  "restaurant.halal": "کیا یہ کھانا حلال ہے؟",
  "restaurant.not_spicy": "براہِ کرم مرچ نہ ڈالیے",
  "restaurant.local_food": "آپ کے پاس کون سے مقامی کھانے ہیں؟",
  "restaurant.plov": "کیا آپ کے پاس پلاؤ ہے؟",
  "restaurant.tea": "براہِ کرم ایک چائے دانی سبز چائے",
  "restaurant.bill": "براہِ کرم بل لائیے",
  "restaurant.card": "کیا میں کارڈ سے ادائیگی کر سکتا ہوں؟",
  "taxi.address": "براہِ کرم مجھے اس پتے پر لے چلیے",
  "taxi.price_registan": "ریگستان چوک تک کتنے پیسے لگیں گے؟",
  "taxi.agree_price": "پہلے کرایہ طے کر لیتے ہیں",
  "taxi.airport": "براہِ کرم ہوائی اڈے چلیے",
  "taxi.station": "براہِ کرم ریلوے اسٹیشن چلیے",
  "taxi.stop": "براہِ کرم یہاں روکیے",
  "taxi.slower": "براہِ کرم آہستہ چلائیے",
  "taxi.wait": "براہِ کرم میرا انتظار کیجیے",
  "hotel.booked": "میری بکنگ ہے",
  "hotel.free_room": "کیا کوئی کمرہ خالی ہے؟",
  "hotel.breakfast": "ناشتہ کتنے بجے ہے؟",
  "hotel.wifi": "وائی فائی کا پاس ورڈ کیا ہے؟",
  "hotel.clean": "براہِ کرم میرا کمرہ صاف کر دیجیے",
  "hotel.ac": "اے سی کام نہیں کر رہا",
  "hotel.checkout": "کمرہ کتنے بجے خالی کرنا ہے؟",
  "hotel.luggage": "کیا میں اپنا سامان یہاں چھوڑ سکتا ہوں؟",
  "shopping.how_much": "یہ کتنے کا ہے؟",
  "shopping.cheaper": "یہ مہنگا ہے، کچھ کم کریں گے؟",
  "shopping.look": "کیا میں دیکھ سکتا ہوں؟",
  "shopping.color": "کیا یہ کسی اور رنگ میں ہے؟",
  "shopping.receipt": "براہِ کرم رسید دیجیے",
  "shopping.exchange": "میں پیسے کہاں تبدیل کر سکتا ہوں؟",
  "shopping.atm": "قریب ترین اے ٹی ایم کہاں ہے؟",
  "sights.open": "عجائب گھر کتنے بجے کھلتا ہے؟",
  "sights.ticket": "داخلے کا ٹکٹ کتنے کا ہے؟",
  "sights.photo_allowed": "کیا میں یہاں تصویر کھینچ سکتا ہوں؟",
  "sights.audioguide": "کیا آڈیو گائیڈ ہے؟",
  "sights.metro": "قریب ترین میٹرو اسٹیشن کہاں ہے؟",
  "sights.toilet": "بیت الخلا کہاں ہے؟",
  "sights.photo_me": "کیا آپ میری تصویر کھینچ دیں گے؟",
  "emergency.help": "مدد کیجیے!",
  "emergency.ambulance": "ایمبولینس بلائیے!",
  "emergency.police": "پولیس کو بلائیے!",
  "emergency.doctor": "مجھے ڈاکٹر کی ضرورت ہے",
  "emergency.pharmacy": "قریب ترین دوا خانہ کہاں ہے؟",
  "emergency.lost": "میں راستہ بھول گیا ہوں",
  "emergency.passport": "میرا پاسپورٹ گم ہو گیا ہے"
}'::jsonb),
      -- Индонезийский
      ('id', '{
  "greeting.hello": "Halo!",
  "greeting.thanks": "Terima kasih!",
  "greeting.sorry": "Permisi",
  "greeting.bye": "Sampai jumpa!",
  "greeting.not_understand": "Saya tidak mengerti",
  "greeting.speak_ru": "Apakah Anda bisa berbahasa Rusia?",
  "greeting.speak_en": "Apakah Anda bisa berbahasa Inggris?",
  "greeting.slowly": "Tolong bicara lebih pelan",
  "restaurant.menu": "Boleh minta menunya?",
  "restaurant.halal": "Apakah makanan ini halal?",
  "restaurant.not_spicy": "Tolong jangan pedas",
  "restaurant.local_food": "Ada makanan khas apa di sini?",
  "restaurant.plov": "Apakah ada plov?",
  "restaurant.tea": "Tolong satu teko teh hijau",
  "restaurant.bill": "Tolong minta tagihannya",
  "restaurant.card": "Bisa bayar pakai kartu?",
  "taxi.address": "Tolong antar saya ke alamat ini",
  "taxi.price_registan": "Berapa ongkos ke Alun-alun Registan?",
  "taxi.agree_price": "Mari sepakati harganya dulu",
  "taxi.airport": "Tolong ke bandara",
  "taxi.station": "Tolong ke stasiun kereta",
  "taxi.stop": "Tolong berhenti di sini",
  "taxi.slower": "Tolong menyetir lebih pelan",
  "taxi.wait": "Tolong tunggu saya",
  "hotel.booked": "Saya sudah pesan kamar",
  "hotel.free_room": "Apakah ada kamar kosong?",
  "hotel.breakfast": "Sarapan jam berapa?",
  "hotel.wifi": "Apa kata sandi Wi-Fi-nya?",
  "hotel.clean": "Tolong bersihkan kamar saya",
  "hotel.ac": "AC-nya tidak berfungsi",
  "hotel.checkout": "Jam berapa harus check-out?",
  "hotel.luggage": "Boleh titip koper di sini?",
  "shopping.how_much": "Ini berapa harganya?",
  "shopping.cheaper": "Mahal, bisa lebih murah?",
  "shopping.look": "Boleh saya lihat?",
  "shopping.color": "Ada warna lain?",
  "shopping.receipt": "Boleh minta struknya?",
  "shopping.exchange": "Di mana bisa menukar uang?",
  "shopping.atm": "Di mana ATM terdekat?",
  "sights.open": "Museum buka jam berapa?",
  "sights.ticket": "Berapa harga tiket masuk?",
  "sights.photo_allowed": "Boleh foto di sini?",
  "sights.audioguide": "Apakah ada panduan audio?",
  "sights.metro": "Di mana stasiun metro terdekat?",
  "sights.toilet": "Di mana toilet?",
  "sights.photo_me": "Bisa tolong fotokan saya?",
  "emergency.help": "Tolong!",
  "emergency.ambulance": "Panggil ambulans!",
  "emergency.police": "Panggil polisi!",
  "emergency.doctor": "Saya butuh dokter",
  "emergency.pharmacy": "Di mana apotek terdekat?",
  "emergency.lost": "Saya tersesat",
  "emergency.passport": "Paspor saya hilang"
}'::jsonb),
      -- Малайский
      ('ms', '{
  "greeting.hello": "Helo!",
  "greeting.thanks": "Terima kasih!",
  "greeting.sorry": "Maafkan saya",
  "greeting.bye": "Selamat tinggal!",
  "greeting.not_understand": "Saya tidak faham",
  "greeting.speak_ru": "Adakah anda bertutur bahasa Rusia?",
  "greeting.speak_en": "Adakah anda bertutur bahasa Inggeris?",
  "greeting.slowly": "Tolong cakap perlahan sedikit",
  "restaurant.menu": "Boleh saya dapatkan menu?",
  "restaurant.halal": "Adakah makanan ini halal?",
  "restaurant.not_spicy": "Tolong jangan pedas",
  "restaurant.local_food": "Apakah makanan tempatan yang ada?",
  "restaurant.plov": "Ada plov?",
  "restaurant.tea": "Tolong beri satu teko teh hijau",
  "restaurant.bill": "Tolong beri bil",
  "restaurant.card": "Boleh bayar dengan kad?",
  "taxi.address": "Tolong bawa saya ke alamat ini",
  "taxi.price_registan": "Berapa tambang ke Dataran Registan?",
  "taxi.agree_price": "Mari setuju harga dahulu",
  "taxi.airport": "Tolong ke lapangan terbang",
  "taxi.station": "Tolong ke stesen kereta api",
  "taxi.stop": "Tolong berhenti di sini",
  "taxi.slower": "Tolong pandu perlahan sedikit",
  "taxi.wait": "Tolong tunggu saya",
  "hotel.booked": "Saya ada tempahan",
  "hotel.free_room": "Ada bilik kosong?",
  "hotel.breakfast": "Sarapan pukul berapa?",
  "hotel.wifi": "Apakah kata laluan Wi-Fi?",
  "hotel.clean": "Tolong kemaskan bilik saya",
  "hotel.ac": "Penyaman udara tidak berfungsi",
  "hotel.checkout": "Pukul berapa perlu daftar keluar?",
  "hotel.luggage": "Boleh saya tinggalkan bagasi di sini?",
  "shopping.how_much": "Berapa harga ini?",
  "shopping.cheaper": "Mahal, boleh murah sikit?",
  "shopping.look": "Boleh saya tengok?",
  "shopping.color": "Ada warna lain?",
  "shopping.receipt": "Boleh beri resit?",
  "shopping.exchange": "Di mana boleh tukar wang?",
  "shopping.atm": "Di mana ATM terdekat?",
  "sights.open": "Muzium buka pukul berapa?",
  "sights.ticket": "Berapa harga tiket masuk?",
  "sights.photo_allowed": "Boleh ambil gambar di sini?",
  "sights.audioguide": "Ada panduan audio?",
  "sights.metro": "Di mana stesen metro terdekat?",
  "sights.toilet": "Di mana tandas?",
  "sights.photo_me": "Boleh tolong ambil gambar saya?",
  "emergency.help": "Tolong!",
  "emergency.ambulance": "Panggil ambulans!",
  "emergency.police": "Panggil polis!",
  "emergency.doctor": "Saya perlukan doktor",
  "emergency.pharmacy": "Di mana farmasi terdekat?",
  "emergency.lost": "Saya sesat",
  "emergency.passport": "Pasport saya hilang"
}'::jsonb)
           ) v(lang, phrases)
               cross join lateral jsonb_each(v.phrases) x
      group by x.key) t
where t.code = p.code
  and not p.texts @> t.texts;

commit;


-- =====================================================================================
-- Проверка после накатки (по одному запросу)
-- =====================================================================================
-- Языки: ждём 133, из них популярных 19, с голосовым вводом 6, с запасным переводчиком 10.
-- select count(*), count(popular_order), count(*) filter (where stt), count(*) filter (where rsvoice)
-- from project.ti_translator_languages where state = 1;
--
-- Функций стало 14 (ti_translator_langs удалена).
-- select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
-- where n.nspname = 'project' and p.proname like 'ti\_translator\_%';
--
-- Фразы: у каждой 27 языков — одна строка: 27, 53.
-- select (select count(*) from jsonb_object_keys(texts)) as languages, count(*) from project.ti_translator_phrases group by 1;
