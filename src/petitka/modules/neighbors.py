"""Соседи: доверие, подарки на всех сразу, просьбы и совместные ужины."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cache, cached_property, lru_cache
from itertools import combinations

from ..app import App
from ..catalog import Catalog
from ..plan import Card, Context, Section, adjust
from ..stock import Cover, Stock
from ..store import Change, Record, utc_now
from ..web import Router, UserError
from ..words import count as counted
from .today import facts, undone, where

router = Router("neighbors")
WEEK_MEALS = 2
MEAL_CHEF = 5
MAX_BOND = 8
CLOSE_BOND = 6  # с шестого уровня берём столбец «близки» из распорядка: точная граница в источниках не названа
MOODS = {"loved": 100, "liked": 60, "neutral": 25}
CARD_VALUES = {"loved": 80, "liked": 68, "neutral": 42}
KINDS = ("talk", "gift", "request", "dinner")
TREASURE = 4  # с этой редкости (особое и чудесное) план не раздаёт предметы сам
MADE = "made"  # столбец «сделать подарок своими руками» рядом с предметами сумки
NUMBERS = {"one": 1, "two": 2, "three": 3}

# Имена в нужном падеже: кому, с кем, кого. Остальные соседи не склоняются.
CASES = {
    "neighbor.11": ("Манне", "Манной", "Манны"),
    "neighbor.1008": ("Ребелле", "Ребеллой", "Ребеллы"),
    "neighbor.1011": ("Дорджелангу", "Дорджелангом", "Дорджеланга"),
    "neighbor.1018": ("Тике", "Тикой", "Тики"),
    "neighbor.1019": ("Хэюю", "Хэюем", "Хэюя"),
}
# Кого не встречают на островке.
MEETING_OTHER = {
    "neighbor.1009": "Придёт сам: задание появится, когда построена лавка Гленна.",
    "neighbor.1010": "Знакомится с вами в самом начале обучения.",
}
# Восемь подарков соседа за удачный ужин: таблица Miracle Parade, шансы равны.
MEAL_GIFTS = {
    "neighbor.11": (2238, 2240, 2243, 2237, 2236, 2235, 2234, 2242),
    "neighbor.12": (1934, 1940, 1941, 1936, 1935, 1939, 1937, 1932),
    "neighbor.1008": (1622, 2137, 2138, 2140, 2141, 2142, 2143, 2139),
    "neighbor.1009": (1600, 1601, 1602, 1603, 1605, 1597, 1599, 2079),
    "neighbor.1010": (1607, 1610, 1611, 1616, 1758, 2144, 1612, 1608),
    "neighbor.1011": (1631, 1632, 1629, 1628, 1627, 1630, 1633, 2145),
    "neighbor.1013": (2120, 2121, 2119, 2125, 2124, 2123, 2118, 2122),
    "neighbor.1017": (2135, 2134, 2129, 2130, 2128, 2127, 2126, 2131),
    "neighbor.1018": (2247, 2245, 2249, 2251, 2244, 2253, 2252, 2246),
    "neighbor.1019": (2412, 2416, 2419, 2415, 2413, 2418, 2414, 2417),
}
# Полного списка тем в источниках нет, поэтому пары подбираются по видам блюд из игры и по главному продукту.
THEMES = {
    "dish:dessert": "Десерты",
    "dish:drink": "Напитки",
    "dish:soup": "Супы",
    "dish:stew": "Рагу",
    "dish:grilled-dish": "Барбекю",
    "dish:stir-fry": "Жареные овощи",
    "dish:fried-food": "Жареное блюдо",
    "dish:main-dish": "Основное блюдо",
    "ingredient:contains-fruit": "Блюда с фруктами",
    "ingredient:contains-seafood": "Блюда с морепродуктами",
    "ingredient:contains-tomato": "Блюда с помидорами",
}
PHRASES = {
    "color:multicolor": "разноцветное",
    "clothing:slippers": "тапочки",
    "clothing:dress": "платья",
    "clothing:headwear": "головные уборы",
    "clothing:glasses": "очки",
    "furniture:plushie": "мягкие игрушки",
    "furniture:fridge": "холодильники",
    "furniture:street-decor": "уличный декор",
    "furniture:farm-decor": "садовый декор",
    "furniture:bathtub": "ванны",
    "furniture:water-feature": "декор с водой",
    "furniture:study-supplies": "вещи для учёбы",
    "plant:flower": "цветы",
    "plant:pepper": "острый перчик",
    "ingredient:contains-fruit": "блюда с фруктами",
    "ingredient:contains-seafood": "блюда с морепродуктами",
    "ingredient:contains-tomato": "блюда с помидорами",
    "dish:meat-dish": "мясные блюда",
    "dish:vegetarian-dish": "блюда без мяса",
    "dish:grilled-dish": "блюда на гриле",
    "dish:stew": "рагу",
    "dish:dessert": "десерты",
    "dish:drink": "напитки",
    "dish:mysterious-dish": "таинственные блюда",
    "creature:beetle": "жуки",
    "creature:aquatic-creature": "рыба и водные существа",
    "creature:shore-dweller": "прибрежные существа",
    "style:sporty": "спортивная одежда",
    "style:romantic": "романтичная одежда",
    "style:classic": "классическая одежда",
    "tool:fertilizer": "удобрения",
    "forage:tree-fruit": "фрукты с деревьев",
}
ANIMAL_CLASSES = {"meat", "freshwater-fish", "saltwater-fish", "crab", "lobster", "shrimp", "sea-urchin", "shellfish", "seafood"}


def dative(catalog: Catalog, key: str) -> str:
    return CASES[key][0] if key in CASES else catalog.name(key)


def instrumental(catalog: Catalog, key: str) -> str:
    return CASES[key][1] if key in CASES else catalog.name(key)


def genitive(catalog: Catalog, key: str) -> str:
    return CASES[key][2] if key in CASES else catalog.name(key)


def said(cell: dict | str | None, language: str = "ru") -> str:
    """Текст ячейки справочника. Пока перевода нет, вместо двух языков там одна строка."""
    return cell if isinstance(cell, str) else (cell or {}).get(language) or ""


def people(catalog: Catalog) -> list[str]:
    return [key for key, person in catalog.neighbors.items() if person["role"] == "neighbor"]


def phrase(catalog: Catalog, tag: str) -> str:
    if tag in PHRASES:
        return PHRASES[tag]
    name = catalog.tag_name(tag).lower()
    return f"{name} цвет" if tag.startswith("color:") else name


# Вкусы -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Taste:
    mood: str  # loved, liked, neutral, disliked, unsure
    because: tuple[str, ...] = ()


def traits(item: dict) -> tuple[set[str], set[str]]:
    """Признаки предмета и отдельно признаки, которые возможны, но в справочнике не указаны прямо."""
    sure, maybe, english = set(item.get("tags") or ()), set(), item["en"].lower()
    if english.endswith("fertilizer"):
        sure.add("tool:fertilizer")
    if item.get("grows_on") not in (None, "Кактус"):
        sure.add("forage:tree-fruit")
    if item.get("cat") == "hat":
        sure.add("clothing:headwear")
    if item["kind"] in ("clothing", "forage") and ("glasses" in english or "monocle" in english):
        sure.add("clothing:glasses")
    if "flower" in item:
        maybe |= {f"color:{word}" for word in english.split()}
    if "dish" in item:
        slots = item["dish"]["slots"]
        classes = {name for slot in slots for name in slot["classes"]}
        if "meat" in classes:
            sure.add("dish:meat-dish")
        elif not slots or any(not slot["fits"] for slot in slots):
            maybe |= {"dish:meat-dish", "dish:vegetarian-dish"}
        elif not classes & ANIMAL_CLASSES and "ingredient:contains-seafood" not in sure:
            maybe.add("dish:vegetarian-dish")
    return sure, maybe


@lru_cache(maxsize=30000)
def taste(catalog: Catalog, neighbor: str, item_id: str) -> Taste:
    """Как сосед примет предмет. unsure: возможно, не любит, поэтому советовать нельзя."""
    person, item = catalog.neighbors[neighbor], catalog.items[item_id]
    if item["id"] in person["loved"]:
        return Taste("loved")
    sure, maybe = traits(item)
    disliked = set(person["disliked_tags"])
    if item["id"] in person["disliked"] or sure & disliked:
        return Taste("disliked", tuple(sorted(sure & disliked)))
    if maybe & disliked:
        return Taste("unsure", tuple(sorted(maybe & disliked)))
    liked = sure & set(person["liked_tags"])
    if liked or item["id"] in person["liked"]:
        return Taste("liked", tuple(sorted(liked)))
    return Taste("neutral")


@lru_cache(maxsize=2)
def fans(catalog: Catalog) -> dict[str, list[tuple[str, str]]]:
    """Блюдо → [(сосед, loved или liked)]."""
    moods = {dish: [(person, taste(catalog, person, dish).mood) for person in people(catalog)] for dish in catalog.dishes}
    return {dish: [row for row in rows if row[1] in ("loved", "liked")] for dish, rows in moods.items()}


# Подарки --------------------------------------------------------------------------------


@dataclass
class Gift:
    item: str
    taste: Taste
    score: float
    spend: dict[str, int]
    made: bool = False
    left: int = 0  # сколько останется в сумке


def giftable(item: dict, mood: str) -> bool:
    """Чертежи и валюту не дарят. Обычным подарком советуем только еду, находки и существ."""
    if item["kind"] == "currency" or (item["kind"] == "recipe" and "dish" not in item):
        return False
    return mood in ("loved", "liked") or item["kind"] in ("crop", "critter") or "dish" in item or bool(item.get("counts"))


def worth(catalog: Catalog, item: str) -> float:
    """Цена предмета. Готовое блюдо стоит не меньше нижней границы цены на рынке."""
    entry = catalog.items[item]
    return entry.get("sell") or entry.get("dish", {}).get("low") or 0


def pricey(coins: float) -> float:
    """Цена в очках пользы. Сверху ограничена, чтобы вкус всегда был важнее."""
    return min(24.0, 3 * math.log2(1 + coins))


@lru_cache(maxsize=10000)
def rarity(catalog: Catalog, item: str) -> int:
    return catalog.brief(item).get("rarity") or 1


@lru_cache(maxsize=10000)
def pity(catalog: Catalog, item: str) -> float:
    """Насколько жалко отдать предмет: цена и редкость."""
    return pricey(worth(catalog, item)) + 4 * max(0, rarity(catalog, item) - 2)


def score(catalog: Catalog, item: str, mood: str, free: int) -> float:
    """Польза подарка. Вкус важнее всего, при равном вкусе выигрывает дешёвый, нередкий и не последний предмет."""
    return MOODS[mood] - pity(catalog, item) - (2 if free == 1 else 0)


def treasure(catalog: Catalog, item: str, mood: str) -> bool:
    """Особое и чудесное план сам не раздаёт, если это не любимая вещь соседа. Подарить такое может только игрок."""
    return mood != "loved" and rarity(catalog, item) >= TREASURE


def spare(ctx: Context, stock: Stock) -> Stock:
    """Отдельный счёт свободного: без защиты, обещанного и отложенного для целей игрока."""
    free = Stock(stock.free_counts(), {}, cache(stock.price))
    for kind in ("item", "critter", "crop", "flower", "dish"):
        for goal in ctx.goals(kind):
            left = goal["qty"] - free.claim(goal["id"], goal["qty"], "neighbors", "Цель")
            if left and (dish := ctx.catalog.dishes.get(goal["id"])):
                slots = [{**slot, "qty": slot["qty"] * left} for slot in dish["dish"]["slots"]]
                free.take(fit(free, slots), "neighbors", "Цель")
    return free


def fit(stock: Stock, slots: list[dict]) -> Cover:
    """Как stock.cover, но быстрее: дороже, чем столько самых дешёвых продуктов, рецепту не понадобится."""
    wanted, cheap = sum(slot["qty"] for slot in slots), []
    for slot in slots:
        fits = [key for key in slot["fits"] if key in stock.counts and stock.free(key)]
        cheap.append({**slot, "fits": sorted(fits, key=stock.price)[:wanted]})
    cover = stock.cover(cheap)
    cover.slots = [{**used, "fits": slot["fits"]} for used, slot in zip(cover.slots, slots, strict=True)]
    return cover


def assign(options: list[dict[str, float]], counts: dict[str, int]) -> list[str | None]:
    """Раздаёт предметы так, чтобы общая польза была наибольшей (венгерский алгоритм).

    options[i]: предмет → польза для человека i. Каждый экземпляр достаётся одному, человек может остаться без подарка.
    """
    size = len(options)
    short = [dict(sorted(row.items(), key=lambda pair: (-pair[1], pair[0]))[:size]) for row in options]
    columns: list[str | None] = [
        item for item in sorted({item for row in short for item in row}) for _ in range(min(size, counts[item]))
    ] + [None] * size
    costs = [[0.0 if item is None else -row[item] if item in row else 1e6 for item in columns] for row in short]
    rows, cols = [0.0] * (size + 1), [0.0] * (len(columns) + 1)
    owner, back = [0] * (len(columns) + 1), [0] * (len(columns) + 1)
    for person in range(1, size + 1):
        owner[0], column = person, 0
        slack, used = [math.inf] * (len(columns) + 1), [False] * (len(columns) + 1)
        while owner[column]:
            used[column] = True
            row, best, step = owner[column], 0, math.inf
            for target in range(1, len(columns) + 1):
                if used[target]:
                    continue
                price = costs[row - 1][target - 1] - rows[row] - cols[target]
                if price < slack[target]:
                    slack[target], back[target] = price, column
                if slack[target] < step:
                    step, best = slack[target], target
            for target in range(len(columns) + 1):
                if used[target]:
                    rows[owner[target]] += step
                    cols[target] -= step
                else:
                    slack[target] -= step
            column = best
        while column:
            owner[column] = owner[back[column]]
            column = back[column]
    given: list[str | None] = [None] * size
    for target, row in enumerate(owner[1:]):
        if row:
            given[row - 1] = columns[target]
    return given


def bag_options(catalog: Catalog, counts: dict[str, int], person: str) -> dict[str, Gift]:
    """Всё из свободной сумки, что можно подарить этому соседу с пользой."""
    out = {}
    for key, free in counts.items():
        if (item := catalog.item(key)) is None:
            continue
        verdict = taste(catalog, person, key)
        if verdict.mood in MOODS and giftable(item, verdict.mood) and (points := score(catalog, key, verdict.mood, free)) > 0:
            out[key] = Gift(key, verdict, points, {key: 1})
    return out


def recipe_of(catalog: Catalog, item: str) -> str | None:
    """Чей рецепт нужен, чтобы сделать предмет: блюдо само себе рецепт, у мебели это карта идей."""
    return item if item in catalog.dishes else catalog.made_by.get(item)


def product_of(catalog: Catalog, recipe: str) -> str | None:
    """Что получается по рецепту. None, если рецепта или вещи больше нет в справочнике."""
    entry = catalog.item(recipe) or {}
    item = recipe if "dish" in entry else (entry.get("makes") or {}).get("id")
    return item if item in catalog.items else None


def slots_of(catalog: Catalog, item: str) -> list[dict]:
    if item in catalog.dishes:
        return catalog.dishes[item]["dish"]["slots"]
    materials = catalog.items[catalog.made_by[item]].get("materials") or ()
    return [{"label": catalog.name(row["id"]), "qty": row["qty"], "fits": [row["id"]]} for row in materials]


def needs_of(cover: Cover, why: str) -> list[dict]:
    """Недостающее из рецепта строками общего списка покупок."""
    out = []
    for slot in cover.slots:
        if slot["missing"]:
            target = {"id": slot["fits"][0]} if len(slot["fits"]) == 1 else {"group": slot["label"], "fits": slot["fits"]}
            out.append({**target, "qty": slot["missing"], "why": why})
    return out


def known_recipes(ctx: Context) -> set[str]:
    return {key for key, record in ctx.store.all("recipe").items() if record.data.get("known")}


def made_gift(catalog: Catalog, item: str, verdict: Taste, cover: Cover) -> Gift:
    """Подарок своими руками. Блюдо, которое можно дорого продать, дорогое и тогда, когда продукты дешёвые."""
    points = MOODS[verdict.mood] - pricey(max(cover.cost, worth(catalog, item))) - 5
    return Gift(item, verdict, points, dict(cover.items), made=True)


def made_options(ctx: Context, stock: Stock, people: list[str]) -> dict[str, list[Gift]]:
    """Что можно сделать каждому из свободных запасов по известным рецептам. Лучшее сверху."""
    catalog, out = ctx.catalog, {person: [] for person in people}
    for item in filter(None, (product_of(catalog, recipe) for recipe in sorted(known_recipes(ctx)))):
        tastes = {person: taste(catalog, person, item) for person in people}
        fans = {
            person: verdict
            for person, verdict in tastes.items()
            if verdict.mood in ("loved", "liked") and not treasure(catalog, item, verdict.mood)
        }
        if fans and (cover := fit(stock, slots_of(catalog, item))).ok:
            for person, verdict in fans.items():
                out[person].append(made_gift(catalog, item, verdict, cover))
    return {person: sorted(gifts, key=lambda gift: -gift.score) for person, gifts in out.items()}


def total(gifts: dict[str, Gift]) -> float:
    return sum(gift.score for gift in gifts.values())


class Handout:
    """Раздача подарков из одного запаса: предмет достаётся одному соседу, в том числе как продукт для чужого блюда."""

    def __init__(self, ctx: Context, stock: Stock, people: list[str]):
        self.catalog, self.tries, counts = ctx.catalog, 20, stock.free_counts()
        # За один расчёт запасы в аргументах не меняются, поэтому одно и то же не считается дважды.
        self.idea, self.cover, self.limited = cache(self.idea), cache(self.cover), cache(self.limited)
        self.made, self.bag = made_options(ctx, stock, people), {}
        for person in people:
            options = bag_options(ctx.catalog, counts, person)
            self.bag[person] = {key: gift for key, gift in options.items() if not treasure(ctx.catalog, key, gift.taste.mood)}

    def limited(self, stock: Stock, limits: frozenset[tuple[str, int]]) -> Stock:
        """Запас глазами соседа, чьё блюдо должно обойтись меньшим количеством спорных продуктов."""
        counts = stock.free_counts()
        return Stock({**counts, **{key: min(most, counts.get(key, 0)) for key, most in limits}}, {}, stock.price)

    def cover(self, item: str, stock: Stock) -> Cover:
        return fit(stock, slots_of(self.catalog, item))

    def idea(self, person: str, stock: Stock) -> Gift | None:
        """Лучшее, что ещё можно сделать соседу. Запас только убывает, поэтому прежняя оценка блюда вырасти не может."""
        best = None
        for gift in self.made[person]:
            if best and best.score >= gift.score:
                break
            if any(stock.free(part) < qty for part, qty in gift.spend.items()):
                cover = self.cover(gift.item, stock)
                if not cover.ok:
                    continue
                gift = made_gift(self.catalog, gift.item, gift.taste, cover)
            if best is None or gift.score > best.score:
                best = gift
        return best

    def versions(self, gift: Gift, stock: Stock, others: Counter, short: str) -> list[Gift]:
        """То же блюдо: не трогая выбранного для других, взяв из этого только спорный предмет short и самое дешёвое."""
        out, counts = {}, Counter(stock.free_counts())
        for wanted in (others, Counter({**others, short: 0}), Counter()):
            cover = fit(Stock(counts - wanted, {}, stock.price), slots_of(self.catalog, gift.item))
            if cover.ok:
                out.setdefault(frozenset(cover.items.items()), made_gift(self.catalog, gift.item, gift.taste, cover))
        return list(out.values())

    def share(self, people: list[str], stock: Stock, limits: dict[str, dict[str, int]], floor: float = 0) -> dict[str, Gift]:
        """Самая полезная раздача. Пусто, если лучше floor не получится.

        Сначала каждый получает лучшее, как будто за продукты никто не спорит. Если одного предмета не хватает на всех,
        сравниваются исходы: спорное блюдо готовим, а остальные выбирают заново, или берём в него на штуку меньше.
        """
        views = {key: self.limited(stock, frozenset(limits[key].items())) if key in limits else stock for key in people}
        ideas = {person: self.idea(person, views[person]) for person in people}
        counts = stock.free_counts()
        rows = [{key: gift.score for key, gift in self.bag[person].items() if key in counts} for person in people]
        for person, row in zip(people, rows, strict=True):
            if ideas[person]:
                row[MADE] = ideas[person].score
        given = assign(rows, {**counts, MADE: len(people)})
        gifts = {
            person: ideas[person] if item == MADE else self.bag[person][item]
            for person, item in zip(people, given, strict=True)
            if item
        }
        if total(gifts) <= floor:
            return {}
        spent = sum((Counter(gift.spend) for gift in gifts.values()), Counter())
        short = next((part for part, qty in spent.items() if qty > counts.get(part, 0)), None)
        if short is None:
            return gifts
        cook = next(person for person, gift in gifts.items() if gift.made and short in gift.spend)
        others, best = [person for person in people if person != cook], {}
        for gift in self.versions(gifts[cook], views[cook], spent - Counter(gifts[cook].spend), short):
            rest = Stock(Counter(counts) - Counter(gift.spend), {}, stock.price)
            plan = {cook: gift, **self.share(others, rest, limits, max(floor, total(best)) - gift.score)}
            best = max(best, plan, key=total)
            self.tries -= 1
            if self.tries < 0:
                break
        else:
            fewer = {**limits.get(cook, {}), short: gifts[cook].spend[short] - 1}
            best = self.share(people, stock, {**limits, cook: fewer}, max(floor, total(best))) or best
        return best if total(best) > floor else {}


def choose_gifts(ctx: Context, stock: Stock, waiting: list[str]) -> dict[str, Gift]:
    """Подарки всем сразу. Первыми выбирают те, у кого доверие ещё растёт, остальные получают из остатка."""
    gifts: dict[str, Gift] = {}
    full = {person for person in waiting if ctx.store.data("neighbor", person).get("bond") == MAX_BOND}
    for people in ([person for person in waiting if person not in full], [person for person in waiting if person in full]):
        chosen = Handout(ctx, stock, people).share(people, stock, {}) if people else {}
        for gift in chosen.values():
            for part, qty in gift.spend.items():
                stock.claim(part, qty, "neighbors", "Подарок")
        gifts.update(chosen)
    for gift in gifts.values():
        gift.left = max(0, (ctx.counts.get(gift.item) or 0) - sum(other.spend.get(gift.item, 0) for other in gifts.values()))
    return gifts


def taste_words(ctx: Context, verdict: Taste) -> str:
    if verdict.mood == "loved":
        return "Из списка любимых подарков"
    if verdict.mood == "liked":
        return "Нравится: " + ", ".join(phrase(ctx.catalog, tag) for tag in verdict.because) if verdict.because else "Нравится"
    return "Обычный подарок: приятнее ничего нет, либо оно отложено или редкое"


def explain(ctx: Context, gift: Gift) -> list[str]:
    """Почему именно этот подарок, короткими строками. Если его ещё нужно сделать, это сказано первым."""
    item, why = ctx.catalog.items[gift.item], taste_words(ctx, gift.taste)
    if gift.made:
        first = "Сначала приготовьте это блюдо" if "dish" in item else "Сначала изготовьте эту вещь"
        return [f"{first}: всё нужное уже есть", why]
    lines = [why, f"После всех подарков останется {gift.left}" if gift.left else "Больше таких в сумке не останется"]
    if 0 < (item.get("sell") or 0) <= 20:
        lines.append(f"Недорогой: продаётся за {counted(item['sell'], 'монетку', 'монетки', 'монеток')}")
    return lines


def wanted(ctx: Context, stock: Stock, person: str) -> tuple[str, list[dict]]:
    """Что раздобыть, если дарить нечего: любимую находку, продукты на самое близкое блюдо или вещь из магазина."""
    catalog, why = ctx.catalog, f"Подарок {dative(ctx.catalog, person)}"
    if not ctx.counts:
        return "Содержимое сумки пока неизвестно", []
    loved = [item for key in catalog.neighbors[person]["loved"] if (item := catalog.item(key))]
    places = {item["id"]: item.get("how") or "" for item in loved if item["kind"] in ("forage", "critter")}
    thing = next((key for key, how in places.items() if not how.startswith("Можно")), None)
    if thing is None:
        dishes = sorted(known_recipes(ctx) & catalog.dishes.keys())
        covers = {
            key: fit(stock, slots_of(catalog, key)) for key in dishes if taste(catalog, person, key).mood in ("loved", "liked")
        }
        if covers:
            near = min(covers, key=lambda key: covers[key].missing)
            return f"Не хватает продуктов на блюдо «{catalog.name(near)}»", needs_of(covers[near], why)
        thing = next((key for key, how in places.items() if how.startswith("Можно купить")), None)
    if thing:
        return f"Нужна любимая вещь: {catalog.name(thing)}", [{"id": thing, "qty": 1, "why": why}]
    return "В сумке нет подходящего подарка", []


# Просьбы ----------------------------------------------------------------------------------


def request_label(row: dict) -> str:
    """Просьба понятными словами: в источнике только обрывок фразы."""
    text, english, details = said(row["request"]), said(row["request"], "en"), said(row.get("details"))
    if details.casefold().startswith("фото"):
        return details[0].upper() + details[1:]
    if details:
        return text
    if "Tree" in english or english.endswith("crops"):
        return f"Посадить: {text}"
    if "Islet" in english:
        return "Поездка на островок" if english == "Islet" else f"Поездка: {text[0].lower()}{text[1:]}"
    return text if row.get("category") else f"Жест: {text.lower()}"


def request_qty(row: dict) -> int:
    """Сколько вещей нужно отдать. 0: просят что-то сделать. У таких строк источник не поясняет, какие вещи подходят."""
    first = said(row["request"], "en").split()[0]
    return 0 if not said(row.get("details")) else int(first) if first.isdigit() else NUMBERS.get(first, 0)


def request_fits(catalog: Catalog, row: dict) -> list[str]:
    """Какие предметы подходят под просьбу. Пусто, если просят не вещь."""
    english, category = said(row["request"], "en"), said(row.get("category"), "en")
    if not request_qty(row):
        return []
    if category.startswith("Flowers"):
        colour = category.partition("+ ")[2]
        return [key for key in catalog.flowers if not colour or catalog.items[key]["en"].casefold().startswith(colour.casefold())]
    if category == "Ore":
        return [key for key, item in catalog.items.items() if item.get("type") == "Руда"]
    if category == "Furniture + Natural Fiber":
        return [
            key
            for key, item in catalog.items.items()
            if item["kind"] == "furniture" and "material:natural-fiber" in (item.get("tags") or ())
        ]
    groups = {"Freshwater Fish": "freshwater-fish", "Saltwater Fish": "saltwater-fish", "Fruit (ingredient)": "fruit"}
    if category in groups:
        return catalog.by_class[groups[category]]
    kinds = {"Beetle": "creature:beetle", "Shore-Dweller": "creature:shore-dweller"}
    if category in kinds or category == "Fish":
        rare = "Rare" in english or "rare" in english
        return [
            key
            for key, item in catalog.items.items()
            if item["kind"] == "critter"
            and (kinds[category] in (item.get("tags") or ()) if category in kinds else item.get("cat") == "fish")
            and (not rare or (item.get("rarity") or 1) >= 3)
        ]
    named = catalog.by_name(said(row["details"], "en"))
    return [named] if named else []


def requests_of(catalog: Catalog, person: str) -> dict[str, dict]:
    """Все известные просьбы соседа: ключ → {label, qty, row}. Одинаковые строки источника сливаются."""
    out = {}
    for row in catalog.table("neighbor-requests", "all"):
        if row["neighbor"][0]["ref"] == person:
            key, label = said(row["request"], "en"), request_label(row)
            out.setdefault(label, {"key": key, "label": label, "qty": request_qty(row), "row": row})
    return {entry["key"]: entry for entry in out.values()}


def asked(ctx: Context, person: str) -> dict | None:
    """Просьба, которую игрок отметил сегодня."""
    key = ctx.store.data("day", f"{ctx.clock.game_day.isoformat()}|ask:{person}").get("request")
    return requests_of(ctx.catalog, person).get(key) if key else None


def request_card(ctx: Context, stock: Stock, person: str) -> Card | None:
    request = asked(ctx, person)
    if request is None or ctx.is_done(f"request:{person}"):
        return None
    state, why = ctx.store.data("neighbor", person), "Выполненная просьба повышает доверие"
    if idle := state.get("memo") or state.get("bond") == MAX_BOND:
        why = "Шкала полна: доверие, скорее всего, пропадёт" if state.get("memo") else "Доверие уже наибольшее"
    card = Card(
        id=f"request:{person}",
        module="neighbors",
        kind="request",
        person=person,
        minutes=5,
        value=30 if idle else 66,
        title=f"Просьба {genitive(ctx.catalog, person)}: {request['label']}",
        route=f"neighbors/{person}",
        why=[why, "Другая награда в источниках не описана"],
        facts=["neighbors.requests"],
    )
    if fits := request_fits(ctx.catalog, request["row"]):
        cover = stock.cover([{"label": request["label"], "qty": request["qty"], "fits": fits}])
        stock.take(cover, "neighbors", card.title)
        card.items = [{"id": item, "qty": qty, "role": "give"} for item, qty in cover.items.items()]
        if cover.ok:
            card.minutes, card.spend = 2, dict(cover.items)
            card.why.append("Всё нужное уже в сумке")
        else:
            card.needs = needs_of(cover, card.title)
            card.blocked = f"Не хватает: {cover.missing}"
    return card


# Ужины -------------------------------------------------------------------------------------


def meals_open(ctx: Context) -> bool | None:
    """Открыты ли ужины. None: уровень готовки неизвестен, и игрок ещё не ответил."""
    marked, level = ctx.store.data("settings", "meals").get("open"), ctx.settings["chef_level"]
    return marked if marked or level is None else level >= MEAL_CHEF


def meals_held(ctx: Context) -> list[Record]:
    """Отметки об ужинах этой недели. Неделя считается с понедельника: точный день сброса неизвестен."""
    held = []
    for key, record in ctx.store.all("done").items():
        day, _, card = key.partition("|")
        if card.startswith("dinner:"):
            year, week, _ = date.fromisoformat(day).isocalendar()
            if f"{year}-W{week:02d}" == ctx.clock.week:
                held.append(record)
    return held


def meals_used(ctx: Context) -> int:
    """Сколько ужинов уже было. Поправка игрока относится только к отметкам, которые стояли в ту минуту."""
    held, fixed = meals_held(ctx), ctx.store.get("day", f"{ctx.clock.week}|meals")
    before = sum(record.observed_at <= fixed.observed_at for record in held) if fixed else 0
    known = max(0, before + fixed.data["extra"]) if fixed else 0
    return min(WEEK_MEALS, known + len(held) - before)


def last_meals(ctx: Context) -> dict[str, str]:
    """Когда с кем ужинали в последний раз."""
    out: dict[str, str] = {}
    for key in ctx.store.all("done"):
        day, _, card = key.partition("|")
        if card.startswith("dinner:"):
            person = card.removeprefix("dinner:")
            out[person] = max(out.get(person, ""), day)
    return out


@dataclass
class Dinner:
    """Пара блюд под тему."""

    theme: str
    dishes: list[str]
    ready: list[str]  # какие из них уже лежат в сумке
    cover: Cover

    @property
    def ok(self) -> bool:
        return self.cover.ok


@dataclass(frozen=True)
class Choice:
    """Блюдо, которое можно поставить на стол. missing и cost оценены по слотам отдельно, точный счёт делает fit."""

    ready: bool
    slots: list[dict]
    missing: int
    cost: float


class Menu:
    """Что можно поставить на стол: готовые блюда из сумки и те, чьи рецепты известны. Пара считается один раз на всех гостей."""

    def __init__(self, ctx: Context, stock: Stock):
        self.ctx, self.stock, self.covers = ctx, stock, {}

    @cached_property
    def choices(self) -> dict[str, Choice]:
        """Самые доступные блюда сверху."""
        out, known, stock = {}, known_recipes(self.ctx), self.stock
        for key, item in self.ctx.catalog.dishes.items():
            ready = stock.free(key) > 0
            if not ready and key not in known:
                continue
            slots = [{"label": item["ru"], "qty": 1, "fits": [key]}] if ready else item["dish"]["slots"]
            prices = [[stock.price(part) for part in slot["fits"] if part in stock.counts and stock.free(part)] for slot in slots]
            out[key] = Choice(ready, slots, sum(not row for row in prices), sum(min(row, default=0) for row in prices))
        return dict(sorted(out.items(), key=lambda row: (row[1].missing, row[1].cost, row[0])))

    def cover(self, pair: tuple[str, str]) -> Cover:
        if pair not in self.covers:
            self.covers[pair] = fit(self.stock, [slot for key in pair for slot in self.choices[key].slots])
        return self.covers[pair]


def dinners(menu: Menu, person: str) -> list[Dinner]:
    """Лучшая пара для каждой темы. Сначала то, что можно подать сейчас, затем где не хватает меньше."""
    catalog, out = menu.ctx.catalog, []
    order = [key for key in menu.choices if taste(catalog, person, key).mood not in ("disliked", "unsure")]
    for theme in THEMES:
        best = None
        for pair in combinations([key for key in order if theme in (catalog.items[key].get("tags") or ())][:5], 2):
            cover = menu.cover(pair)
            if best is None or (cover.missing, cover.cost) < (best.cover.missing, best.cover.cost):
                best = Dinner(theme, list(pair), [key for key in pair if menu.choices[key].ready], cover)
            if cover.ok:
                break
        if best:
            out.append(best)
    return sorted(out, key=lambda dinner: (dinner.cover.missing, -len(dinner.ready), dinner.cover.cost))


def invite(menu: Menu, order: list[str]) -> tuple[str, Dinner] | None:
    """Кого позвать: первого, с кем можно поужинать сейчас, иначе первого, для кого вообще есть пара блюд."""
    later = None
    for person in order:
        if found := dinners(menu, person):
            if found[0].ok:
                return person, found[0]
            later = later or (person, found[0])
    return later


def guests(ctx: Context, residents: list[str]) -> list[str]:
    """Кого полезнее позвать: сначала те, у кого доверие ещё растёт и с кем давно не ужинали."""
    seen = last_meals(ctx)

    def rank(person: str) -> tuple:
        state = ctx.store.data("neighbor", person)
        return (
            bool(state.get("memo")),
            state.get("bond") == MAX_BOND,
            seen.get(person, ""),
            state.get("bond") or MAX_BOND,
            person,
        )

    return sorted((key for key in residents if not ctx.is_done(f"dinner:{key}")), key=rank)


def guest_reasons(ctx: Context, person: str) -> list[str]:
    state, seen = ctx.store.data("neighbor", person), last_meals(ctx).get(person)
    if state.get("memo"):
        return ["Шкала доверия полна: сначала лучше выполнить задание доверия"]
    why = ["Ужин вместе ещё не отмечен" if seen is None else f"Последний ужин был {short_date(seen)}"]
    bond = state.get("bond")
    if bond == MAX_BOND:
        return [*why, "Доверие уже наибольшее, ужин ради подарка"]
    if bond and (perk := next((row for row in perks_of(ctx.catalog, person) if row["level"] > bond), None)):
        why.append(f"Доверие пригодится: на {perk['level']} уровне откроется «{perk['name']}»")
    return why


def short_date(iso: str) -> str:
    months = (
        "января",
        "февраля",
        "марта",
        "апреля",
        "мая",
        "июня",
        "июля",
        "августа",
        "сентября",
        "октября",
        "ноября",
        "декабря",
    )
    day = date.fromisoformat(iso)
    return f"{day.day} {months[day.month - 1]}"


def dinner_card(ctx: Context, person: str, dinner: Dinner) -> Card:
    catalog, used = ctx.catalog, meals_used(ctx)
    title = f"Ужин с {instrumental(catalog, person)}: {THEMES[dinner.theme].lower()}"
    names = " и ".join(f"«{catalog.name(key)}»" for key in dinner.dishes)
    card = Card(
        id=f"dinner:{person}",
        module="neighbors",
        kind="dinner",
        person=person,
        title=title,
        minutes=12,
        value=72,
        route=f"neighbors/dinner/{person}",
        items=[{"id": key, "qty": 1, "role": "ready" if key in dinner.ready else "cook"} for key in dinner.dishes],
        why=[
            f"На стол: {names}",
            *guest_reasons(ctx, person),
            f"На этой неделе {used} из {WEEK_MEALS} ужинов",
            "Темы предлагает сосед: если этой нет, на странице есть другие пары",
        ],
        facts=["meals.weekly-limit", "meals.themes", "meals.bond", "meals.result-rule"],
        data={"theme": dinner.theme, "dishes": dinner.dishes},
    )
    if dinner.ok:
        card.spend = dict(dinner.cover.items)
    else:
        card.needs = needs_of(dinner.cover, title)
        card.blocked = f"Не хватает продуктов: {dinner.cover.missing}"
    return card


# План ---------------------------------------------------------------------------------------


def perks_of(catalog: Catalog, person: str) -> list[dict]:
    rows = [row for row in catalog.table("friendship", "perks") if row["neighbor"][0]["ref"] == person]
    return sorted(
        ({"level": row["level"], "name": said(row["perk"]), "effect": said(row["effect"])} for row in rows),
        key=lambda row: row["level"],
    )


def plain_title(name: str) -> str:
    """Название без внешних кавычек. Кавычки внутри становятся вложенными."""
    if name.startswith("«") and name.find("»") == len(name) - 1:
        name = name[1:-1]
    return name.replace("«", "„").replace("»", "“")


def memo_of(catalog: Catalog, person: str, level: int | None) -> str | None:
    """Задание, которое открывает уровень."""
    return next(
        (
            plain_title(said(row["memo"]))
            for row in catalog.table("bond-levels", "bond-memos")
            if row["level"] == level and row["neighbor"][0]["ref"] == person
        ),
        None,
    )


def is_birthday(ctx: Context, person: str) -> bool:
    birthday, today = ctx.catalog.neighbors[person].get("birthday"), ctx.clock.game_day
    return bool(birthday) and (birthday["day"], birthday["month"]) == (today.day, today.month)


def talk_card(ctx: Context, person: str, bond: int | None) -> Card:
    why = ["Первый разговор за день повышает доверие"]
    if bond == MAX_BOND:
        why = ["Доверие уже наибольшее, но общение поливает Цветок дружбы"]
    return Card(
        id=f"talk:{person}",
        module="neighbors",
        kind="talk",
        person=person,
        daily=True,
        minutes=1,
        title=f"Поговорить с {instrumental(ctx.catalog, person)}",
        why=why,
        value=16 if bond == MAX_BOND else 50,
        route=f"neighbors/{person}",
        facts=["neighbors.friendship-flower" if bond == MAX_BOND else "bond.daily-chat"],
    )


def memo_card(ctx: Context, person: str, bond: int | None) -> Card:
    name = memo_of(ctx.catalog, person, bond + 1) if bond else None
    return Card(
        id=f"memo:{person}",
        module="neighbors",
        kind="memo",
        person=person,
        minutes=15,
        value=78,
        route=f"neighbors/{person}",
        title=f"Задание доверия {genitive(ctx.catalog, person)}" + (f": «{name}»" if name else ""),
        why=[
            "Шкала доверия полна, уровень вырастет только после задания",
            "До этого доверие за разговоры и подарки, скорее всего, пропадает",
        ],
        facts=["bond.memo-gate", "bond.overflow"],
        data={"bond": bond},
    )


def gift_card(ctx: Context, stock: Stock, free: Stock, person: str, gift: Gift | None) -> Card:
    catalog, to, bond = ctx.catalog, dative(ctx.catalog, person), ctx.store.data("neighbor", person).get("bond")
    card = Card(
        id=f"gift:{person}",
        module="neighbors",
        kind="gift",
        person=person,
        daily=True,
        minutes=1.5,
        value=30,
        title=f"Подарок {to}",
        why=["Один подарок в день повышает доверие"],
        route=f"neighbors/{person}",
        facts=["gifts.daily-limit"],
    )
    if gift is None:
        card.blocked, card.needs = wanted(ctx, free, person)
        return card
    make = "" if not gift.made else "Приготовить и " if gift.item in catalog.dishes else "Изготовить и "
    card.title = f"{make}{'подарить' if make else 'Подарить'} {to}: {catalog.name(gift.item)}"
    card.why, card.minutes = explain(ctx, gift), 5 if gift.made else 1.5
    card.value = 20 if bond == MAX_BOND else CARD_VALUES[gift.taste.mood]
    if bond == MAX_BOND:
        card.why.append("Доверие уже наибольшее, можно и пропустить")
    if is_birthday(ctx, person):
        card.why.insert(0, "Сегодня день рождения")
        card.value += 10
    card.items = [{"id": gift.item, "qty": 1, "role": "cook" if gift.made else "give"}]
    if gift.made:
        card.items += [{"id": part, "qty": qty, "role": "spend"} for part, qty in gift.spend.items()]
    card.spend, card.facts = gift.spend, ["gifts.daily-limit", "gifts.reactions"]
    card.data = {"item": gift.item, "made": gift.made}
    for part, qty in gift.spend.items():
        stock.claim(part, qty, "neighbors", f"Подарок {to}")
    return card


def residents_of(ctx: Context) -> list[str]:
    homes = ctx.store.all("neighbor")
    return [key for key in people(ctx.catalog) if key in homes and homes[key].data.get("home")]


def plan(ctx: Context, stock: Stock) -> Section:
    residents, cards = residents_of(ctx), []
    state = {key: ctx.store.data("neighbor", key) for key in residents}
    cards += [card for key in residents if (card := request_card(ctx, stock, key))]
    waiting = [key for key in residents if not state[key].get("memo") and not ctx.is_done(f"gift:{key}")]
    free = spare(ctx, stock)
    gifts = choose_gifts(ctx, free, waiting)
    for key in residents:
        bond = state[key].get("bond")
        if state[key].get("memo"):
            cards.append(memo_card(ctx, key, bond))
            continue
        if not ctx.is_done(f"talk:{key}"):
            cards.append(talk_card(ctx, key, bond))
        if key in waiting:
            cards.append(gift_card(ctx, stock, free, key, gifts.get(key)))
    menu, order = Menu(ctx, free), guests(ctx, residents)
    today = any(card.startswith("dinner:") for card in ctx.done)
    if meals_open(ctx) and meals_used(ctx) < WEEK_MEALS and not today and (found := invite(menu, order)):
        guest, dinner = found
        order = [guest, *(key for key in order if key != guest)]
        cards.append(dinner_card(ctx, guest, dinner))
        stock.take(dinner.cover, "neighbors", cards[-1].title)
    return Section(cards, {"gifts": gifts, "table": free, "menu": menu, "guests": order})


def complete(app: App, change: Change, card: Card, extra: dict) -> None:
    """После задания доверия уровень растёт, после ужина остаётся запись о блюдах."""
    if card.id.startswith("memo:"):
        bond = app.store.data("neighbor", card.person).get("bond")
        change.merge("neighbor", card.person, memo=False, bond=min(MAX_BOND, bond + 1) if bond else None)
    elif card.kind == "dinner":
        change.merge(
            "done", f"{app.clock().game_day.isoformat()}|{card.id}", theme=card.data["theme"], dishes=card.data["dishes"]
        )


# Экран -----------------------------------------------------------------------------------------


def known_person(app: App, body: dict) -> str:
    key = str(body.get("id"))
    if key not in people(app.catalog):
        raise UserError("Такого соседа нет в справочнике.")
    return key


def short_state(ctx: Context, person: str) -> dict:
    state = ctx.store.data("neighbor", person)
    return {
        **ctx.catalog.neighbor_brief(person),
        "home": bool(state.get("home")),
        "bond": state.get("bond"),
        "memo": bool(state.get("memo")),
    }


def gift_view(ctx: Context, gift: Gift | None) -> dict | None:
    if gift is None:
        return None
    return {
        "item": ctx.catalog.brief(gift.item),
        "mood": gift.taste.mood,
        "made": gift.made,
        "why": explain(ctx, gift),
        "spend": [{"item": ctx.catalog.brief(part), "qty": qty} for part, qty in gift.spend.items()] if gift.made else [],
    }


def today_view(app: App, ctx: Context, person: str) -> dict:
    """Что сделано с соседом сегодня и что предлагает план."""
    day = app.day()
    gift, favour = day.card(f"gift:{person}"), day.card(f"request:{person}")
    request = asked(ctx, person)
    done = ctx.done.get(f"gift:{person}")
    return {
        "done": {kind: ctx.is_done(f"{kind}:{person}") for kind in KINDS},
        "gift": gift_view(ctx, day.sections["neighbors"].data["gifts"].get(person)),
        "gift_blocked": gift.blocked if gift else None,
        "given": done.data["title"] if done else None,
        "request": request["label"] if request else None,
        "request_blocked": favour.blocked if favour else None,
        "request_ready": bool(favour and favour.items and not favour.blocked),
        "request_why": favour.why if favour else [],
        "seen": {card.kind: card.stamp for card in (gift, favour) if card},
        "birthday_today": is_birthday(ctx, person),
    }


def meeting(ctx: Context, person: str) -> dict:
    """Как познакомиться и что нужно до третьего уровня."""
    rows = ctx.catalog.table("islets", "encounters")
    row = next((row for row in rows if any(who["ref"] == person for who in row["neighbor"])), None)
    bond, snowy = ctx.store.data("neighbor", person).get("bond") or 0, False
    first = MEETING_OTHER.get(person, "Место первой встречи в справочнике не указано.")
    if row:
        islet, snowy = said(row["islet"]).removeprefix("Встреча: "), said(row["zone"], "en").startswith("Season of Snowfall")
        first = f"Первая встреча: {islet[0].lower()}{islet[1:]} ({said(row['zone'])})"
    over = snowy and snow_until(ctx) is None
    if over and bond < 2:
        first += ". Снежный сезон закончился, когда он вернётся, неизвестно"
    steps = [{"text": first, "done": bond >= 1}]
    if again := memo_of(ctx.catalog, person, 2):
        steps.append({"text": f"2 уровень. {again}", "done": bond >= 2})
    task = memo_of(ctx.catalog, person, 3)
    steps.append(
        {"text": f"3 уровень. {f'Задание «{task}», затем' if task else 'Затем'} приглашение на въезд", "done": bond >= 3}
    )
    return {"steps": steps, "seasonal": snowy and not over}


def dinner_view(ctx: Context, dinner: Dinner, person: str) -> dict:
    catalog = ctx.catalog
    return {
        "theme": dinner.theme,
        "name": THEMES[dinner.theme],
        "ok": dinner.ok,
        "cost": round(dinner.cover.cost),
        "dishes": [
            {
                "item": catalog.brief(key),
                "ready": key in dinner.ready,
                "liked": taste(catalog, person, key).mood in ("loved", "liked"),
            }
            for key in dinner.dishes
        ],
        "spend": [{"item": catalog.brief(key), "qty": qty} for key, qty in dinner.cover.items.items() if key not in dinner.ready],
        "missing": [
            {"label": slot["label"], "qty": slot["missing"], "item": catalog.brief(slot["fits"][0]) if slot["fits"] else None}
            for slot in dinner.cover.slots
            if slot["missing"]
        ],
    }


def snow_until(ctx: Context) -> str | None:
    """До какого дня встречаются снежные соседи. None, если сезон прошёл."""
    end = datetime.fromisoformat(facts()["facts"]["time.snow-season"]["value"]["end"])
    return end.date().isoformat() if ctx.clock.now < end else None


@router.get("/list")
def listing(app: App, query: dict) -> dict:
    ctx = app.day().ctx
    residents = residents_of(ctx)
    others = [{**short_state(ctx, key), **meeting(ctx, key)} for key in people(app.catalog) if key not in residents]
    others.sort(key=lambda row: (-(row["bond"] or 0), not row["seasonal"], row["ru"]))
    return {
        "residents": [
            {
                **short_state(ctx, key),
                "today": today_view(app, ctx, key),
                "next_memo": memo_of(app.catalog, key, (ctx.store.data("neighbor", key).get("bond") or 0) + 1),
            }
            for key in residents
        ],
        "others": others,
        "snow_until": snow_until(ctx),
    }


@router.get("/dinner")
def dinner(app: App, query: dict) -> dict:
    """Совместный ужин: гость, темы и блюда. guest меняет гостя."""
    day = app.day()
    ctx, data = day.ctx, day.sections["neighbors"].data
    order: list[str] = data["guests"]
    person = query["guest"] if query.get("guest") in order else next(iter(order), None)
    held = [key.removeprefix("dinner:") for key in ctx.done if key.startswith("dinner:")]
    return {
        "open": meals_open(ctx),
        "chef": ctx.settings["chef_level"],
        "used": meals_used(ctx),
        "limit": WEEK_MEALS,
        "today": [app.catalog.neighbor_brief(key) for key in held],
        "recipes_known": bool(known_recipes(ctx)),
        "guests": [{**short_state(ctx, key), "why": guest_reasons(ctx, key)} for key in order],
        "guest": person,
        "themes": [dinner_view(ctx, row, person) for row in dinners(data["menu"], person)] if person else [],
        "gifts": [app.catalog.brief(f"furniture.{number}") for number in MEAL_GIFTS.get(person, ())],
    }


def active_now(hours: str, hour: int) -> bool:
    return any(int(start) <= hour < int(end) for start, end in re.findall(r"(\d+):00–(\d+):00", hours))


def pastimes(ctx: Context, person: str) -> list[dict]:
    """Чем сосед склонен заниматься в этот час. Сначала занятия с прибавкой именно сейчас."""
    bond = ctx.store.data("neighbor", person).get("bond") or 0
    column, order, rows = "close" if bond >= CLOSE_BOND else "early", ("Очень часто", "Часто", "Иногда", "Редко"), []
    for row in ctx.catalog.table("neighbor-routines", person.replace(".", "-")):
        often, hours = said(row.get(column)), said(row.get("hours"))
        timed = ":00–" in hours
        if often in order and (not timed or active_now(hours, ctx.clock.hour)):
            weather = said(row.get("likes"))
            rows.append({"name": said(row["activity"]), "often": often, "hours": hours if timed else None, "weather": weather})
    return sorted(rows, key=lambda row: (not row["hours"], order.index(row["often"])))[:5]


def levels(ctx: Context, person: str) -> list[dict]:
    """Уровни доверия: что открывает каждый и какое задание к нему ведёт."""
    catalog, perks = ctx.catalog, perks_of(ctx.catalog, person)
    best = next((row for row in catalog.table("bond-levels", "bff-gifts") if row["neighbor"][0]["ref"] == person), {})
    last = [catalog.brief(entry["ref"]) for kind in ("outfit", "recipe") for entry in best.get(kind) or ()]
    out = []
    for row in catalog.table("neighbor-planner", "shared-talents"):
        own = [{"name": perk["name"], "text": perk["effect"]} for perk in perks if perk["level"] == row["level"]]
        out.append(
            {
                "level": row["level"],
                "name": said(row["talent"]),
                "text": said(row["does"]),
                "own": own,
                "items": last if row["level"] == MAX_BOND else [],
                "memo": memo_of(catalog, person, row["level"]),
            }
        )
    return out


def payoff(ctx: Context, person: str) -> str:
    """Стоит ли растить доверие дальше."""
    bond, perks = ctx.store.data("neighbor", person).get("bond"), perks_of(ctx.catalog, person)
    if bond is None:
        return "Отметьте уровень доверия, и станет видно, что откроется дальше."
    if bond == MAX_BOND:
        return "Все уровни пройдены. Теперь общение нужно только Цветку дружбы."
    if ahead := next((perk for perk in perks if perk["level"] > bond), None):
        return f"Стоит растить до {ahead['level']} уровня: откроется «{ahead['name']}»."
    opened = "Личные таланты уже открыты. " if perks else "Личных талантов в справочнике нет. "
    return opened + "Впереди общие награды, а на 8 уровне наряд лучшего друга и особый рецепт."


def slot_rows(catalog: Catalog, stock: Stock, cover: Cover) -> list[dict]:
    """Строки рецепта. Одинаковые слоты складываются. have None: в сумке ничего из подходящего не отмечено."""
    rows: dict[str, dict] = {}
    for slot in cover.slots:
        label = slot["label"][0].upper() + slot["label"][1:]
        picture = next(iter(slot["use"]), slot["fits"][0] if slot["fits"] else slot["label"])
        row = rows.setdefault(label, {"label": label, "need": 0, "have": None, "item": catalog.brief(picture)})
        row["need"] += slot["qty"]
        if any(stock.have(key) is not None for key in slot["fits"]):
            row["have"] = (row["have"] or 0) + slot["qty"] - slot["missing"]
    return list(rows.values())


def make_view(ctx: Context, stock: Stock, person: str, item: str, known: set[str]) -> dict:
    """Рецепт подарка со списком материалов и нехваткой."""
    catalog, cover = ctx.catalog, fit(stock, slots_of(ctx.catalog, item))
    recipe, entry = recipe_of(catalog, item), catalog.items[item]
    teacher, bond = entry.get("dish", {}).get("teacher"), ctx.store.data("neighbor", person).get("bond") or 0
    note = None
    if recipe not in known:
        if teacher:
            low = teacher != person or bond < MAX_BOND
            note = (
                f"Особый рецепт: его даёт {catalog.name(teacher)} на 8 уровне доверия"
                if low
                else "Отметьте рецепт на кухне, если он уже открыт"
            )
        else:
            note = "Рецепт не отмечен как известный" if "dish" in entry else "Нужна карта идей, отметки о ней нет"
    verdict = taste(catalog, person, item)
    return {
        "item": catalog.brief(item),
        "mood": verdict.mood,
        "why": taste_words(ctx, verdict),
        "dish": "dish" in entry,
        "known": recipe in known,
        "note": note,
        "missing": cover.missing,
        "ok": cover.ok and recipe in known,
        "slots": slot_rows(catalog, stock, cover),
    }


def makes(ctx: Context, stock: Stock, person: str, chosen: str | None) -> list[dict]:
    """Что можно приготовить или изготовить в подарок: всё любимое и ближайшее из приятного."""
    catalog, known = ctx.catalog, known_recipes(ctx)
    loved = [key for key in catalog.neighbors[person]["loved"] if key in catalog.items and recipe_of(catalog, key)]
    liked = [key for recipe in known if (key := product_of(catalog, recipe)) and taste(catalog, person, key).mood == "liked"]
    rows = [make_view(ctx, stock, person, key, known) for key in dict.fromkeys((*loved, *liked)) if key != chosen]
    rows.sort(key=lambda row: (not row["ok"], row["mood"] != "loved", not row["known"], row["missing"], row["item"]["ru"]))
    return rows[:4]


def own_table(data: dict, person: str) -> Stock:
    """Свободное для этого соседа: вместе с тем, что план отложил на подарок ему же."""
    table, gift = data["table"], data["gifts"].get(person)
    return Stock(Counter(table.free_counts()) + Counter(gift.spend), {}, table.price) if gift else table


def alternatives(ctx: Context, day_stock: Stock, person: str, chosen: str | None) -> list[dict]:
    """Другие подарки из сумки, лучшие сверху. Защищённое не показывается, обещанное подписано."""
    free, rows = spare(ctx, ctx.stock()), []
    own = f"Подарок {dative(ctx.catalog, person)}"
    promised = {row.item: row.why for row in day_stock.claims if row.why != own and not day_stock.free(row.item)}
    options = bag_options(ctx.catalog, ctx.stock().free_counts(), person)
    for key, gift in sorted(options.items(), key=lambda row: -row[1].score):
        if key == chosen:
            continue
        if key in promised:
            why = f"Обещано: {promised[key]}"
        elif not free.free(key):
            why = "Отложено для вашей цели"
        elif treasure(ctx.catalog, key, gift.taste.mood):
            why = "Редкая вещь, поэтому план её не предлагает"
        else:
            why = "Обычный подарок" if gift.taste.mood == "neutral" else taste_words(ctx, gift.taste)
        rows.append({"item": ctx.catalog.brief(key), "qty": ctx.counts[key], "mood": gift.taste.mood, "why": why})
    return rows[:8]


@router.get("/person")
def person_page(app: App, query: dict) -> dict:
    key = known_person(app, query)
    day, catalog = app.day(), app.catalog
    ctx, person = day.ctx, catalog.neighbors[key]
    data, service = day.sections["neighbors"].data, f"service.{person['slug']}"
    chosen = data["gifts"].get(key)
    state = short_state(ctx, key)
    fact = facts()["facts"].get(service)
    companion = next((row for row in catalog.table("neighbor-planner", "neighbors") if row["neighbor"][0]["ref"] == key), {})
    liked = [
        {"item": catalog.brief(item), "qty": ctx.counts[item]}
        for item, gift in bag_options(catalog, ctx.stock().free_counts(), key).items()
        if gift.taste.mood == "liked"
    ]
    return {
        **state,
        "she": person["pronouns"] == "she",
        "about": person.get("about"),
        "role": person["facts"].get("Role"),
        "link": catalog.link(key),
        "today": today_view(app, ctx, key),
        "meeting": None if state["home"] else meeting(ctx, key),
        "levels": levels(ctx, key),
        "payoff": payoff(ctx, key),
        "next_memo": memo_of(catalog, key, (state["bond"] or 0) + 1) if state["bond"] else None,
        "service": {"id": service, "text": fact["text"], "title": fact["title"].partition(": ")[2]}
        if fact and fact["status"] != "unknown"
        else None,
        "loved": [
            {"item": catalog.brief(item), "qty": ctx.counts.get(item), "where": where(app, item)}
            for item in person["loved"]
            if item in catalog.items
        ],
        "liked": [phrase(catalog, tag) for tag in person["liked_tags"]],
        "liked_have": liked[:12],
        "disliked": [phrase(catalog, tag) for tag in person["disliked_tags"]]
        + [catalog.name(item) for item in person["disliked"] if item in catalog.items],
        "bag_known": bool(ctx.counts),
        "alternatives": alternatives(ctx, day.stock, key, chosen.item if chosen else None),
        "makes": makes(ctx, own_table(data, key), key, chosen.item if chosen else None),
        "pastimes": pastimes(ctx, key),
        "hour": ctx.clock.hour,
        "requests": [
            {"key": row["key"], "label": row["label"], "fits": bool(request_fits(catalog, row["row"]))}
            for row in requests_of(catalog, key).values()
        ],
        "skills": {
            "expert": said(companion.get("expert")),
            "enthusiast": said(companion.get("enthusiast")),
            "weak": said(companion.get("weak")),
        },
    }


# Действия ---------------------------------------------------------------------------------------


@router.post("/home")
def set_home(app: App, body: dict) -> dict:
    """Живёт ли сосед на планете."""
    key, home = known_person(app, body), bool(body.get("on"))
    with app.store.change(f"{app.catalog.name(key)}: {'живёт у меня' if home else 'не живёт у меня'}") as change:
        change.put("neighbor", key, {"bond": None, "memo": False, **app.store.data("neighbor", key), "home": home})
    return {"change_id": change.id}


@router.post("/bond")
def set_bond(app: App, body: dict) -> dict:
    """Уровень доверия из Звёздной бухты. null: снова неизвестен."""
    key, bond = known_person(app, body), body.get("bond")
    if bond is not None and not (isinstance(bond, int) and 1 <= bond <= MAX_BOND):
        raise UserError("Уровень доверия бывает от 1 до 8.")
    with app.store.change(f"{app.catalog.name(key)}: уровень {bond or 'неизвестен'}") as change:
        change.put("neighbor", key, {"home": False, **app.store.data("neighbor", key), "bond": bond, "memo": False})
    return {"change_id": change.id}


@router.post("/memo")
def set_memo(app: App, body: dict) -> dict:
    """Шкала доверия полна и ждёт задания."""
    key = known_person(app, body)
    with app.store.change(f"{app.catalog.name(key)}: {'ждёт задания' if body.get('on') else 'задание не нужно'}") as change:
        change.put(
            "neighbor", key, {"home": False, "bond": None, **app.store.data("neighbor", key), "memo": bool(body.get("on"))}
        )
        change.delete("done", f"{app.clock().game_day.isoformat()}|memo:{key}")
    return {"change_id": change.id}


def entry(card_id: str, title: str, spend: dict[str, int], **more: object) -> dict:
    """Запись об одном сделанном деле. В more приходит номер изменения, если отметку снимают вместе с ним."""
    kind, _, person = card_id.partition(":")
    record = {"module": "neighbors", "kind": kind, "title": title, "person": person, "spend": spend, "gain": {}}
    return {**record, "at": utc_now(), **more}


def mark(app: App, card_id: str, title: str, spend: dict[str, int], **more: object) -> str:
    """Отметка действия, которое игрок выбрал сам, а не взял из плана."""
    key = f"{app.clock().game_day.isoformat()}|{card_id}"
    if app.store.get("done", key):
        raise UserError("Это уже отмечено.")
    with app.store.change(title, "action") as change:
        change.put("done", key, entry(card_id, title, spend, change=change.id, **more))
        adjust(app, change, spend, {})
    return change.id


def talk_title(app: App, person: str) -> str:
    return f"Поговорить с {instrumental(app.catalog, person)}"


@router.post("/talk")
def talk(app: App, body: dict) -> dict:
    key = known_person(app, body)
    return {"change_id": mark(app, f"talk:{key}", talk_title(app, key), {})}


@router.post("/talk_all")
def talk_all(app: App, body: dict) -> dict:
    """Все разговоры одним изменением. Номера изменения в отметках нет, поэтому каждую можно снять отдельно."""
    ctx = app.day().ctx
    waiting = [key for key in residents_of(ctx) if not ctx.store.data("neighbor", key).get("memo")]
    left = [key for key in waiting if not ctx.is_done(f"talk:{key}")]
    if not left:
        raise UserError("Все разговоры уже отмечены.")
    with app.store.change("Разговоры с соседями", "action") as change:
        for key in left:
            change.put("done", f"{ctx.clock.game_day.isoformat()}|talk:{key}", entry(f"talk:{key}", talk_title(app, key), {}))
    return {"change_id": change.id, "count": len(left)}


@router.post("/gift")
def give(app: App, body: dict) -> dict:
    """Подарок по выбору игрока. made: сделан сейчас, поэтому списываются материалы."""
    key, item_id = known_person(app, body), str(body.get("item"))
    item = app.catalog.item(item_id)
    if item is None or not giftable(item, "loved"):
        raise UserError("Этот предмет подарить нельзя.")
    if taste(app.catalog, key, item_id).mood == "disliked":
        raise UserError(f"{app.catalog.name(key)} вернёт этот подарок: такое не по вкусу.")
    spend = {item_id: 1}
    if body.get("made"):
        if recipe_of(app.catalog, item_id) is None:
            raise UserError("Рецепта этой вещи нет в справочнике.")
        cover = fit(own_table(app.day().sections["neighbors"].data, key), slots_of(app.catalog, item_id))
        if not cover.ok:
            raise UserError("Материалов уже не хватает. Посмотрите на обновлённый список.")
        spend = dict(cover.items)
    return {"change_id": mark(app, f"gift:{key}", f"Подарить {dative(app.catalog, key)}: {item['ru']}", spend)}


@router.post("/ask")
def ask(app: App, body: dict) -> dict:
    """О чём сосед попросил сегодня. null: ни о чём."""
    key, request = known_person(app, body), body.get("request")
    if request is not None and request not in requests_of(app.catalog, key):
        raise UserError("Такой просьбы нет в списке.")
    today = app.clock().game_day.isoformat()
    with app.store.change(f"Просьба {genitive(app.catalog, key)}") as change:
        if request is None:
            change.delete("day", f"{today}|ask:{key}")
        else:
            change.put("day", f"{today}|ask:{key}", {"request": request})
            change.delete("done", f"{today}|request:{key}")
    return {"change_id": change.id}


@router.post("/meal")
def meal(app: App, body: dict) -> dict:
    """Ужин состоялся. Без темы записывается только сам ужин, продукты не списываются."""
    key, theme, data = known_person(app, body), body.get("theme"), app.day().sections["neighbors"].data
    if key not in residents_of(app.day().ctx):
        raise UserError("На ужин можно позвать только того, кто живёт на планете.")
    if meals_used(app.day().ctx) >= WEEK_MEALS:
        raise UserError("Оба ужина этой недели уже отмечены. Если это не так, поправьте счётчик.")
    found = next((row for row in dinners(data["menu"], key) if row.theme == theme), None) if theme else None
    if theme and (found is None or not found.ok):
        raise UserError("Продуктов на эту пару уже не хватает.")
    title = f"Ужин с {instrumental(app.catalog, key)}" + (f": {THEMES[theme].lower()}" if found else "")
    more = {"theme": theme, "dishes": found.dishes} if found else {}
    return {"change_id": mark(app, f"dinner:{key}", title, dict(found.cover.items) if found else {}, **more)}


@router.post("/meal_count")
def meal_count(app: App, body: dict) -> dict:
    """Поправка недельного счётчика, если ужин был до установки приложения или неделя в игре уже обновилась."""
    ctx, count = app.day().ctx, body.get("count")
    if not isinstance(count, int) or not 0 <= count <= WEEK_MEALS:
        raise UserError("За неделю бывает не больше двух ужинов.")
    with app.store.change(f"Ужинов на этой неделе: {count}") as change:
        change.put("day", f"{ctx.clock.week}|meals", {"extra": count - len(meals_held(ctx))})
    return {"change_id": change.id}


@router.post("/meals_open")
def set_meals_open(app: App, body: dict) -> dict:
    with app.store.change("Ужины открыты" if body.get("on") else "Ужины ещё закрыты") as change:
        change.put("settings", "meals", {"open": bool(body.get("on"))})
    return {"change_id": change.id}


@router.post("/unmark")
def unmark(app: App, body: dict) -> dict:
    """Снимает отметку и возвращает потраченное."""
    if body.get("what") not in KINDS:
        raise UserError("Такой отметки нет.")
    return undone(app, {"id": f"{body['what']}:{known_person(app, body)}"})


# Пример планеты -----------------------------------------------------------------------------------


def demo(app: App, change: Change) -> None:
    today = app.clock().game_day
    names = (
        "Фруктовый пончик",
        "Облачное печенье",
        "Рис с овощами по бабулиному рецепту",
        "Томатный суп с рыбой",
        "Бамбуково-яблочная гранита",
        "Яблочный пирог",
        "Фруктовый салат",
    )
    keys = (app.catalog.by_name(name) for name in names)
    simple = (
        key
        for key, item in app.catalog.dishes.items()
        if item["dish"]["group_key"] == "simple" and (item["dish"]["chef"] or 9) <= 3
    )
    for key in (*keys, *simple):
        if key in app.catalog.dishes:
            change.put("recipe", key, {"known": True})
    change.merge("settings", "app", chef_level=MEAL_CHEF)
    yesterday = today - timedelta(days=1)
    for day, card_id, title in (
        (today, "talk:neighbor.1010", "Поговорить с Юньго"),
        (yesterday, "dinner:neighbor.1013", "Ужин с Мсафири"),
    ):
        change.put("done", f"{day.isoformat()}|{card_id}", entry(card_id, title, {}))
    change.put("day", f"{today.isoformat()}|ask:neighbor.1018", {"request": "2 Mangoes"})
