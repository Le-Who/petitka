"""Кухня и рынок: что приготовить, чем заменить продукт, чего не хватает и что выгодно продать."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from itertools import count
from typing import TYPE_CHECKING

import httpx

from .. import words
from ..catalog import Catalog
from ..cooking import (
    GRADES,
    MAX_PORTIONS,
    Order,
    Prices,
    arrange,
    base_slots,
    coins,
    cost,
    cover,
    grade,
    ingredients,
    meal_effects,
    portions,
    slots_for,
    special_reason,
    tiers,
    times,
)
from ..plan import Card, Context, Day, Section, adjust
from ..stock import Stock
from ..store import utc_now
from ..web import Router, UserError
from .market import MARKET, api_server
from .neighbors import fans
from .today import where

if TYPE_CHECKING:
    from ..app import App
    from ..store import Change

router = Router("kitchen")
MARKET_LIMIT = 50  # сколько штук одной культуры берёт рынок, см. farm.market-limit
SPARE = 4  # столько каждого продукта не идёт в блюда на продажу
RESERVE = {"crop": 10, "critter": 1, "dish": 2}  # столько каждого вида остаётся на кухню и подарки сверх обещанного
FOR_SALE = "На продажу"
WORTH_A_TRIP = 60  # ради меньшей суммы карточка не нужна
COOK_TO_SELL = (3, 12, 15)  # порций не меньше, не больше и выгода не меньше
CANDIDATES = 12  # столько самых прибыльных с виду блюд считается подробно


# План ------------------------------------------------------------------------------------------------------


def plan(ctx: Context, stock: Stock) -> Section:
    orders = [order_of(ctx, goal) for goal in ctx.goals("dish") if goal["id"] in ctx.catalog.dishes]
    arrange(ctx.catalog, orders, stock)
    prices = Prices(ctx)
    return Section([order_card(ctx, order, prices) for order in orders], {"orders": {order.recipe: order for order in orders}})


def order_of(ctx: Context, goal: dict) -> Order:
    recipe = goal["id"]
    return Order(
        goal["goal"], recipe, ctx.catalog.name(recipe), goal["qty"], slots_for(ctx.catalog, recipe, picks_of(ctx, recipe))
    )


def picks_of(ctx: Context, recipe: str) -> dict[str, str]:
    return ctx.store.data("recipe", recipe).get("picks") or {}


def skill_of(ctx: Context, recipe: str) -> int | None:
    return ctx.store.data("recipe", recipe).get("skill")


def card_id(ctx: Context, key: str) -> str:
    """Повтор того же дела за сутки получает свободный номер, иначе новая карточка сразу окажется отмеченной."""
    return next(name for turn in count(1) if (name := key if turn == 1 else f"{key}:{turn}") not in ctx.done)


def order_card(ctx: Context, order: Order, prices: Prices) -> Card:
    qty = order.ready or order.qty
    why = [f"Вы хотели приготовить: {servings(order.qty)}"]
    if order.ready:
        why.append("Все продукты есть" if order.ready == order.qty else f"Продуктов хватает на {order.ready} из {order.qty}")
        why.append(f"Цена готового: примерно {coins(prices.deal(order.use, skill_of(ctx, order.recipe))['price'])}")
    return Card(
        card_id(ctx, f"cook:{order.recipe}"),
        "kitchen",
        "cook",
        f"Приготовить {helping(order.name, qty)}",
        why,
        minutes=1 + 0.5 * qty,
        value=52,
        route=f"#/kitchen/{order.recipe}",
        items=[{"id": item, "qty": amount, "role": "ingredient"} for item, amount in order.use.items()],
        spend=dict(order.use),
        gain={order.recipe: order.ready} if order.ready else {},
        needs=[need_of(order, slot) for slot in order.lack if slot["fits"]],
        blocked=None if order.ready else blocked_text(order),
        facts=["cooking.ingredient-price"] if order.ready else [],
        data={"goal": order.goal, "recipe": order.recipe, "portions": order.ready},
    )


def need_of(order: Order, slot: dict) -> dict:
    row = {"qty": slot["missing"], "why": f"Для блюда «{order.name}»"}
    return row | ({"id": slot["fits"][0]} if len(slot["fits"]) == 1 else {"group": slot["label"], "fits": slot["fits"]})


def blocked_text(order: Order) -> str:
    if not order.slots:
        return "Это блюдо не готовят по рецепту, оно выпадает случайно"
    if any(slot["open"] and not slot["pick"] for slot in order.slots):
        return "Выберите продукты сами: точного списка для этого блюда нет"
    return "Не хватает: " + ", ".join(dict.fromkeys(slot["label"].casefold() for slot in order.lack))


def complete(app: App, change: Change, card: Card, extra: dict) -> None:
    if card.data.get("goal"):
        cooked(app, change, card.data["recipe"], card.data["portions"])


def cooked(app: App, change: Change, recipe: str, qty: int) -> None:
    """Уменьшает желание приготовить и забывает ручной выбор продуктов: он был на один раз."""
    for key, row in app.store.all("goal").items():
        if row.data["type"] == "dish" and row.data["id"] == recipe:
            if row.data["qty"] > qty:  # время прежнее: по нему блюда стоят в списке, и первое остаётся первым
                change.put("goal", key, {**row.data, "qty": row.data["qty"] - qty}, observed_at=row.observed_at)
            else:
                change.delete("goal", key)
    if app.store.data("recipe", recipe).get("picks"):
        change.merge("recipe", recipe, picks={})


def helping(name: str, qty: int) -> str:
    return f"«{name}»" + (f" × {qty}" if qty > 1 else "")


def deed(ctx: Context, key: str, title: str, spend: dict[str, int], gain: dict[str, int]) -> Card:
    """Готовка или продажа на экране кухни: такая же карточка, как в плане, только игрок выбирает её сам."""
    kind = key.partition(":")[0]
    return Card(card_id(ctx, key), "kitchen", kind, title, [], 0, 0, "#/kitchen", spend=dict(spend), gain=gain)


def record(ctx: Context, change: Change, card: Card) -> None:
    """Списывает и добавляет предметы и ставит отметку в «Сделано сегодня». Снять её можно там же."""
    mark = {"module": card.module, "kind": card.kind, "title": card.title, "person": None, "spend": card.spend, "gain": card.gain}
    change.put("done", f"{ctx.clock.game_day.isoformat()}|{card.id}", {**mark, "at": utc_now(), "change": change.id})
    adjust(ctx.app, change, card.spend, card.gain)


def check_seen(body: dict, card: Card) -> None:
    """Списать нужно ровно то, что игрок видел: запасы могли смениться, пока страница была открыта."""
    if body.get("seen") not in (None, card.stamp):
        raise UserError("Запасы уже изменились. Посмотрите на обновлённый список продуктов.")


def cook_deed(ctx: Context, recipe: str, qty: int, spend: Counter) -> Card:
    return deed(ctx, f"cook:{recipe}", f"Приготовить {helping(ctx.catalog.name(recipe), qty)}", spend, {recipe: qty})


def list_deed(ctx: Context, orders: list[Order]) -> Card:
    """Всё из списка готовки, на что хватает продуктов, одним делом."""
    ready = [order for order in orders if order.ready]
    title = "Приготовить " + ", ".join(helping(order.name, order.ready) for order in ready)
    return deed(ctx, "cook:list", title, sum((order.use for order in ready), Counter()), {row.recipe: row.ready for row in ready})


# Излишки -----------------------------------------------------------------------------------------------------


def goal_needs(ctx: Context) -> Counter:
    """Сколько каждого предмета отложить для целей. Блюдо из списка готовки не продаётся совсем: его хочется ещё."""
    needs = Counter({goal["id"]: ctx.counts.get(goal["id"], 0) for goal in ctx.goals("dish")})
    for kind in ("item", "critter", "crop", "flower"):
        for goal in ctx.goals(kind):
            needs[goal["id"]] += goal["qty"]
    return needs


def sellable(ctx: Context, item: str) -> bool:
    """Сомнительное количество и редкие сорта урожая не продаются ни сами, ни в блюде."""
    entry = ctx.catalog.items[item]
    return ctx.store.get("stock", item).confidence >= 0.8 and not ("crop" in entry and grade(entry) > 1)


def surplus(ctx: Context, stock: Stock) -> Section:
    prices, needs, before = Prices(ctx), goal_needs(ctx), len(stock.claims)
    cards = cook_to_sell(ctx, stock, prices, needs)
    selling, hold = [], []
    for item in stock.free_counts():
        if row := spare_row(ctx, stock, prices, item, needs[item]):
            (hold if row["place"] == "wait" else selling).append(row)
    selling.sort(key=lambda row: -row["sum"])
    for place, title, facts in (
        ("market", "Продать урожай на Дневном рынке", ["time.market-prices", "farm.market-limit", "farm.fresh-harvest"]),
        ("glenn", "Продать лишнее Гленну", ["selling.channels"]),
    ):
        rows = [row for row in selling if row["place"] == place]
        total = sum(row["sum"] for row in rows)
        if total < WORTH_A_TRIP:
            continue
        for row in rows:
            stock.claim(row["id"], row["qty"], "kitchen", FOR_SALE)
        fresh = ["Полную цену рынок даёт только за урожай этой недели"] if place == "market" else []
        cards.append(
            Card(
                card_id(ctx, f"sell:{place}"),
                "kitchen",
                "sell",
                title,
                [f"Выйдет примерно {coins((total, total))}", *dict.fromkeys(sale_reason(ctx, row) for row in rows), *fresh],
                minutes=2,
                value=min(60, 18 + total / 25),
                route="#/kitchen/market",
                items=[{"id": row["id"], "qty": row["qty"], "role": "sell"} for row in rows],
                spend={row["id"]: row["qty"] for row in rows},
                facts=facts,
                until=ctx.clock.next_market.isoformat() if place == "market" else None,
            )
        )
    if asked := [row for row in hold if row["ask"]]:
        names = ", ".join(ctx.catalog.name(row["id"]).casefold() for row in asked)
        cards.append(
            Card(
                f"sell:price:{ctx.clock.next_market:%H}",  # отмеченное напомнит о себе, только когда цены сменятся
                "kitchen",
                "check",
                "Посмотреть цены Дневного рынка",
                [f"Рынок сейчас покупает то, чего у вас с запасом: {names}", "Цена бывает от половины до двойной обычной"],
                minutes=1,
                value=26,
                route="#/kitchen/market",
                facts=["farm.market-range"],
                data={"ask": True},
                items=[{"id": row["id"], "qty": row["qty"], "role": "check"} for row in asked],
            )
        )
    promised = Counter()
    for claim in stock.claims[before:]:
        promised[claim.item] += claim.qty
    return Section(cards, {"selling": promised, "sell": selling, "hold": hold})


def spare_row(ctx: Context, stock: Stock, prices: Prices, item: str, needed: int) -> dict | None:
    """Сколько этого предмета лишнее и куда его деть. needed: сколько отложено для целей."""
    entry = ctx.catalog.items[item]
    kind = "dish" if "dish" in entry else "crop" if "crop" in entry else entry["kind"]
    if kind not in RESERVE or not sellable(ctx, item):
        return None
    keep = RESERVE[kind]
    qty = stock.free(item) - keep - needed
    if qty <= 0:
        return None
    row = {"id": item, "qty": qty, "ask": False, "keep": keep}
    if kind == "dish":
        if (price := prices.made(item, skill_of(ctx, item))) is None:
            return None
        each = price[0]
        return row | {"place": "glenn", "each": each, "sum": each * qty, "why": "Блюд больше, чем нужно: по 2 каждого остаётся"}
    base = prices.base(item)
    if item not in prices.wanted:
        why = f"Урожая с запасом: по {keep} каждого остаётся" if kind == "crop" else "Лишний улов: для коллекции и кухни остаётся"
        return row | {"place": "glenn", "each": base, "sum": base * qty, "why": why}
    if item not in prices.typed:
        return row | {"place": "wait", "each": None, "sum": 0, "ask": True, "why": "Цена рынка пока неизвестна"}
    sold = sum(mark.data["spend"].get(item, 0) for mark in ctx.done.values() if mark.data["kind"] == "sell")
    each, qty = prices.typed[item], min(qty, MARKET_LIMIT - sold)
    if qty <= 0:
        return None
    row |= {"qty": qty, "each": each, "sum": each * qty}
    if each < base:
        return row | {"place": "wait", "why": f"Рынок даёт {each}, обычно {base}. Лучше подождать"}
    return row | {"place": "market", "why": f"Рынок платит {each}, обычно {base}"}


def sale_reason(ctx: Context, row: dict) -> str:
    return f"{ctx.catalog.name(row['id'])}: {row['why'][0].lower()}{row['why'][1:]}" if row["place"] == "market" else row["why"]


def cook_to_sell(ctx: Context, stock: Stock, prices: Prices, needs: Counter) -> list[Card]:
    """Одно блюдо, которое точно дороже своих продуктов, если их с запасом. Мастерство должно быть известно."""
    least, most, gain = COOK_TO_SELL
    counts = {
        item: left
        for item, qty in stock.free_counts().items()
        if item in ingredients(ctx.catalog) and (left := qty - SPARE - needs[item]) > 0 and sellable(ctx, item)
    }
    wanted = {goal["id"] for goal in ctx.goals("dish")}
    likely = []
    for recipe, row in ctx.store.all("recipe").items():
        skill = row.data.get("skill") or 1
        if skill > 1 and recipe in ctx.catalog.dishes and recipe not in wanted:
            slots = slots_for(ctx.catalog, recipe, {})
            cheapest = [next((fit for fit in slot["fits"] if fit in counts), None) for slot in slots]
            if slots and all(cheapest):
                likely.append((prices.bonus(skill)[0] * sum(map(prices.base, cheapest)), recipe, slots, skill))
    offers = []
    for _, recipe, slots, skill in sorted(likely, key=lambda row: -row[0])[:CANDIDATES]:
        if (qty := portions(ctx.catalog, slots, counts, most)) >= least:
            use = cover(ctx.catalog, times(slots, qty), counts).items
            deal = prices.deal(use, skill)
            if deal["profit"][0] >= gain:
                offers.append((deal["profit"][0], recipe, qty, use, deal))
    if not offers:
        return []
    _, recipe, qty, use, deal = max(offers, key=lambda offer: offer[:2])
    name = ctx.catalog.name(recipe)
    for item, amount in use.items():
        stock.claim(item, amount, "kitchen", f"{FOR_SALE}: «{name}»")
    return [
        Card(
            card_id(ctx, f"cook:{recipe}"),
            "kitchen",
            "cook",
            f"Приготовить на продажу «{name}» × {qty}",
            [
                f"За блюда выйдет примерно {coins(deal['price'])}, за продукты по отдельности {coins(deal['raw'])}",
                "Продукты лежат с запасом",
            ],
            minutes=1 + 0.5 * qty,
            value=30,
            route=f"#/kitchen/{recipe}",
            items=[{"id": item, "qty": amount, "role": "ingredient"} for item, amount in use.items()],
            spend=dict(use),
            gain={recipe: qty},
            facts=["cooking.proficiency", "cooking.ingredient-price"],
        )
    ]


def servings(qty: int) -> str:
    return words.count(qty, "порция", "порции", "порций")


# Что доступно кухне --------------------------------------------------------------------------------------------


class Pantry:
    """Свободные продукты глазами кухни: отложенное для этого же блюда и на продажу можно взять."""

    def __init__(self, day: Day):
        data = day.sections["kitchen"].data
        self.ctx, self.stock, self.orders = day.ctx, day.stock, data["orders"]
        self.spare = Counter(day.stock.free_counts()) + data.get("selling", Counter())

    def counts(self, recipe: str) -> Counter:
        order = self.orders.get(recipe)
        return self.spare + order.claimed if order else self.spare


def knows(ctx: Context, recipe: str) -> bool | None:
    """Знаком ли рецепт. None: игрок ещё ничего не отмечал, и по уровню готовки не понять."""
    marked = ctx.store.all("recipe")
    if recipe in marked and marked[recipe].data.get("known"):
        return True
    level, chef = ctx.settings["chef_level"], ctx.catalog.dishes[recipe]["dish"]["chef"]
    if any(row.data.get("known") for row in marked.values()) or (level and chef and chef > level):
        return False
    return None


def residents(ctx: Context) -> set[str]:
    return {key for key, row in ctx.store.all("neighbor").items() if row.data.get("home")}


# Маршруты: чтение ------------------------------------------------------------------------------------------------


@router.get("/dishes")
def dishes(app: App, query: dict) -> dict:
    day = app.day()
    ctx, pantry, prices, home = day.ctx, Pantry(day), Prices(day.ctx), residents(day.ctx)
    rows = [dish_row(pantry, prices, home, recipe) for recipe in app.catalog.dishes]
    return {
        "rows": rows,
        "marked": sum(row["known"] is True for row in rows),
        "chef_level": ctx.settings["chef_level"],
        "residents": len(home),
        "stocked": bool(ctx.counts),
        "wanted": len(pantry.orders),
    }


def dish_row(pantry: Pantry, prices: Prices, home: set[str], recipe: str) -> dict:
    ctx, catalog = pantry.ctx, pantry.ctx.catalog
    dish, counts = catalog.dishes[recipe]["dish"], pantry.counts(recipe)
    slots, skill, known = slots_for(catalog, recipe, picks_of(ctx, recipe)), skill_of(ctx, recipe), knows(ctx, recipe)
    found, qty = cover(catalog, slots, counts), portions(catalog, slots, counts)
    profit = prices.deal(found.items, skill)["profit"] if found.ok else prices.usual_profit(recipe, skill)
    order = pantry.orders.get(recipe)
    return {
        **catalog.brief(recipe),
        "type": dish["type"],
        "group": dish["group"],
        "chef": dish["chef"],
        "cookware": dish["cookware"],
        "strength": dish["strength"],
        "price": prices.made(recipe, skill),
        "known": known,
        "skill": skill,
        "portions": qty,
        "missing": sum(bool(slot["missing"]) for slot in found.slots),
        "covered": found.ok,
        "profit": profit,
        "open": any(slot["open"] for slot in slots),
        "random": not slots,
        "slots": [slot_brief(ctx, slot) for slot in found.slots],
        "have": ctx.counts.get(recipe),
        "effect": next((effect["eat"] for effect in dish["effects"] if effect["eat"]), None),
        "complex": any(slot["grade"] for slot in slots) or bool(catalog.used_in.get(recipe)),
        "fans": [{**catalog.neighbor_brief(person), "mood": mood} for person, mood in fans(catalog)[recipe] if person in home],
        "wanted": order.qty if order else 0,
    }


def slot_brief(ctx: Context, slot: dict) -> dict:
    shown = next(iter(slot["use"]), None) or next(iter(slot["fits"]), None)
    return {"label": slot["label"], "item": ctx.catalog.brief(shown) if shown else None, "state": slot_state(ctx, slot)}


def slot_state(ctx: Context, slot: dict) -> str:
    """ok: есть, open: выбирает игрок, unknown: про такие продукты ничего не записано, short: записано, что не хватает."""
    if not slot["missing"]:
        return "ok"
    if slot["open"] and not slot["pick"]:
        return "open"
    return "short" if any(fit in ctx.counts for fit in slot["fits"]) else "unknown"


@router.get("/dish")
def dish_card(app: App, query: dict) -> dict:
    recipe = dish_id(app, query.get("id"))
    day = app.day()
    ctx, pantry, prices, catalog = day.ctx, Pantry(day), Prices(day.ctx), app.catalog
    item, dish, counts = catalog.items[recipe], catalog.items[recipe]["dish"], pantry.counts(recipe)
    slots, skill, order, home = (
        slots_for(catalog, recipe, picks_of(ctx, recipe)),
        skill_of(ctx, recipe),
        pantry.orders.get(recipe),
        residents(ctx),
    )
    most = portions(catalog, slots, counts)
    qty = clamp(query.get("portions"), order.qty if order else 1)
    found = cover(catalog, times(slots, qty), counts)
    known_unknown = [slot["pick"] for slot in found.slots if slot["missing"] and slot["pick"] and slot["pick"] not in ctx.counts]
    teacher = dish.get("teacher")
    return {
        "item": catalog.brief(recipe),
        "desc": item.get("desc"),
        "link": catalog.link(recipe),
        "have": ctx.counts.get(recipe),
        "promised": busy_reason(day.stock, recipe) if ctx.counts.get(recipe, 0) > pantry.spare[recipe] else None,
        **{key: dish[key] for key in ("type", "group", "cookware", "chef", "strength")},
        "price": prices.made(recipe, skill),
        "known": knows(ctx, recipe),
        "skill": skill,
        "tiers": tiers(catalog),
        "portions": qty,
        "most": most,
        "wanted": {"goal": order.goal, "qty": order.qty} if order else None,
        "random": not dish["slots"],
        "slots": [slot_view(app, pantry, slot, counts) for slot in found.slots],
        "deal": prices.deal(found.items, skill) if found.ok else None,
        "seen": cook_deed(ctx, recipe, qty, found.items).stamp,
        "can_cook": bool(slots) and all(not slot["missing"] or slot["pick"] in known_unknown for slot in found.slots),
        "unknown_picks": [catalog.name(pick) for pick in known_unknown],
        "effects": [{**effect, **meal_effects(catalog).get(effect["eat"] or effect["gift"], {})} for effect in dish["effects"]],
        "fans": [
            {**catalog.neighbor_brief(person), "mood": mood, "home": person in home} for person, mood in fans(catalog)[recipe]
        ],
        "teacher": catalog.neighbor_brief(teacher) if teacher else None,
        "teacher_bond": ctx.store.data("neighbor", teacher).get("bond") if teacher else None,
        "markets": sorted(
            {catalog.name(key) for slot in found.slots for key in slot["use"] if key in prices.wanted and key not in prices.typed}
        ),
        "picked": any(slot["pick"] for slot in slots),
        "chef_level": ctx.settings["chef_level"],
    }


def slot_view(app: App, pantry: Pantry, slot: dict, counts: Counter) -> dict:
    ctx, catalog = pantry.ctx, app.catalog
    options = [option_view(pantry, slot, fit, counts[fit]) for fit in slot["all"]]
    rank = {"free": 0, "special": 1, "busy": 2, "none": 3, "unknown": 3}
    options.sort(key=lambda row: (rank[row["state"]], cost(catalog, row["id"])))
    return {
        "index": slot["index"],
        "label": slot["label"],
        "grade": GRADES.get((slot["grade"] or 2) - 1) if slot["grade"] else None,
        "qty": slot["qty"],
        "missing": slot["missing"],
        "state": slot_state(ctx, slot),
        "pick": slot["pick"],
        "open": slot["open"],
        "exact": slot["exact"],
        "count": slot["count"],
        "use": [{"item": catalog.brief(key), "qty": qty} for key, qty in slot["use"].items()],
        "options": options,
        "sources": sources(app, slot) if slot["missing"] and not (slot["open"] and not slot["pick"]) else [],
        "saved": [row for row in options if row["state"] in ("special", "busy")][:4] if slot["missing"] else [],
    }


def option_view(pantry: Pantry, slot: dict, key: str, free: int) -> dict:
    """Один подходящий продукт: сколько свободно и почему приложение само его не предлагает."""
    ctx, item = pantry.ctx, pantry.ctx.catalog.items[key]
    have, note = ctx.counts.get(key), None
    if have is None:
        state = "unknown"
    elif free > 0:
        reason = None if slot["grade"] or slot["open"] else special_reason(item)
        state, note = ("special", reason) if reason else ("free", None)
    elif have == 0:
        state = "none"
    else:
        state, note = "busy", busy_reason(pantry.stock, key)
    return {**ctx.catalog.brief(key), "state": state, "note": note, "free": free, "have": have}


def busy_reason(stock: Stock, key: str) -> str:
    claims = [claim["why"] for claim in stock.reserved([key]).get(key, ()) if not claim["why"].startswith(FOR_SALE)]
    if claims:
        return f"Уже нужно: {claims[0]}"
    return "Вы просили не тратить"


def sources(app: App, slot: dict) -> list[dict]:
    """Где взять недостающее: сначала то, что продаётся или встречается повсюду, и только то, что есть в этом сезоне."""
    catalog, season = app.catalog, app.day().ctx.clock.season

    def effort(key: str) -> tuple:
        item = catalog.items[key]
        return (
            "Магазин" not in (item.get("how") or ""),
            item.get("distribution", "Все области") != "Все области",
            grade(item),
            item.get("sell") or 0,
        )

    # Невзрачный урожай тоже подходит, но выращивать его нарочно незачем.
    good = [key for key in slot["fits"] if catalog.items[key].get("crop", {}).get("grade") != "stunted"]
    seasonal = [key for key in good if not season or season in (catalog.items[key].get("seasons") or [season])]
    rows = []
    for key in sorted(seasonal or good, key=effort)[:3]:
        item = catalog.items[key]
        seeds = catalog.by_name(item["grown_from"]) if item.get("grown_from") else None
        rows.append(
            {
                "item": catalog.brief(key),
                "where": where(app, key),
                "how": item.get("how_to_grow"),
                "zone": item.get("zone"),
                "seeds": {**catalog.brief(seeds), "have": app.day().ctx.counts.get(seeds)} if seeds else None,
            }
        )
    return rows


@router.get("/session")
def session(app: App, query: dict) -> dict:
    """Список готовки: все желанные блюда делят один запас."""
    day = app.day()
    ctx, catalog, prices, orders = day.ctx, app.catalog, Prices(day.ctx), list(Pantry(day).orders.values())
    spend = sum((order.use for order in orders), Counter())
    buy: dict[tuple, dict] = {}
    for order in orders:
        for slot in order.lack:
            key = tuple(slot["fits"]) or (slot["label"],)
            row = buy.setdefault(
                key,
                {
                    "label": slot["label"],
                    "qty": 0,
                    "state": slot_state(ctx, slot),
                    "dishes": [],
                    "sources": sources(app, slot)[:2] if slot["fits"] else [],
                },
            )
            row["qty"] += slot["missing"]
            row["dishes"].append(order.name)
    cards = {
        card.data.get("goal"): {"id": card.id, "seen": card.stamp}
        for card in day.sections["kitchen"].cards
        if card.kind == "cook"
    }
    return {
        "orders": [
            {
                "goal": order.goal,
                "item": catalog.brief(order.recipe),
                "qty": order.qty,
                "ready": order.ready,
                "card": cards.get(order.goal),
                "cookware": catalog.dishes[order.recipe]["dish"]["cookware"],
                "blocked": None if order.ready else blocked_text(order),
                "use": [{"item": catalog.brief(key), "qty": qty} for key, qty in order.use.items()],
                "lack": [{"label": slot["label"], "qty": slot["missing"], "state": slot_state(ctx, slot)} for slot in order.lack],
            }
            for order in orders
        ],
        "spend": [{"item": catalog.brief(key), "qty": qty, "left": ctx.counts[key] - qty} for key, qty in spend.most_common()],
        "buy": list(buy.values()),
        "ready": sum(order.ready for order in orders),
        "seen": list_deed(ctx, orders).stamp,
        "deal": total_deal(ctx, prices, orders) if spend else None,
    }


def total_deal(ctx: Context, prices: Prices, orders: list[Order]) -> dict:
    deals = [prices.deal(order.use, skill_of(ctx, order.recipe)) for order in orders if order.ready]
    return {key: [sum(deal[key][side] for deal in deals) for side in (0, 1)] for key in ("raw", "price", "profit")}


@router.get("/market")
def market(app: App, query: dict) -> dict:
    day = app.day()
    ctx, catalog, prices, data = day.ctx, app.catalog, Prices(day.ctx), day.sections["kitchen"].data
    reports = live_reports(ctx)
    crops = [
        {
            "item": catalog.brief(key),
            **row,
            "price": prices.typed.get(key),
            "have": ctx.counts.get(key),
            "free": day.stock.free(key) + data["selling"][key],
            "report": (reports or {}).get("crops", {}).get(key),
        }
        for key, row in prices.wanted.items()
    ]
    cards = {
        card.id.split(":")[1]: {"id": card.id, "seen": card.stamp}
        for card in day.sections["kitchen"].cards
        if card.kind == "sell"
    }
    view = [{**row, "item": catalog.brief(row["id"])} for row in data["sell"]]
    return {
        "crops": crops,
        "next": ctx.clock.next_market.isoformat(),
        "sell": view,
        "stocked": bool(ctx.counts),
        "cards": cards,
        "hold": [{**row, "item": catalog.brief(row["id"])} for row in data["hold"] if not row["ask"]],
        "reports": {key: reports[key] for key in ("at", "planets", "until")} if reports else None,
    }


def live_reports(ctx: Context) -> dict | None:
    data = ctx.store.data("day", f"{ctx.clock.game_day.isoformat()}|market")
    fresh = data and data["server"] == ctx.clock.server and datetime.fromisoformat(data["until"]) > ctx.clock.now
    return data if fresh else None


# Маршруты: правки ------------------------------------------------------------------------------------------------


def dish_id(app: App, value: object) -> str:
    if value not in app.catalog.dishes:
        raise UserError("Такого блюда нет в справочнике.")
    return str(value)


def clamp(value: object, default: int) -> int:
    return max(1, min(MAX_PORTIONS, int(value) if str(value or "").isdecimal() else default))


@router.post("/known")
def set_known(app: App, body: dict) -> dict:
    recipe = dish_id(app, body.get("id"))
    with app.store.change(f"Рецепт: {app.catalog.name(recipe)}") as change:
        if body.get("on"):
            change.merge("recipe", recipe, known=True)
        else:
            change.delete("recipe", recipe)
    return {"change_id": change.id}


@router.post("/known-level")
def known_level(app: App, body: dict) -> dict:
    """Отмечает все блюда, которые открываются до этого уровня готовки."""
    level = body.get("level")
    if not isinstance(level, int) or not 1 <= level <= 10:
        raise UserError("Уровень готовки бывает от 1 до 10.")
    with app.store.change(f"Рецепты до уровня {level}") as change:
        for recipe, item in app.catalog.dishes.items():
            if item["dish"]["chef"] and item["dish"]["chef"] <= level:
                change.merge("recipe", recipe, known=True)
        change.merge("settings", "app", chef_level=level)
    return {"change_id": change.id}


@router.post("/skill")
def set_skill(app: App, body: dict) -> dict:
    recipe, level = dish_id(app, body.get("id")), body.get("level")
    if level is not None and level not in {row["level"] for row in tiers(app.catalog)}:
        raise UserError("Такой ступени мастерства нет.")
    with app.store.change(f"Мастерство: {app.catalog.name(recipe)}") as change:
        change.merge("recipe", recipe, known=True, skill=level)
    return {"change_id": change.id}


@router.post("/pick")
def set_pick(app: App, body: dict) -> dict:
    """Свой выбор продукта для слота. item null: подобрать за игрока, slot null: сбросить все слоты."""
    recipe, slot, item = dish_id(app, body.get("id")), body.get("slot"), body.get("item")
    slots = base_slots(app.catalog)[recipe]
    if slot is not None and not (isinstance(slot, int) and 0 <= slot < len(slots)):
        raise UserError("Такого продукта в рецепте нет.")
    if item is not None and (slot is None or item not in slots[slot]["all"]):
        raise UserError("Этот продукт сюда не подходит.")
    picks = {} if slot is None else {key: pick for key, pick in picks_of(app.day().ctx, recipe).items() if key != str(slot)}
    if item is not None:
        picks[str(slot)] = item
    with app.store.change(f"Продукты: {app.catalog.name(recipe)}") as change:
        change.merge("recipe", recipe, picks=picks)
    return {"change_id": change.id}


@router.post("/cook")
def cook(app: App, body: dict) -> dict:
    """Списывает продукты и добавляет блюдо. Продукт, выбранный вручную без известного количества, не списывается."""
    recipe, qty = dish_id(app, body.get("id")), clamp(body.get("portions"), 1)
    day = app.day()
    slots = times(slots_for(app.catalog, recipe, picks_of(day.ctx, recipe)), qty)
    found = cover(app.catalog, slots, Pantry(day).counts(recipe))
    lack = [
        slot["label"].casefold()
        for slot in found.slots
        if slot["missing"] and (not slot["pick"] or slot["pick"] in day.ctx.counts)
    ]
    if lack or not slots:
        raise UserError(
            "Не хватает: " + ", ".join(dict.fromkeys(lack)) + "." if lack else "Это блюдо нельзя приготовить по рецепту."
        )
    card = cook_deed(day.ctx, recipe, qty, found.items)
    check_seen(body, card)
    with app.store.change(f"Готовка: {app.catalog.name(recipe)} × {qty}", "action") as change:
        record(day.ctx, change, card)
        cooked(app, change, recipe, qty)
        change.merge("recipe", recipe, known=True)
    return {"change_id": change.id}


@router.post("/cook-all")
def cook_all(app: App, body: dict) -> dict:
    """Всё из списка готовки, на что хватает продуктов."""
    day = app.day()
    orders = [order for order in Pantry(day).orders.values() if order.ready]
    if not orders:
        raise UserError("Пока не хватает продуктов ни на одно блюдо.")
    card = list_deed(day.ctx, orders)
    check_seen(body, card)
    with app.store.change(f"Готовка по списку: {servings(sum(order.ready for order in orders))}", "action") as change:
        record(day.ctx, change, card)
        for order in orders:
            cooked(app, change, order.recipe, order.ready)
    return {"change_id": change.id}


@router.post("/sell")
def sell(app: App, body: dict) -> dict:
    key, qty, ctx = str(body.get("id")), body.get("qty"), app.day().ctx
    have = ctx.counts.get(key)
    if have is None:
        raise UserError("Петитка не знает, сколько этого в сумке. Сначала укажите количество.")
    if type(qty) is not int or not 1 <= qty <= have:
        raise UserError(f"В сумке записано {have}.")
    name = app.catalog.name(key)
    with app.store.change(f"Продано: {name} × {qty}", "action") as change:
        record(ctx, change, deed(ctx, f"sell:{key}", f"Продать {helping(name, qty)}", {key: qty}, {}))
    return {"change_id": change.id}


@router.post("/price")
def set_price(app: App, body: dict) -> dict:
    """Цена, которую игрок видит на рынке. Действует до следующего обновления рынка."""
    key, price, ctx = str(body.get("id")), body.get("price"), app.day().ctx
    if app.catalog.item(key) is None:
        raise UserError("Такого предмета нет в справочнике.")
    if price is not None and not (isinstance(price, int) and 0 <= price <= 99999):
        raise UserError("Цена должна быть от 0 до 99 999.")
    row = Prices(ctx).wanted.get(key)
    if price is not None and row and not row["min"] <= price <= row["max"]:
        raise UserError(f"{app.catalog.name(key)} на рынке стоит от {row['min']} до {row['max']}. Проверьте число.")
    with app.store.change(f"Цена: {app.catalog.name(key)}") as change:
        if price is None:
            change.delete("price", key)
        else:
            change.put("price", key, {"price": price, "until": ctx.clock.next_market.isoformat()})
    return {"change_id": change.id}


@router.post("/reports", waits=True)
def load_reports(app: App, body: dict) -> dict:
    """Цены с доски Miracle Parade. Это сообщения других игроков об их планетах, а не цена у вас дома."""
    ctx = app.day().ctx
    try:
        params = {"server": api_server(ctx.clock.server), "shopLimit": 0, "langs": "rus,eng"}
        answer = httpx.get(f"{MARKET}/board", params=params, headers={"User-Agent": "game-companion/1.0"}, timeout=12)
        answer.raise_for_status()
        report = read_board(answer.json(), app.catalog, ctx.clock.server)
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
        raise UserError("Доска с ценами сейчас не отвечает. Попробуйте позже.") from error
    with app.store.change("Цены других игроков", "import") as change:
        change.put("day", f"{ctx.clock.game_day.isoformat()}|market", report)
    return {"crops": len(report["crops"])}


def read_board(board: dict, catalog: Catalog, server: str) -> dict:
    crops = {}
    for row in board["crops"]:
        key, offers = row["entity"]["id"], [offer for offer in row["offers"] if isinstance(offer.get("price"), int)]
        if key in catalog.items and offers:
            best = max(offers, key=lambda offer: (offer["price"], offer["savedAt"]))
            crops[key] = {"price": best["price"], "code": best["starCode"], "at": best["savedAt"], "until": best["until"]}
    return {"server": server, "at": board["now"], "until": board["cropsUntil"], "planets": board["planets"], "crops": crops}


# Пример планеты ----------------------------------------------------------------------------------------------------


def demo(app: App, change: Change) -> None:
    catalog, clock = app.catalog, app.clock()
    for recipe, item in catalog.dishes.items():
        if item["dish"]["chef"] and item["dish"]["chef"] <= 4:
            change.put("recipe", recipe, {"known": True})
    for name, skill in {"Томатный суп с рыбой": 3, "Рыбная солянка": 2, "Жареные овощи": 2, "Каша по-деревенски": 1}.items():
        if key := catalog.by_name(name):
            change.put("recipe", key, {"known": True, "skill": skill})
    for name, qty in {"Сардина": 11, "Анчоус": 9, "Чеснок": 3, "Молоко": 2, "Яйцо": 3}.items():
        if key := catalog.by_name(name):
            change.put("stock", key, {"qty": qty})
    change.put("goal", "demo-soup", {"type": "dish", "id": catalog.by_name("Томатный суп с лобстером"), "qty": 1})
    change.put("price", catalog.by_name("Рис"), {"price": 21, "until": clock.next_market.isoformat()})
