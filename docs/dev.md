# Как устроена Петитка

Документ для тех, кто меняет код. Инструкция для игрока лежит в [guide.md](guide.md), аудит upstream в [audit.md](audit.md).

## Карта

| Файл | Что делает |
|---|---|
| `src/petitka/app.py` | `App`: данные игрока, справочник, модули, план дня, фоновые задачи |
| `src/petitka/store.py` | SQLite. Записи «вид + ключ → данные», отменяемые изменения, копии |
| `src/petitka/catalog.py` | Справочник игры, поиск по-русски и по-английски |
| `src/petitka/plan.py` | `Card`, `Section`, `Context`, `Day`: единый план и список покупок |
| `src/petitka/stock.py` | `Stock`: общий счёт запасов. Один экземпляр нельзя пообещать дважды |
| `src/petitka/news.py` | Таймеры, промокоды, события |
| `src/petitka/clock.py` | Время сервера, сброс суток в 06:00, сезон, обновление рынка |
| `src/petitka/words.py` | Числительные для текстов: «1 вид», «3 вида», «12 видов» |
| `src/petitka/web.py` | Сервер на 127.0.0.1, `Router`, `UserError`, `Download`, события |
| `src/petitka/modules/*.py` | Разделы. Каждый даёт маршруты и свою часть плана |
| `src/petitka/vision/` | Чтение снимков экрана |
| `src/petitka/desktop/` | Окно, оверлей, горячие клавиши |
| `src/petitka/web/js/kit.js` | Все элементы интерфейса и запросы. Страницы берут их только отсюда |
| `src/petitka/web/js/panel.js` | Разделы оверлея (`sections`), их адреса в окне и настройки вида. Новый раздел добавьте и в `PANEL_SECTIONS` в `app.py` |
| `src/petitka/web/css/overlay.css` | Плотный вид обычных страниц в оверлее |
| `src/petitka/web/css/app.css` | Цвета, размеры и общие классы. Темы «день» и «ночь» |

## Договор модуля

Файл `modules/<имя>.py` может содержать:

```python
router = Router("kitchen")                         # маршруты /api/kitchen/...

@router.get("/dishes")
def dishes(app: App, query: dict) -> dict: ...     # query: строки из адреса

@router.post("/cook")
def cook(app: App, body: dict) -> dict:            # правки только внутри store.change()
    with app.store.change("Готовка: суп", "action") as change:
        change.put("stock", item, {"qty": 3})
    return {"change_id": change.id}                # интерфейс сам покажет «Отменить»

def plan(ctx: Context, stock: Stock) -> Section: ...      # карточки дня и данные экрана
def surplus(ctx: Context, stock: Stock) -> Section: ...   # только продажа излишков, после всех планов
def complete(app, change, card: Card, extra: dict) -> None  # что ещё записать, когда карточку отметили
def demo(app: App, change: Change) -> None: ...           # данные модуля для примера планеты
```

Правила:

- `plan()` только читает. Он берёт предметы через `stock.claim()` или `stock.cover()` и `stock.take()` и никогда не меняет хранилище.
- Порядок: коллекции и поездки, соседи, кухня, огород, цветы, затем излишки. План целиком строится не дольше 0,3 с.
- Экран берёт готовое из `app.day().sections["kitchen"].data` либо считает сам по `app.day().ctx` и `app.day().stock.cover()`.
- Нет записи `stock` значит «неизвестно», а не ноль. `stock.have(id)` тогда вернёт `None`.
- Неизвестное правило игры так и называется неизвестным. Ссылка на правило: `Card.facts` и элемент `Fact` по id из `data/mechanics.json`.
- Отказ с понятной причиной: `raise UserError("Текст для игрока")`.

## Виды записей

