# Технический аудит petit-mcp

Дата: 30 декабря 2026. Предмет: [petit-mcp](https://github.com/Wolfsblvt/petit-mcp) на коммите [`b314082`](https://github.com/Wolfsblvt/petit-mcp/tree/b314082aa216610c86648487ef9a067378c9e6eb).
Все ссылки на код ведут на этот коммит, поэтому номера строк не съедут.

## Коротко

- petit-mcp полезен как библиотека расчётов. Правила подарков, распределение ингредиентов, условия ловли, скрещивание цветов и разбор грядки можно брать готовыми.
- Готового приложения для Windows на русском там нет. Есть консольный план на английском, сервер для ИИ-ассистентов и приложение для iPhone.
- Два расчёта из задачи в проекте отсутствуют полностью: совместные ужины и построение схемы посадки. Их делаем сами.
- Планировщики проекта сами ходят в сеть за справочником. Мы проверили: если подставить им наш сохранённый справочник, часть из них работает без сети и сразу отдаёт русские названия.
- Содержимое сумки из аккаунта получить нельзя. Остаются скриншоты и ручной ввод.
- Решение: подключить petit-mcp как зависимость на точном коммите. Ветку проекта не заводим, код не копируем.

## Что вошло в первую версию

Аудит написан до разработки, поэтому таблица ниже показывает план. При работе часть решений изменилась.

| Часть petit-mcp | Как используется |
|---|---|
| Признаки предметов для вкусов, [`gift_finder.item_tags`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/gift_finder.py#L60) | Вызывается напрямую, когда собирается или обновляется справочник |
| Реакции соседей, пары цветов, условия ловли, продукты для блюд | Служат эталоном: [тесты](../tests/test_upstream.py) сверяют с ними расчёты Петитки на одном справочнике |
| Остальное | Не используется |

Почему расчёты всё-таки свои:

- Каждая функция petit-mcp делит запасы внутри себя. Петитке нужен один общий счёт, чтобы предмет не достался сразу подарку, блюду и цели.
- Функции сами читают справочник из сети, а их ответы это готовые английские фразы.
- Загрузка модулей занимает до семи секунд, а план пересчитывается после каждого нажатия за сотые доли секунды.

## Что проверяли

| Проверка | Результат |
|---|---|
| Состояние проекта | Создан 11 декабря 2026. 1517 коммитов, 790 файлов, выпусков нет. Авторы называют стадию pre-alpha |
| Установка `uv sync --locked` | 13 секунд, без ошибок |
| `petit-plan --sample` | Показывает план на вымышленных данных, аккаунт не нужен, код выхода 0 |
| Интерактивный пример | Пропуск, возврат, выбор планеты, сравнение и выход работают, код выхода 0 |
| Тесты | Все 82 модуля без браузера загружаются. Не проходят три отдельных теста, причины ниже |
| Тесты с браузером | Не запускали |
| Функции проекта на нашем справочнике | Запустили с отключённой сетью, результаты в разделе J |

Первый прогон тестов показал 17 незагруженных модулей. Причина в способе запуска: проект требует `unittest discover -s tests`. С ним все они загрузились.
Часть тестов проект пропускает сам, например тесты с базой PostgreSQL.

### Три непройденных теста

Все три связаны со средой Windows. Ошибок в расчётах за ними нет.

| Тест | Причина |
|---|---|
| [`test_old_journal_keeps_a_name_when_a_galaxy_is_added`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/tests/test_starting.py#L255) | Проверка проходит, падает уборка после неё. Тест не закрывает соединение с SQLite, а Windows не удаляет открытый файл (WinError 32) |
| [`test_plain_string_arguments_that_bypass_catalogue_lookup`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/tests/test_ios_localizations.py#L50) | Тест ждёт путь `App/Example.swift`, Windows пишет `App\Example.swift`. Проверка относится только к iPhone |
| [`test_local_player_can_include_their_own_private_pages`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/tests/test_journal_book.py#L623) | Тест ждёт права файла `0600`. В Windows таких прав нет, Python показывает `0666` |

Из третьего теста есть вывод: на Windows файл книги защищён только правами папки пользователя, отдельного запрета проект не ставит.

## Как устроен проект

- Ядро на Python: [products/mcp/petit_mcp](https://github.com/Wolfsblvt/petit-mcp/tree/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp). Это 108 модулей. Файл `server.py` объявляет около 200 инструментов для ассистентов.
- Приложение для iPhone и iPad на Swift: [products/ios](https://github.com/Wolfsblvt/petit-mcp/tree/b314082aa216610c86648487ef9a067378c9e6eb/products/ios). Многие расчёты там написаны второй раз, отдельно от Python.
- Расширение Chrome для чтения страниц HoYoLAB: [products/chrome](https://github.com/Wolfsblvt/petit-mcp/tree/b314082aa216610c86648487ef9a067378c9e6eb/products/chrome).
- Сборка для Windows: [distribution/windows](https://github.com/Wolfsblvt/petit-mcp/tree/b314082aa216610c86648487ef9a067378c9e6eb/distribution/windows). Это архив с Python и набором `.cmd`, которые открывают консоль.

## Главная таблица

Статусы: **готово** (вызываем как есть), **адаптировать** (есть основа, нужна подгонка), **разработать** (делаем сами), **недоступно** (данных или способа нет).

| Область | Что есть в petit-mcp | Статус | Решение в Петитке |
|---|---|---|---|
| A. Реакция соседа на предмет | [`gift_finder.item_tags`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/gift_finder.py#L60) и [`gift_finder.reaction`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/gift_finder.py#L97): точные подарки, вкусы, противоречия, «неизвестно» | готово | Вызываем напрямую. Карточку соседа приводим к форме исходного API |
| A. Обход соседей с подарками | [`neighbors.pack_round`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/neighbors.py#L797) и [`neighbors.allocate_gifts`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/neighbors.py#L1285): один подарок на остановку из общей сумки | адаптировать | Свой план на общем счёте запасов, реакции берём у проекта |
| A. Дружба, дни рождения, привычки | [`neighbor_bonds.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/neighbor_bonds.py#L153), [`neighbors.birthdays`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/neighbors.py#L877), [`neighbors.pastimes`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/neighbors.py#L414) | адаптировать | Данные берём из своего снимка, показываем по-русски |
| A. Совместные ужины | Ничего. Поиск по коду и документам пустой | разработать | Свой планировщик: два ужина в неделю, сосед не чаще раза в день, два блюда |
| B. Хватит ли ингредиентов | [`ingredients.compare_stock`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/ingredients.py#L209), [`ingredients.largest_batch`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/ingredients.py#L364): точное распределение с заменами | готово | Подход тот же, но свой расчёт в общем счёте: он ещё и бережёт дорогие предметы |
| B. Что приготовить | [`recipes.pantry_dishes`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/recipes.py#L919), [`cooking_progress.progression`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/cooking_progress.py#L431) | адаптировать | Свой выбор блюд по снимку, правила уровней сверяем с проектом |
| B. Прибыль от готовки | [`dough.cooking`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/dough.py#L122) и [`cooking_value.estimate`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/cooking_value.py#L48): блюдо против продажи тех же продуктов | адаптировать | Формулу бонуса мастерства берём у проекта, план на несколько блюд сразу делаем сами |
| B. Продажа урожая | [`harvest.harvest_sale`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/harvest.py#L330), [`market.crop_quotes`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/market.py#L52): дом или одна поездка к покупателю | адаптировать | Цены дня игрок вводит сам |
| C. Что ловится сейчас | [`catching.creature_fit`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/catching.py#L173), [`catching.from_table`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/catching.py#L540): область, сезон, час, погода | готово | Вызываем напрямую, меняем только вид записи области |
| C. Экспедиция | [`voyage.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/voyage.py#L485): выбор островка, спутники, что взять | адаптировать | Свой выбор островка по целям игрока, условия ловли от проекта |
| C. Коллекции и галерея | [`hunting.museum_donations`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/hunting.py#L454), [`omnidex_rewards.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/omnidex_rewards.py#L116) | адаптировать | Свои отметки «найдено» и «сдано», пороги наград из снимка |
| D. Цепочка скрещивания | [`flower_breeding.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/flower_breeding.py#L156): путь от семян до цветка, чего не хватает | готово | Вызываем на своём справочнике |
| D. Схема посадки цветов | Нет | разработать | Свой построитель сетки |
| E. Разбор грядки для редкого сорта | [`crop_breeding.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/crop_breeding.py#L181): куда сеять, что не трогать, что пересадить | готово | Вызываем на своём справочнике, советы пишем по-русски |
| E. Построение грядки с нуля | Только пример 2×2 в [`crop_breeding.first_steps`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/crop_breeding.py#L159) | разработать | Свой построитель сетки под размер участка |
| E. Что посадить | [`planting.compare`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/planting.py#L12): цена семян, цена урожая, неделя спроса | адаптировать | Добавляем дни роста и шансы сортов, которые проект не использует |
| F. Профиль, счётчики и список соседей | [`account.snapshot`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/account.py#L120), [`connect.collect`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/connect.py#L232), расширение Chrome | адаптировать | В первую версию не входит: нужен вход в аккаунт, проверить его негде |
| F. Сумка, рецепты и находки из аккаунта | Официальная карточка их не отдаёт | недоступно | Скриншоты и ручной ввод |
| F. Чтение скриншотов | Только на iPhone: Swift и Apple Vision | разработать | Модель PaddleOCR для текста и сравнение иконок на компьютере, всегда с проверкой игроком |
| F. Ручной ввод | Команды в консоли и инструменты ассистента | разработать | Обычные экраны с поиском по русским названиям |
| G. Хранение, копии, отмена | [`journal.Journal`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/journal.py#L31), [`transfer.export_player`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/transfer.py#L284): SQLite и перенос, отмена лишь для части действий | разработать | Своё хранилище, где отменяется любое изменение |
| H. Окно для Windows | Консоль и `.cmd` | разработать | Своё окно и переносимый архив |
| I. Русские названия | [`catalogue.localized`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/catalogue.py#L500) понимает язык `rus` | готово | Русские имена сохранены в снимке |
| I. Русский интерфейс | Консоль на английском, приложение iPhone на английском и немецком | разработать | Все тексты пишем сами |
| J. Работа без сети | [`catalogue.fetch`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/catalogue.py#L103) хранит ранее открытые таблицы не дольше недели | адаптировать | Полный снимок справочника внутри приложения |
| План на день | [`planning.plan_goals`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/planning.py#L375), [`before_reset.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/before_reset.py#L397): цели по приоритету и времени | адаптировать | Свой план, который собирает советы всех разделов |

## A. Соседи, подарки, ужины

**Есть.** [`gift_finder.item_tags`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/gift_finder.py#L60) собирает признаки предмета: цвет, стиль, тип блюда, состав.
[`gift_finder.reaction`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/gift_finder.py#L97) сравнивает их с карточкой соседа и отвечает «любит», «нравится», «не нравится», «противоречиво» или «неизвестно» с причиной.
[`neighbors.allocate_gifts`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/neighbors.py#L1285) раздаёт подарки из одной сумки, поэтому один предмет не достанется двоим. [`visits.GiftReports`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/visits.py#L61) замечает, что после пересчёта сумки игрок уже что-то подарил.

**Нет.** Подарков раздаётся столько, сколько возможно, но сила реакции на всех соседей сразу не сравнивается: любимый предмет может уйти тому, кому он просто нравится. Совместные ужины не упомянуты ни в Python, ни в Swift.

**Решение.** Реакции берём у проекта, распределение делаем на общем счёте. Для ужинов берём правила из [справочника сообщества](https://miracleparade.com/guides/neighbor-hangouts):
нужен 5-й уровень повара и разговор с Мобаем, сосед должен жить на планете, подаются два блюда. Доступны два ужина в неделю, с одним соседом не чаще раза в день.
День обновления недельного счётчика справочник называет неизвестным, поэтому приложение не должно его угадывать.

## B. Готовка и экономика

**Есть.** [`ingredients.compare_stock`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/ingredients.py#L209) решает задачу точно: если яблоко нужно в двух местах, оно уйдёт туда, где замены нет. Отдельно отмечено, какие запасы игрок не считал.
[`spare.allocate`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/spare.py#L216) один раз откладывает продукты под цели, изученные рецепты и личный запас игрока. Значит, общий учёт запасов в проекте частично есть.
[`dough.cooking`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/dough.py#L122) сравнивает цену блюда с продажей тех же продуктов. Мнение, что расчёта прибыли там нет, код не подтверждает.

**Нет.**
- Каждое блюдо сравнивается отдельно. Лучший набор блюд на весь день не подбирается.
- Считается удачная готовка. Шанс неудачи (8% у новичка по таблице справочника) и выход двухзвёздных блюд в расчёт не входят.
- Чудесный пир исключён, потому что это случайный результат.
- Живые цены рынка приходят только со страницы Starmigo, которую читает подключённый браузер.

**Решение.** Бонус мастерства берём через [`cooking_value.SaleReference`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/cooking_value.py#L6): на нашем снимке он прочитал все четыре ступени (0, 10, 15 и 20%). Свой счёт запасов один на все разделы.

## C. Экспедиции и коллекции

**Есть.** [`catching.rule_fit`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/catching.py#L158) честно различает «подходит», «ограничений нет» и «не понять». На границе смены, ровно в 6 и 18 часов, ответ «не подтверждено», так как источник не говорит, к какой половине суток относится этот час.
[`catching.shared_spots`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/catching.py#L343) ищет место, где ловится больше всего недостающих видов. [`voyage.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/voyage.py#L485) выбирает островок по целям и учитывает якоря, спутников и доступность.
[`hunting.museum_donations`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/hunting.py#L454) сводит отметки о сдаче по экспозициям.

**Нет.** Шанса встретить нужное существо нет ни в проекте, ни в справочнике. Шансы добычи камня и фруктов и шансы звёзд улова справочник публикует (таблицы `drops` и `catching`), но расчёты проекта на них не опираются. Список островков, открытых сегодня, программа узнать не может, его видит только игрок.

**Решение.** Условия ловли берём у проекта. Мы прогнали их на всех 317 существах снимка: зимой в 22:00 в Хэся по спискам доступно 124.

## D. Цветы

**Есть.** [`flower_breeding.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/flower_breeding.py#L156) строит цепочку до нужного цветка, вычитает имеющиеся цветы и бережёт отложенное под рецепты. Самая длинная цепочка в справочнике состоит из семи шагов и ведёт к звёздному колокольчику.

**Нет.** Схемы посадки. Числа попыток и вероятности: проект прямо пишет, что скрещивание может потребовать нескольких попыток. Если у цветка несколько пар, сравнивается только нехватка ближайших родителей, но сейчас такой цветок всего один.
Для трёх петуний (лавандовой, рассветной, небесно-голубой) справочник не называет ни семян, ни пары. Их надо показывать как «способ неизвестен».

## E. Огород и редкие сорта

**Есть.** [`crop_breeding.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/crop_breeding.py#L181) принимает описание клеток и отвечает, куда сеять, какие растения не трогать и что пересадить. Правило: созревшие наливное и удивительное растения одной культуры стоят в одном квадрате 2×2 с посевом.
[`farming.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/farming.py#L156) добавляет требования к навыку и уход.

**Нет.** План грядки с нуля под размер участка. Проект анализирует то, что уже посажено.

**Проект отстаёт от справочника в двух местах.**
- [`planting.compare`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/planting.py#L12) сообщает, что срок роста нигде не указан. В таблице `crop-grades` он уже есть: один день у 4 культур и два дня у 12.
- Проект пишет, что шансы сортов неизвестны. В таблице `farming` есть разделы `odds-one-stage` и `odds-two-stage` с шансами сортов при разном уходе. Шансов именно для квадрата 2×2 со сказочным сортом там нет.

**Решение.** Разбор грядки берём у проекта. Построитель сетки, дни роста и шансы при уходе добавляем сами.

## F. Откуда берутся данные игрока

| Источник | Что даёт | Чего не даёт |
|---|---|---|
| Карточка планеты HoYoLAB, [`card.section_facts`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/card.py#L28) | Имя планеты, уровень, дни игры, счётчики шести категорий, соседи и уровень симпатии | Сумку, рецепты, отдельные находки, подаренное сегодня |
| Battle Chronicle через genshin.py, [`account.snapshot`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/account.py#L120) | Профиль и те же счётчики | То же самое |
| Страница Starmigo, [`market.observation`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/market.py#L335) | Цены дня, полки, доска покупателей | Номер планеты |
| Скриншот на iPhone, [ScreenshotCount.swift](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/ios/Sources/PlanetCore/ScreenshotCount.swift#L176), [BackpackSlot.swift](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/ios/Sources/PlanetCore/BackpackSlot.swift#L21) | Текст, количество, похожую иконку | Точное имя предмета: его подтверждает игрок |
| Ручной ввод | Всё, что игрок готов записать | |

Вход в аккаунт требует файлов cookie или отдельного профиля браузера. Проект обращается с ними осторожно, но это неофициальный доступ к данным сайта: он может сломаться без предупреждения.

Из кода iPhone можно перенести идею разметки. [BackpackGrid.swift](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/ios/Sources/PlanetCore/BackpackGrid.swift#L49) ищет ячейки сумки на снимке с компьютера: четыре столбца, шаг рядов 138 точек при высоте экрана 1440.
Распознавание там завязано на Apple Vision и на Windows не запустится. На Python разбора картинок нет вообще: ассистент сам читает снимок и присылает числа.

## G. Хранение, копии и отмена

**Есть.** [`journal.Journal`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/journal.py#L31) хранит всё в одном файле SQLite. [`transfer.export_player`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/transfer.py#L284) и [`transfer.restore_player`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/transfer.py#L404) переносят данные между устройствами.
Отменить можно изменение сумки ([`Journal.take_back_bag_change`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/journal.py#L698)), отметку о ловле, удаление цели, удаление записи коллекции и новую страницу дневника.

**Нет.** Единой истории и отмены любого действия. [`transfer.backup_journal`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/transfer.py#L267) намеренно не сохраняет данные для отмены.

**Решение.** Своё хранилище. Каждое изменение записывается вместе с прежним значением, источником и временем.

## H и I. Интерфейс, Windows и язык

- Окна для Windows нет. Архив с `.cmd` требует Chrome для подключения и показывает английский текст в консоли.
- Приложение iPhone показывает удобные экраны, но собирается только на Mac.
- Русский проект знает как язык названий. Советы, причины и предупреждения в Python написаны по-английски строками внутри функций. Перевести их настройкой нельзя.
- Поэтому из ответов проекта берём коды, числа и списки. Английские фразы игроку не показываем.

## J. Работа без сети

[`catalogue.fetch`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/catalogue.py#L103) при сбое отдаёт сохранённую таблицу, если её открывали не больше недели назад. При первом запуске без сети справочника не будет. Страницы отдельных рецептов не сохраняются.

В Петитке справочник лежит внутри программы: 2881 предмет, 151 блюдо, 10 соседей, 93 цветка, 44 островка. Обновление через сеть только по желанию.

Мы заменили `catalogue.fetch` чтением нашего снимка и отключили сеть. Результат:

| Функция | Ответ без сети |
|---|---|
| [`crop_breeding.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/crop_breeding.py#L181), [`farming.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/farming.py#L156), [`planting.compare`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/planting.py#L12) | Полный, названия русские |
| [`flower_breeding.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/flower_breeding.py#L156) | Полный, названия русские |
| [`recipes.chef_progress`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/recipes.py#L225), [`omnidex_rewards.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/omnidex_rewards.py#L116), [`redeem_codes.for_dough`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/redeem_codes.py#L62), [`neighbors.pastimes`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/neighbors.py#L414) | Полный. Часть требований в самом справочнике не переведена |
| [`catching.catchable`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/catching.py#L483), включая поиск общего места | Полный, если записать области в виде `planetoid.hexia` |
| [`voyage.plan`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/voyage.py#L485) | Островков не видит: в снимке нет описаний столбцов. С исходной таблицей островков функция работает |
| [`cooking_progress.progression`](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/products/mcp/petit_mcp/cooking_progress.py#L431) | Частичный: обращается ещё к двум адресам |

Без подмены разбор грядки на этом компьютере ждал почти 9 секунд и вернул схему без сведений об уходе. Подмена нужна обязательно.

## K. Лицензия и условия данных

**Код.** petit-mcp распространяется по [AGPL-3.0](https://github.com/Wolfsblvt/petit-mcp/blob/b314082aa216610c86648487ef9a067378c9e6eb/LICENSE). Петитка использует его как библиотеку, поэтому выходит под той же лицензией. Репозиторий открыт, вместе с архивом нужно указать точную версию исходного кода и приложить тексты лицензий.

**Справочник.** [Условия Miracle Parade](https://miracleparade.com/developers) проверены 30 декабря 2026:
- доступ бесплатный, ключ не нужен;
- источник надо указать на видном месте;
- данные нельзя выдавать за официальные;
- предел 300 запросов в минуту на каждый адрес API, полная выгрузка 10 раз в час;
- иконки и названия принадлежат HoYoverse.

**Иконки.** В репозиторий и архив не кладём. Приложение скачивает их с открытого адреса на компьютер игрока. Без сети и без сохранённой копии вместо иконки нужен простой знак.

## Выбранная архитектура

| Часть | Выбор | Почему |
|---|---|---|
| Расчёты | Python 3.13 на компьютере игрока | Библиотека petit-mcp вызывается напрямую, личные данные никуда не отправляются |
| Связь с окном | Starlette на `127.0.0.1` с ключом сеанса | Доступ только с этого компьютера. Ключ не даёт другим страницам и программам случайно обратиться к данным |
| Интерфейс | Preact без сборки | Меньше инструментов и меньше поломок при выпуске |
| Окно | WebView2 через pywebview | Обычное окно Windows без отдельного браузера в архиве |
| Данные | SQLite и снимок справочника | Один файл, понятные копии, работа без сети |
| Доставка | Переносимый архив | Распаковать и запустить, права администратора не нужны |

### Что отклонили

| Вариант | Причина |
|---|---|
| Своя ветка petit-mcp | Проект меняется десятки раз в день. Поддерживать 790 файлов ради нескольких расчётов дорого |
| Electron | Свой Chromium в архиве, а Python всё равно понадобится |
| Tauri | Добавляет Rust и сборку, а Python всё равно понадобится |
| Только сервер MCP | Игроку пришлось бы ставить ИИ-ассистента, оплачивать его и писать запросы |
| Сайт | Нужны хостинг, вход и хранение чужих данных. Без сети не работает |

## Риски

Меры в таблице заложены в проект приложения. Их выполнение проверяется при приёмке.

| Риск | Что делаем |
|---|---|
| Проект меняет функции без предупреждения | Точный коммит в зависимостях. Обновление только после своих тестов |
| Библиотека сама обратится в сеть под именем petit-mcp | Подменяем `catalogue.fetch` нашим снимком до первого вызова |
| Неверная форма карточки соседа не вызывает ошибку, а даёт «неизвестно» | Тест на заведомо любимый подарок |
| Модули проекта загружаются 2–3 секунды | Загружать после появления окна |
| Справочник ведут игроки, в нём бывают ошибки и пробелы | Показываем источник и дату, пробел остаётся «неизвестно» |
| Скриншот прочитан неверно | Ничего не записывается без подтверждения, изменение можно отменить |
| На компьютере нет WebView2 | При запуске объясняем это по-русски и предлагаем открыть приложение в браузере |

## Что нельзя проверить без игры и аккаунта

- Распознавание настоящих снимков её экрана: язык, разрешение, масштаб интерфейса.
- Совпадение русских названий справочника с тем, что написано в игре.
- Вход в HoYoLAB, карточку планеты, цены Starmigo.
- Пользу схем посадки и советов по готовке в самой игре, фактические шансы и дневные пределы.
- Недельный сброс счётчика совместных ужинов.

Эти пункты проверяются в первый вечер игры: снять сумку, сверить десять предметов, сделать один обход соседей и сравнить с советом.
