"""Расчёты кухни: какие продукты подходят, сколько выйдет порций, чего не хватает и что выгоднее продать."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from math import floor

from .catalog import Catalog, fold
from .plan import Context
from .stock import Cover, Stock, allocate

Span = tuple[int, int]  # от и до. Одинаковые числа значат, что цена известна точно

MAX_PORTIONS = 30
GRADES = {2: "Редкое", 3: "Особое"}
# У свободных слотов («Веганское блюдо / Мясное блюдо») точного списка нет. По наблюдениям игроков, это любые
# овощи, рыба и морепродукты. Приложение даёт выбрать их вручную, но само не подставляет.
VEGETABLE = {"vegetables", "mushroom", "bamboo-shoot"}
MEAT = {
    "meat",
    "milk",
    "egg",
    "freshwater-fish",
    "saltwater-fish",
    "seafood",
    "crab",
    "shrimp",
    "lobster",
    "shellfish",
    "sea-urchin",
}


def grade(item: dict) -> int:
    """Сорт продукта на кухне: 1 обычный, 2 редкий, 3 особый."""
    return item.get("cook_grade") or (item.get("rarity") if item["kind"] == "critter" else None) or 1


def special_reason(item: dict) -> str | None:
    """Почему продукт жалко класть в блюдо, которому хватит обычного."""
    if grade(item) == 1:
        return None
    if "crop" in item:
        return {
            "strange": "Удивительный сорт",
            "plump": "Наливной сорт",
            "dreamcrown": "Сказочный сорт",
            "radiant": "Королевский сорт",
        }[item["crop"]["grade"]]
    return "Редкий цветок" if item["kind"] == "forage" else "Редкий улов"


def _open_fits(catalog: Catalog, slot: dict) -> list[str]:
    classes = (VEGETABLE if "Vegetable" in slot["label_en"] else set()) | (MEAT if "Meat" in slot["label_en"] else set())
    level = (slot["grade"] or 2) - 1
    return [
        key
        for key, item in catalog.items.items()
        if classes & set(item.get("counts") or ()) and (slot["grade"] is None or grade(item) == level)
    ]


def cost(catalog: Catalog, key: str) -> float:
    """Чего стоит потратить продукт. Из равных по цене первым идёт более простой."""
    item = catalog.items[key]
    return (item.get("sell") or 0) + 0.01 * grade(item)


@lru_cache(maxsize=2)
def base_slots(catalog: Catalog) -> dict[str, list[dict]]:
    """Слоты всех блюд. fits: что можно предложить без спроса, all: всё, что подходит по правилам."""
    book = {}
    for key, dish in catalog.dishes.items():
        book[key] = rows = []
        for index, slot in enumerate(dish["dish"]["slots"]):
            is_open = not slot["fits"]
            every = _open_fits(catalog, slot) if is_open else slot["fits"]
            plain = [] if is_open else [fit for fit in every if slot["grade"] or grade(catalog.items[fit]) == 1]
            plain.sort(key=lambda fit: cost(catalog, fit))
            rows.append(
                {
                    "index": index,
                    "label": slot["label"],
                    "grade": slot["grade"],
                    "qty": slot["qty"],
                    "fits": plain,
                    "all": every,
                    "open": is_open,
                    "exact": slot["exact"],
                    "count": slot["count"],
                    "pick": None,
                }
            )
    return book


def slots_for(catalog: Catalog, recipe: str, picks: dict[str, str]) -> list[dict]:
    """Слоты блюда с учётом того, что игрок выбрал сам."""
    return [
        {**slot, "fits": [picks[key]], "pick": picks[key]} if (key := str(slot["index"])) in picks else slot
        for slot in base_slots(catalog)[recipe]
    ]


@lru_cache(maxsize=2)
def ingredients(catalog: Catalog) -> frozenset[str]:
    return frozenset(fit for slots in base_slots(catalog).values() for slot in slots for fit in slot["all"])


@lru_cache(maxsize=2)
def fans(catalog: Catalog) -> dict[str, list[tuple[str, str]]]:
    """Блюдо → [(сосед, loved или liked)]."""
    book: dict[str, list[tuple[str, str]]] = {key: [] for key in catalog.dishes}
    for person in catalog.neighbors.values():
        if person["role"] != "neighbor":
            continue
        for key, dish in catalog.dishes.items():
            tags = set(dish.get("tags") or ())
            if key in person["loved"]:
                book[key].append((person["id"], "loved"))
            elif key in person["disliked"] or tags & set(person.get("disliked_tags") or ()):
                continue
            elif key in person["liked"] or tags & set(person.get("liked_tags") or ()):
                book[key].append((person["id"], "liked"))
    return book


@lru_cache(maxsize=2)
def tiers(catalog: Catalog) -> list[dict]:
    """Ступени мастерства блюда: на сколько процентов оно дороже."""
    return [
        {"level": row["level"], "name": row["name"]["ru"], "from": row["from"], "bonus": int(row["price"]), "fail": row["fail"]}
        for row in catalog.table("cooking", "proficiency")
    ]


@lru_cache(maxsize=2)
def meal_effects(catalog: Catalog) -> dict[str, dict]:
    return {
        row["effect"]["ru"]: {"what": row["what"]["ru"], "length": (row.get("length") or {}).get("ru")}
        for row in catalog.table("cooking", "meal-effects")
    }


# Деньги ----------------------------------------------------------------------------------------------------


class Prices:
    """Сколько дадут за предмет сейчас. Цена рынка действует только до его следующего обновления."""

    def __init__(self, ctx: Context):
        self.catalog = ctx.catalog
        now = ctx.clock.now
        self.typed = {
            key: row.data["price"]
            for key, row in ctx.store.all("price").items()
            if datetime.fromisoformat(row.data["until"]) > now
        }
        self.wanted = wanted_crops(ctx)
        self.bonuses = {row["level"]: row["bonus"] for row in tiers(ctx.catalog)}

    def base(self, item: str) -> int:
        return self.catalog.items[item].get("sell") or 0

    def raw(self, item: str) -> Span:
        """Цена самого продукта: введённая игроком, вилка рынка или обычная цена Гленна."""
        if item in self.typed:
            return self.typed[item], self.typed[item]
        if row := self.wanted.get(item):
            return row["min"], row["max"]
        return self.base(item), self.base(item)

    def bonus(self, skill: int | None) -> Span:
        """Прибавка за мастерство в процентах. Мастерство неизвестно: от самой малой до самой большой."""
        return (self.bonuses[skill],) * 2 if skill else (min(self.bonuses.values()), max(self.bonuses.values()))

    def dish(self, base: Span, skill: int | None) -> Span:
        low, high = self.bonus(skill)
        return floor(base[0] * (100 + low) / 100 + 1e-9), floor(base[1] * (100 + high) / 100 + 1e-9)

    def deal(self, items: Counter, skill: int | None) -> dict:
        """Блюдо против продажи тех же продуктов по отдельности."""
        base = sum(self.base(item) * qty for item, qty in items.items())
        raw = tuple(sum(self.raw(item)[side] * qty for item, qty in items.items()) for side in (0, 1))
        price = self.dish((base, base), skill)
        return {"raw": raw, "price": price, "profit": (price[0] - raw[1], price[1] - raw[0])}

    def made(self, recipe: str, skill: int | None) -> Span | None:
        """Цена готового блюда из сумки. Из чего его сварили, уже не узнать, поэтому только вилка справочника."""
        dish = self.catalog.dishes[recipe]["dish"]
        return (
            None if None in (dish["low"], dish["high"]) else self.dish((dish["low"], dish["high"]), skill if dish["slots"] else 1)
        )

    def usual_profit(self, recipe: str, skill: int | None) -> Span | None:
        """Прибавка за мастерство на обычных продуктах, когда своих для расчёта не хватает."""
        dish, (low, high) = self.catalog.dishes[recipe]["dish"], self.bonus(skill)
        return None if None in (dish["low"], dish["high"]) else (dish["low"] * low // 100, dish["high"] * high // 100)


def plural(n: int, one: str, few: str, many: str) -> str:
    a, b = n % 100, n % 10
    return f"{n} {many if 10 < a < 20 else one if b == 1 else few if 1 < b < 5 else many}"


def coins(span: Span) -> str:
    """Сумма словами: «87 монеток», «от 52 до 62 монеток»."""
    if span[0] == span[1]:
        return plural(span[0], "монетка", "монетки", "монеток")
    return f"от {span[0]} до {span[1]} монеток"


def wanted_crops(ctx: Context) -> dict[str, dict]:
    """Культуры, которые Дневной рынок покупает на этой неделе. Список один для всех только при sure."""
    wall = ctx.clock.local.replace(tzinfo=None)
    rows = {fold(row["crop"][0]["name"]["en"]): row for row in ctx.catalog.table("greenmarket-crops", "crops")}
    out: dict[str, dict] = {}
    for week in ctx.catalog.table("calendar").get("market") or ():
        if not datetime.fromisoformat(week["start"]) <= wall <= datetime.fromisoformat(week["end"]):
            continue
        for group in week["groups"]:
            for crop in group["crops"]:
                row = rows[fold(crop["en"])]
                out[row["crop"][0]["ref"]] = {
                    "min": row["min"],
                    "max": row["max"],
                    "base": row["base"],
                    "sure": group["value"] == 100,
                    "until": week["end"],
                }
    return out


# Порции ----------------------------------------------------------------------------------------------------


def cover(catalog: Catalog, slots: list[dict], counts: dict[str, int]) -> Cover:
    """Закрывает слоты самыми простыми продуктами.

    Всего нужно N штук, поэтому каждому слоту хватает самых дешёвых продуктов общим числом N: любой более дорогой
    всегда можно заменить свободным из них. Отсечение не меняет ответ, но сильно ускоряет расчёт.
    """
    total = sum(slot["qty"] for slot in slots)
    found = allocate(
        [{**slot, "fits": _cheapest(slot["fits"], counts, total)} for slot in slots], counts, lambda key: cost(catalog, key)
    )
    found.slots = [{**row, "fits": slot["fits"]} for row, slot in zip(found.slots, slots, strict=True)]
    return found


def _cheapest(fits: list[str], counts: dict[str, int], total: int) -> list[str]:
    kept, amount = [], 0
    for fit in fits:
        if (have := counts.get(fit, 0)) > 0:
            kept.append(fit)
            amount += have
            if amount >= total:
                break
    return kept


def portions(catalog: Catalog, slots: list[dict], counts: dict[str, int], limit: int = MAX_PORTIONS) -> int:
    """Сколько порций выйдет из этих количеств."""
    if not slots:
        return 0
    low, high = 0, min([limit, *(sum(counts.get(fit, 0) for fit in slot["fits"]) // slot["qty"] for slot in slots)])
    while low < high:
        middle = (low + high + 1) // 2
        if cover(catalog, times(slots, middle), counts).ok:
            low = middle
        else:
            high = middle - 1
    return low


def times(slots: list[dict], qty: int) -> list[dict]:
    return [{**slot, "qty": slot["qty"] * qty} for slot in slots]


@dataclass
class Order:
    """Желанное блюдо в общем списке готовки."""

    goal: str
    recipe: str
    name: str
    qty: int
    slots: list[dict]
    ready: int = 0
    use: Counter = field(default_factory=Counter)  # продукты на готовые порции
    held: Counter = field(default_factory=Counter)  # продукты, отложенные для порций, которым чего-то не хватает
    filled: list[dict] = field(default_factory=list)  # чем закрыты слоты готовых порций
    lack: list[dict] = field(default_factory=list)  # слоты, которые нечем закрыть

    @property
    def claimed(self) -> Counter:
        return self.use + self.held


def arrange(catalog: Catalog, orders: list[Order], stock: Stock) -> None:
    """Делит общий запас между блюдами. Кто раньше в списке, тот первый, но продукты подбираются на все блюда сразу.

    Если первому блюду подходит и помидор, и капуста, а второму только помидор, первое получит капусту.
    """
    accepted: list[tuple[Order, list[dict]]] = []
    counts = stock.free_counts()

    def fits(order: Order, qty: int) -> bool:
        return cover(catalog, [slot for _, slots in accepted for slot in slots] + times(order.slots, qty), counts).ok

    for order in orders:
        high = portions(catalog, order.slots, counts, order.qty)
        low = high if high and fits(order, high) else 0  # чаще всего хватает сразу на всё
        high = high if low else max(0, high - 1)
        while low < high:
            middle = (low + high + 1) // 2
            low, high = (middle, high) if fits(order, middle) else (low, middle - 1)
        order.ready = low
        if low:
            accepted.append((order, times(order.slots, low)))
    joint = cover(catalog, [slot for _, slots in accepted for slot in slots], counts)
    start = 0
    for order, slots in accepted:
        order.filled = joint.slots[start : start + len(slots)]
        order.use = sum((Counter(slot["use"]) for slot in order.filled), Counter())
        start += len(slots)
        claim(stock, order, order.use)
    for order in orders:
        if rest := order.qty - order.ready:
            partial = cover(catalog, times(order.slots, rest), stock.free_counts())
            order.held, order.lack = partial.items, [slot for slot in partial.slots if slot["missing"]]
            claim(stock, order, order.held)


def claim(stock: Stock, order: Order, items: Counter) -> None:
    for item, qty in items.items():
        stock.claim(item, qty, "kitchen", f"Блюдо «{order.name}»")