| Вид | Ключ | Данные |
|---|---|---|
| `stock` | предмет | `{"qty": 5}` |
| `keep` | предмет | `{"qty": 2}` оставлять 2, `{"qty": null}` не тратить совсем |
| `neighbor` | `neighbor.11` | `{"home": true, "bond": 1..8 или null, "memo": true}`; `memo`: рост ждёт задания доверия |
| `collect` | существо, растение, предмет | `{"caught": bool или null, "donated": bool или null, "stars": 1..3 или null}` |
| `recipe` | рецепт | `{"known": true, "skill": 1..4 или null, "picks": {"0": предмет}}`; `skill`: мастерство, `picks`: выбранные игроком продукты |
| `zone` | `hexia-h83` | `{"open": true, "late": bool, "landed": [островки]}`; `late`: видны все 12 островков |
| `zone` | `home` | `{"planet": "hexia" или "tafa"}` |
| `flower` | цветок | `{"plants": 5, "reserve": 2 или null, "harvests": 1, "harvested": дата}`; растения на клумбах, срезанные цветы лежат в `stock` |
| `plot` | свой id | `{"name", "rows", "cols", "cells": [цветок, "path", "block" или ""], "pairs": [[a, b]], "planted", "created"}` |
| `bed` | свой id | `{"name", "rows", "cols", "order", "cells": [null, {"block"} или растение], "scheme"}` |
| `farm` | `regrow` | `{культура: дни}`: срок повторного урожая, который игрок поправил сам |
| `goal` | свой id | `{"type": "dish, flower, crop, critter или item", "id": предмет, "qty": 2}` |
| `price` | предмет | `{"price": 120, "until": время}` цена, которую игрок увидел сегодня |
| `done` | `2026-12-30\|gift:neighbor.11` | отметка игровых суток: `module, kind, title, person, spend, gain, change`. По `change` отметку снимают |
| `day` | `2026-12-30\|<имя>` | прочее на текущие сутки: `shopping`, `weather`, `map`, `errands`, `market`, `ask:<сосед>` |
| `day` | `2026-W53\|meals` | поправка счётчика совместных ужинов за неделю |
| `import` | отпечаток снимка | `{"at": время}`: когда снимок добавили впервые |
| `code` | промокод | `{"used": true}` |
| `settings` | `app`, `meals` | настройки, список в `app.py`; `meals`: `{"open": bool}` |

Растение на грядке: `{"crop", "from": дата, "need": дни, "cut": сборов, "wet": [даты полива], "seen", "feed", "grade", "keep", "item"}`.

Черновик импорта лежит не в базе, а в папке `inbox`, пока игрок его не сохранит.

Правила записи:

- Все правки идут через `store.change()` и строго по одной: команды `POST` сервер выполняет под замком `app.changing`. Команда, которая ждёт интернет или окно, объявляется `@router.post(path, waits=True)`.
- Трата и находка это `adjust()`, а не `put()`. Она сдвигает количество и оставляет прежними время и источник наблюдения. Поэтому отмена действия возвращает разницу, а свежий пересчёт важнее отмены.
- Окно сообщает, какую планету показывает. Нажатие на примере не может попасть в данные игрока.
- С папкой данных работает один процесс. Второй получает `StoreBusy` и закрывается с понятным сообщением.

## Карточка дня

- У карточки есть отпечаток `Card.stamp` из названия, траты и находки. Кнопка «Готово» отправляет его как `seen`. Если план успел смениться, сервер откажет и ничего не спишет.
- Отметить можно только то, что есть в сегодняшнем плане. Отмеченную или заблокированную карточку (`blocked`) сервер не примет.
- Ошибка в `plan()` одного раздела не мешает остальным. Раздел попадает в `Day.broken`, причина пишется в журнал, а «Сегодня» показывает предупреждение.

## Интерфейс

Страница: `web/js/pages/<имя>.js`, `export default function ({ args })`, где `args` это части адреса после имени. Стили страницы: `web/css/<имя>.css`, имена классов начинаются с имени раздела.

- `useApi('/kitchen/dishes')` сам перечитывает данные после любой правки в любом окне. `Load` показывает загрузку и ошибку.
- `act('/kitchen/cook', body)` выполняет действие и показывает «Отменить».
- Картинки предметов рисуют `Item`, `ItemRow`, `Art`; людей `Person`. По щелчку на предмет открывается его карточка.
- Одна жёлтая кнопка `kind="main"` на экран. Цвета только через переменные `app.css`.
- Проверка вида: `tools/shot.py`.

## Проверки

```
uv sync
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check
```

`tests/test_acceptance.py` проходит критерии приёмки из задания на настоящем справочнике и на случайных планетах. `tests/test_upstream.py` сверяет расчёты с petit-mcp.

Вид экранов: `tools/shot.py`. Точность чтения снимков: `tools/vision_bench.py`.

## Выпуск

1. Поднимите `version` в `pyproject.toml` и `src/petitka/__init__.py`. Опишите новое в `CHANGELOG.md` под заголовком `## <версия>`. Этот текст попадёт на страницу выпуска, а порядок установки к нему добавится из `.github/install.md`.
2. Проверьте локально: `.venv\Scripts\python packaging\build.py`, затем `packaging\smoke.py dist\Petitka-<версия>-windows-x64.zip`. Петитка в это время должна быть закрыта.
3. Отправьте коммит и метку `v<версия>`. GitHub Actions соберёт архив, проверит его и создаст выпуск.

Данные игрока лежат в `%LOCALAPPDATA%\Petitka` отдельно от программы, поэтому обновление их не трогает.

## Справочник

Снимок `src/petitka/data/catalog.json.gz` собирает `python -m petitka.catalog_build`. Правила игры с источниками лежат в `data/mechanics.json`; после правки запустите `tools/build_mechanics_doc.py`, он обновит [mechanics.md](mechanics.md).
