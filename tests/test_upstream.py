"""Сверка с petit-mcp: два независимых расчёта отвечают на одни вопросы по одному справочнику.

petit-mcp просит таблицы у catalogue.fetch. Здесь вместо сети отвечает снимок приложения в форме исходного API.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import cache
from itertools import product
from types import SimpleNamespace

import pytest
from petit_mcp import catalogue, catching, crop_breeding, farming, flower_breeding, gift_finder, ingredients
from petit_mcp.visits import GiftReports

from petitka.breeding import Garden
from petitka.catalog import Catalog
from petitka.clock import GameClock
from petitka.layouts import CROWNS, Farmer, Planner, Request, Rules
from petitka.modules import neighbors, travel
from petitka.stock import Stock

CATALOG = Catalog.load()
SEASONS = ("winter", "spring", "summer", "autumn")
MANNA, TIKA, HEYU = "neighbor.11", "neighbor.1018", "neighbor.1019"


def spelled(value):
    """Снимок подписывает языки ru и en, исходный API rus и eng."""
    if isinstance(value, dict):
        return {{"ru": "rus", "en": "eng"}.get(key, key): spelled(part) for key, part in value.items()}
    return [spelled(part) for part in value] if isinstance(value, list) else value


@pytest.fixture(scope="module", autouse=True)
def offline():
    """Таблица не из этого списка уронит тест: в сеть petit-mcp не выйдет."""
    tables = {f"/datasets/{key}": spelled(CATALOG.table(key)) for key in ("farming", "crop-grades", "flower-breeding", "shops")}

    async def fetch(path: str, **_) -> dict:
        return {"status": "ok", "source": catalogue.SOURCE, "observed_at": CATALOG.version, "data": tables[path]}

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(catalogue, "fetch", fetch)
        yield


# Подарки ----------------------------------------------------------------------------------------------


@cache
def card(person: str) -> dict:
    """Карточка соседа с именами полей исходного API."""
    known = CATALOG.neighbors[person]
    gifts = {f"{mood}Gifts": [{"id": key} for key in known[mood]] for mood in ("loved", "liked", "disliked")}
    return {
        "kind": "neighbor",
        **gifts,
        "likedTags": {"value": known["liked_tags"]},
        "dislikedTags": {"value": known["disliked_tags"]},
    }


FERTILIZERS = {"item.20080", "item.20081", "item.20082"}
TREE_FRUIT = {"forage.30161", "forage.30169", "forage.30265", "forage.30266"}  # яблоко, слива, авокадо, манго
CACTUS_FRUIT = "forage.30267"  # растёт ли он «на дереве», источники прямо не говорят
FEASTS = [key for key, item in CATALOG.dishes.items() if not item["dish"]["slots"]]  # «Чудесный пир», рецепта нет
FRUIT_BOWLS = ["recipe.2010118", "recipe.2010119"]  # авокадо и плод кактуса, мяса нет


@cache
def hints(key: str) -> tuple[frozenset[str], frozenset[str]]:
    """Признаки из карточек соседей, которых нет в метках предметов: точные и возможные. petit-mcp о них не знает."""
    item, sure, maybe = CATALOG.items[key], set(), set()
    if key in FERTILIZERS:
        sure.add("tool:fertilizer")
    if key in TREE_FRUIT:
        sure.add("forage:tree-fruit")
    if item.get("cat") == "hat":
        sure.add("clothing:headwear")
    if re.search(r"\b(очки|монокль)\b", item["ru"].lower()):
        sure.add("clothing:glasses")
    if "flower" in item and "чёрн" in item["ru"].lower():
        maybe.add("color:black")
    if "dish" in item:
        slots = item["dish"]["slots"]
        if any("meat" in slot["classes"] for slot in slots):
            sure.add("dish:meat-dish")
        elif not slots or any(not slot["fits"] for slot in slots):
            maybe |= {"dish:meat-dish", "dish:vegetarian-dish"}
        elif all(CATALOG.items[fit]["kind"] != "critter" for slot in slots for fit in slot["fits"]):
            maybe.add("dish:vegetarian-dish")
    return frozenset(sure), frozenset(maybe)


def upstream_mood(person: str, key: str) -> str:
    """Ответ petit-mcp нашими словами, с подсказкой о признаках без меток.

    «mixed» (и нравится, и нет) мы не советуем, но точный список любимых подарков важнее признака. «unsure» petit-mcp не
    знает: это блюдо, где может оказаться нелюбимый продукт, или цветок, который назван по нелюбимому цвету.
    """
    sure, maybe = hints(key)
    tags = {*(CATALOG.items[key].get("tags") or ()), *sure}
    found = gift_finder.reaction(card(person), key, dict.fromkeys(tags, "снимок"))
    if {"basis": "listed_loved"} in found["why"]:
        return "loved"
    mood = {"unknown": "neutral", "mixed": "disliked"}.get(found["reaction"], found["reaction"])
    return "unsure" if mood != "disliked" and not maybe.isdisjoint(card(person)["dislikedTags"]["value"]) else mood


def test_сверка_узнаёт_любимый_подарок():
    """С нашими именами полей petit-mcp молча отвечает «unknown», и сверка ничего бы не проверяла."""
    gift = CATALOG.neighbors[MANNA]["loved"][0]
    assert gift_finder.reaction(card(MANNA), gift, {})["reaction"] == "loved"
    assert gift_finder.reaction({**CATALOG.neighbors[MANNA], "kind": "neighbor"}, gift, {})["reaction"] == "unknown"


def test_вкусы_соседей_совпадают():
    """Каждый сосед и каждый предмет. Не входят плод кактуса для Тики и блюда из двух следующих тестов."""
    apart = {(TIKA, CACTUS_FRUIT), *((HEYU, dish) for dish in (*FEASTS, *FRUIT_BOWLS))}
    pairs = [pair for pair in product(neighbors.people(CATALOG), CATALOG.items) if pair not in apart]
    seen, wrong = Counter(), []
    for person, key in pairs:
        ours, theirs = neighbors.taste(CATALOG, person, key).mood, upstream_mood(person, key)
        seen[theirs] += 1
        if ours != theirs:
            wrong.append((CATALOG.name(person), CATALOG.name(key), ours, theirs))
    assert not wrong
    assert len(pairs) > 28_000 and seen.keys() == {"loved", "liked", "neutral", "unsure", "disliked"}


@pytest.mark.parametrize("dish", FRUIT_BOWLS)
def test_во_фруктовом_блюде_нет_мяса(dish):
    """Хэюй не любит мясные блюда, но в этих двух все продукты известны, и мяса среди них нет."""
    assert neighbors.taste(CATALOG, HEYU, dish).mood == upstream_mood(HEYU, dish) == "neutral"


@pytest.mark.parametrize("dish", FEASTS)
def test_в_чудесном_пире_может_быть_мясо(dish):
    """Состав неизвестен. Для Ребеллы, которая не любит вегетарианское, это уже «unsure», для Хэюя должно быть так же."""
    assert neighbors.taste(CATALOG, HEYU, dish).mood == upstream_mood(HEYU, dish) == "unsure"


# Продукты ---------------------------------------------------------------------------------------------


def requirements(slots: list[dict], crafts: int = 1) -> list[dict]:
    return [
        {"label": slot["label"], "quantity": slot["qty"] * crafts, "alternatives": [{"id": key} for key in slot["fits"]]}
        for slot in slots
    ]


def test_нехватка_и_партия_совпадают():
    """Каждое блюдо, иногда вместе со вторым, на случайной сумке с неприкосновенным запасом."""
    rng, dishes = random.Random(20261230), [item["dish"]["slots"] for item in CATALOG.dishes.values()]
    seen = Counter()
    for own in dishes:
        slots, crafts = own + (rng.choice(dishes) if rng.random() < 0.4 else []), rng.randint(1, 3)
        picked = sorted({key for slot in slots for key in rng.sample(slot["fits"], min(len(slot["fits"]), rng.randint(0, 3)))})
        counts = {key: rng.randint(0, 6) for key in picked}
        keeps = {key: rng.choice((1, 2, None)) for key in picked if rng.random() < 0.25}
        bag = Stock(counts, keeps, lambda key: CATALOG.items[key].get("sell") or 1)
        left = ingredients.available_counts(
            [{"item_id": key, "quantity": qty} for key, qty in counts.items()],
            {key: counts[key] if keep is None else keep for key, keep in keeps.items()},
        )
        cover, theirs = bag.cover(slots, crafts), ingredients.compare_stock(requirements(slots, crafts), left)
        assert cover.missing == sum(slot["unfilled"] for slot in theirs["slots"])
        assert cover.ok == (theirs["status"] == "covered_by_recorded_counts")
        assert all(qty <= left[key] for key, qty in cover.items.items())
        assert all(set(slot["use"]) <= set(slot["fits"]) for slot in cover.slots)
        batch = bag.largest(slots)
        assert batch == ingredients.largest_batch(requirements(slots), left, 1, upper=99)
        seen["хватает" if cover.ok else "не хватает"] += 1
        seen["партия"] += batch > 1
    assert min(seen["хватает"], seen["не хватает"], seen["партия"]) > 20


# Существа ---------------------------------------------------------------------------------------------

CRITTERS = {key: item for key, item in CATALOG.items.items() if item["kind"] == "critter"}
SPAWNS = {
    key: json.dumps([{**rule, "biomes": [{"id": f"planetoid.{biome}"} for biome in rule["biomes"]]} for rule in item["spawn"]])
    for key, item in CRITTERS.items()
}
YEAR = tuple(CATALOG.table("calendar")["seasons"])
DAYS = {"winter": (2026, 12, 30), "spring": (2027, 4, 15), "summer": (2027, 7, 15), "autumn": (2027, 10, 15)}
WEATHER = {"clear": ("dry",), "rain": ("rain",), "snow": ("snow",)}
ANY_WEATHER, WINTER_WEATHER = ("dry", "rain", "snow"), ("dry", "snow")  # в календаре на 30 декабря дождя нет


def home(planet: str, season: str, hour: int, sky: str | None) -> travel.Place:
    clock = GameClock("europe", datetime(*DAYS[season], hour, 30, tzinfo=timezone(timedelta(hours=1))), YEAR)
    return travel.home_place(CATALOG, SimpleNamespace(data=lambda _kind, _key: {"planet": planet, "sky": sky}), clock)


@cache
def released(spawn: str, region: str, season: str | None, hour: int, weather: str) -> bool:
    """Может ли существо с такими правилами появиться. Ровно в 6 и 18 petit-mcp отвечает «unconfirmed».

    День начинается в 06:00, ночь в 18:00 (факт time.day-night), поэтому в эти часы спрашиваем его про следующий час.
    """
    return catching.creature_fit(json.loads(spawn), region, season, hour + 1 if hour in (6, 18) else hour, weather) is not None


def upstream_state(key: str, region: str, season: str | None, hour: int, weathers: tuple[str, ...]) -> str:
    """now: в любую из этих погод, maybe: только в некоторые, no: ни в какую."""
    found = {released(SPAWNS[key], region, season, hour, weather) for weather in weathers}
    return "maybe" if len(found) > 1 else "now" if found.pop() else "no"


def our_state(key: str, place: travel.Place, season: str) -> str:
    states = {"now": "now", "maybe": "maybe", "later": "no", "off": "no"}
    return states[travel.spot(CRITTERS[key], place, season).state] if key in place.creatures else "no"


def test_существа_появляются_при_тех_же_условиях():
    """Все рыбы, насекомые и прибрежные существа на обеих планетах, в том числе на границах дня и ночи."""
    wrong, checked = [], 0
    for planet, season, hour in product(travel.PLANETS, SEASONS, (0, 5, 6, 12, 17, 18, 23)):
        for sky, weathers in {**WEATHER, None: WINTER_WEATHER if season == "winter" else ANY_WEATHER}.items():
            place = home(planet, season, hour, sky)
            for key, item in CRITTERS.items():
                checked += 1
                if (ours := our_state(key, place, season)) != (theirs := upstream_state(key, planet, season, hour, weathers)):
                    wrong.append((item["ru"], planet, season, hour, sky, ours, theirs))
    assert checked > 55_000 and not wrong


@pytest.mark.parametrize(("key", "hour"), [("critter.43097", 12), ("critter.43070", 0)])
def test_снег_не_выпускает_ночных_днём(key, hour):
    """Килехвостый рак-богомол выходит в снег ночью, пузырчатая актиния днём. В чужие часы снег не поможет."""
    assert upstream_state(key, "hexia", "winter", hour, ANY_WEATHER) == "no"
    assert our_state(key, home("hexia", "winter", hour, None), "winter") == "no"


def test_вне_зимы_дождь_возможен():
    """Кои с жёлтыми пятнами выходит в дождь. Календарь описывает только зиму, а дождливые дни в таблице weather есть."""
    assert upstream_state("critter.41060", "hexia", "spring", 12, ANY_WEATHER) == "maybe"
    assert our_state("critter.41060", home("hexia", "spring", 12, None), "spring") == "maybe"


def test_полный_список_существ_совпадает():
    """catching.from_table целиком: тот же набор видов, без лишних и пропавших."""
    category = {"fish": "fish", "bug": "bug", "shore": "critter"}
    rows = [
        {
            "id": key,
            "kind": "critter",
            "category": category[item["cat"]],
            "name": {"rus": item["ru"], "eng": item["en"]},
            "habitat": item["habitat"],
            "spawn": json.loads(SPAWNS[key]),
        }
        for key, item in CRITTERS.items()
    ]
    for planet, season, hour, (sky, (weather,)) in product(travel.PLANETS, ("winter", "summer"), (0, 12), WEATHER.items()):
        place = home(planet, season, hour, sky)
        asked = {"region": planet, "season": season, "planet_hour": hour, "weather": weather}
        listed = catching.from_table(rows, {}, asked, "rus", limit=len(rows))
        ours = {key for key in CRITTERS if our_state(key, place, season) == "now"}
        assert ours == {row["id"] for row in listed["creatures"]}
        assert listed["by_kind"] == Counter(CRITTERS[key]["cat"] for key in ours)


def test_на_островках_те_же_существа():
    """Погоду островка видно только перед отплытием, а действует ли там время года, неизвестно (факт travel.season-effect).

    Поэтому чужой сезон у нас значит «maybe», а petit-mcp такой вид исключает.
    """
    for place, season in product(travel.islet_places(CATALOG).values(), SEASONS):
        hour = 22 if place.night else 12
        for key in place.creatures:
            now, ever = (upstream_state(key, "starsea", asked, hour, ANY_WEATHER) for asked in (season, None))
            theirs = "maybe" if now == "no" != ever else now
            assert our_state(key, place, season) == theirs, (place.ru, CATALOG.name(key), season)


# Цветы ------------------------------------------------------------------------------------------------


def test_цепочки_цветов_не_длиннее():
    """Каждый цвет с пустого сада и из пятнадцати случайных.

    Если цвет уже растёт, petit-mcp ничего не выводит, а мы показываем, как развести его заново. Такие случаи исключены.
    """
    garden, rng, shorter, unknown, checked = Garden(CATALOG), random.Random(20261230), set(), set(), 0
    colours = list(CATALOG.flowers)
    basic = {key for key in colours if key not in garden.pairs}
    gardens = [{}, *({key: rng.randint(1, 3) for key in rng.sample(colours, rng.randint(4, 50))} for _ in range(15))]

    async def ask(plants: dict[str, int]) -> list[dict]:
        records = [
            {
                "item_id": key,
                "name": CATALOG.name(key),
                "quantity": qty,
                "observed_at": CATALOG.version,
                "source": "player_report",
            }
            for key, qty in plants.items()
        ]
        # Пустое имя подходит каждому цвету, поэтому один ответ содержит цепочки ко всем.
        return (await flower_breeding.plan("", "rus", None, records, [], GiftReports({})))["plans"]

    for plants in gardens:
        plans = {plan["target"]: Counter(step["action"] for step in plan["steps"]) for plan in asyncio.run(ask(plants))}
        assert plans.keys() == set(colours)
        for target, theirs in plans.items():
            if target in plants:
                continue
            best = garden.routes(target, plants)[0]
            missing = [key for key, need in (best.needs or {target: 1}).items() if plants.get(key, 0) < need]
            dead = any(garden.source(key) == "unknown" for key in missing)
            crossings, name = theirs["breed"] + theirs["check_before_breeding"], CATALOG.name(target)
            assert dead == (theirs["no_pair_listed"] > 0), name
            assert len(best.steps) <= crossings, name
            unknown.update([name] if dead else [])
            shorter.update([target] if len(best.steps) < crossings else [])
            ready, checked = set(basic), checked + 1
            for step in best.steps:
                assert step.pair in garden.pairs[step.result]
                assert all(parent in ready or plants.get(parent, 0) >= need for parent, need in Counter(step.pair).items()), name
                ready.add(step.result)
    assert checked > 900
    assert unknown == {"Лавандовая петуния", "Рассветная петуния", "Небесно-голубая петуния"}
    # Короче бывает только там, где пар несколько: petit-mcp сравнивает нехватку ближайших родителей, а не всю цепочку.
    assert all(len(garden.pairs[key]) > 1 for key in shorter)


# Огород -----------------------------------------------------------------------------------------------

RULES = Rules(CATALOG)
MELON = [{"crop": "melon", "ripe": True, "grade": grade} for grade in ("plump", "strange")]


def layout(goal: str, rows: int, cols: int, level: int = 12, **more) -> dict:
    return Planner(Farmer(RULES, level=level), Request(goal, rows, cols, **more)).plan()


async def candidates(crop: str, rows: int, cols: int, plants: dict[int, dict], blocked=frozenset()) -> dict:
    """Клетки, где petit-mcp ждёт сказочный урожай: номер → [что делать, квадрат]."""
    tiles = []
    for cell in range(rows * cols):
        spot = {"row": cell // cols, "column": cell % cols}
        if plant := plants.get(cell):
            spot |= {
                "state": "ripe" if plant["ripe"] else "growing",
                "crop": CATALOG.farm[plant["crop"]]["ru"],
                "grade": plant["grade"],
            }
        tiles.append(crop_breeding.FieldTile(**{"state": "untilled" if cell in blocked else "empty", **spot}))
    report = crop_breeding.FieldReport(tiles=tiles, seeds_on_hand=9, farming_skill=12)
    answer = await crop_breeding.plan(CATALOG.farm[crop]["ru"], report, "dreamcrown", "rus")
    return {
        row * cols + col: (found["action"], [r * cols + c for r, c in found["square"]])
        for found in answer["candidate_tiles"]
        for row, col in [found["tile"]]
    }


def sprouts(plan: dict) -> set[int]:
    return {index for index, cell in enumerate(plan["steps"][-1]["cells"]) if cell and cell["role"] == "new"}


def test_редкие_сорта_открываются_на_том_же_уровне():
    """Невзрачный и обычный сорт в таблице стоят с 1 уровня, у нас с нуля: открывать там нечего, и это не запрет."""
    names = {"plump": "plump", "strange": "strange", "dreamcrown": "dreamcrown", "radiant": "radiant_crown"}

    async def compare() -> None:
        for grade, name in names.items():
            for level in range(1, 13):
                target = (await farming.plan(None, name, level, None, None, "rus"))["target"]
                assert target["required_skill"] == RULES.grade_level[grade]
                assert (target["skill_status"] == "level_met") == (layout(grade, 4, 6, level)["locked"] is None)

    asyncio.run(compare())


@pytest.mark.parametrize(("grade", "rule", "same"), [("plump", "the same crop", True), ("strange", "different crops", False)])
def test_соседи_на_схеме_дают_нужный_сорт(grade, rule, same):
    """Наливному нужны рядом такие же культуры, удивительному другие."""
    how = asyncio.run(farming.plan(None, grade, None, None, None, "eng"))["target"]["growing_conditions"]
    assert rule in how
    for crop in CATALOG.farm:
        for rows, cols in ((2, 2), (3, 5), (6, 9)):
            cells = layout(grade, rows, cols, crop=crop)["steps"][0]["cells"]
            for index, cell in enumerate(cells):
                if cell and cell["role"] == "grow":
                    row, col = divmod(index, cols)
                    near = [
                        cells[r * cols + c]
                        for r, c in ((row - 1, col), (row + 1, col), (row, col - 1), (row, col + 1))
                        if 0 <= r < rows and 0 <= c < cols
                    ]
                    planted = [other["crop"] == crop for other in near if other]
                    assert planted and all(answer is same for answer in planted), (crop, rows, cols, index)


def test_ростки_стоят_в_квадрате_с_родителями():
    """Случайные грядки: каждый наш росток стоит в квадрате 2×2 со спелыми наливным и удивительным той же культуры.

    petit-mcp советует сеять и в квадрат, где последняя клетка занята чужим растением. Нам нужны два ростка
    (факт farm.dreamcrown).
    """
    rng, seen = random.Random(20261230), Counter()

    async def compare() -> None:
        for _ in range(250):
            rows, cols, crop, other = rng.randint(2, 5), rng.randint(2, 6), *rng.sample(list(CATALOG.farm), 2)
            cells = rng.sample(range(rows * cols), rows * cols)
            size, walls = rng.randint(2, min(7, len(cells))), rng.randint(0, 2)
            grades = ["plump", "strange", *rng.choices(["plump", "strange", "regular", "stunted", None], k=size)]
            standing = {
                cell: {"crop": crop if number < 2 or rng.random() < 0.7 else other, "ripe": bool(grade), "grade": grade}
                for number, (cell, grade) in enumerate(zip(cells[:size], grades, strict=False))
            }
            blocked = frozenset(cells[size : size + walls])
            plan = layout(rng.choice(CROWNS), rows, cols, crop=crop, standing=standing, blocked=blocked)
            new, after = sprouts(plan), {}
            for index, cell in enumerate(plan["steps"][-1]["cells"]):  # грядка после пересадки, какой её рисует схема
                role, plant = cell and cell["role"], standing.get(index)
                if role in ("plump", "strange"):
                    after[index] = {"crop": crop, "ripe": True, "grade": role}
                elif plant and (role == "stay" or role == "new" and plant["crop"] == crop and not plant["ripe"]):
                    after[index] = plant
            found = await candidates(crop, rows, cols, after, blocked)
            assert new <= {cell for cell, (action, _) in found.items() if action in ("sow", "keep_growing")}
            seen["схема" if new else "нет места"] += 1

    asyncio.run(compare())
    assert min(seen.values()) > 20


def test_пара_по_диагонали_готова():
    """Грядка 2×2, наливная и удивительная дыни стоят наискосок. Таблица farming: «in one 2 by 2 square (diagonals count)»."""
    standing = dict(zip((0, 3), MELON, strict=True))
    found = asyncio.run(candidates("melon", 2, 2, standing))
    assert {cell: action for cell, (action, _) in found.items()} == {1: "sow", 2: "sow"}
    assert sprouts(layout("dreamcrown", 2, 2, crop="melon", standing=standing)) == {1, 2}
