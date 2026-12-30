"""Цветы: каталог цветов, цепочки скрещивания, клумбы и дневные дела с ними."""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import asdict
from datetime import date, timedelta
from functools import lru_cache

from ..app import App
from ..breeding import BARE, BLOCK, GROUND, PATH, SINGLE_SOURCE, Bed, Garden, Pair, Route, Step, arrange, survey
from ..catalog import Catalog
from ..plan import Card, Context, Section, adjust
from ..stock import Stock
from ..store import Change
from ..web import Router, UserError

router = Router("flowers")
MAX_SIDE = 20
GROUPS = (4, 10, 20)


@lru_cache(maxsize=2)
def garden(catalog: Catalog) -> Garden:
    return Garden(catalog)


def low(text: str) -> str:
    return text[:1].lower() + text[1:]


def names(catalog: Catalog, colours: list[str]) -> str:
    return ", ".join(low(catalog.name(colour)) for colour in colours)


def pair_name(catalog: Catalog, pair: Pair) -> str:
    if pair[0] == pair[1]:
        return f"{catalog.name(pair[0])}, два куста"
    return f"{catalog.name(pair[0])} и {low(catalog.name(pair[1]))}"


def bushes(qty: int) -> str:
    tail, teens = qty % 10, qty % 100
    word = "кустов" if 10 < teens < 20 or tail == 0 or tail > 4 else "куст" if tail == 1 else "куста"
    return f"{qty} {word}"


# Кусты ------------------------------------------------------------------------------------


def plants(app: App | Context) -> dict[str, int]:
    """Кусты в саду. Цвета без записи неизвестны, их здесь нет."""
    return {
        key: row.data["plants"]
        for key, row in app.store.all("flower").items()
        if row.data.get("plants") is not None and key in app.catalog.flowers
    }


def can_pair(have: dict[str, int], pair: Pair) -> bool:
    return all(have.get(parent, 0) >= need for parent, need in Counter(pair).items())


class Yard:
    """Сад игрока на один расчёт: кусты, цели, что возможно на посаженных клумбах и какие кусты там заняты."""

    def __init__(self, ctx: Context):
        self.have, self.wanted = plants(ctx), wanted_steps(ctx)
        plots = {key: ctx.store.data("plot", key) for key in plot_ids(ctx)}
        self.beds = {key: bed_of(data) for key, data in plots.items() if data.get("planted")}
        self.views = {key: survey(bed, garden(ctx.catalog)) for key, bed in self.beds.items()}
        # Пара нужна, пока её цвета нет в саду или он входит в цепочку к цели. Остальные кусты можно пересаживать.
        awaited = {step.result for route in self.wanted.values() for step in route.steps}
        self.busy = {
            key: {
                cell
                for cell, results in view.working.items()
                if any(result in awaited or not self.have.get(result) for result in results)
            }
            for key, view in self.views.items()
        }

    def free(self, skip: str | None = None) -> dict[str, int]:
        """Кусты, которые можно пересадить, не разбивая нужную пару. skip: клумба, которую сейчас переделывают."""
        busy = Counter(self.beds[key].cells[cell] for key, cells in self.busy.items() if key != skip for cell in cells)
        return {colour: max(0, qty - busy[colour]) for colour, qty in self.have.items()}

    def plot_for(self, result: str) -> str | None:
        """Самая старая клумба, где уже стоит пара для этого цвета."""
        return next((key for key, view in self.views.items() if result in view.results), None)


def reserve_of(app: App | Context, colour: str) -> int:
    chosen = app.store.data("flower", colour).get("reserve")
    return garden(app.catalog).reserve(colour) if chosen is None else chosen


def set_plants(app: App, change: Change, colour: str, qty: int) -> bool:
    """Записывает число кустов и закрывает достигнутую цель. Возвращает, закрылась ли цель."""
    change.merge("flower", colour, plants=qty)
    closed = [
        key
        for key, row in app.store.all("goal").items()
        if row.data["type"] == "flower" and row.data["id"] == colour and qty >= row.data.get("qty", 1)
    ]
    for key in closed:
        change.delete("goal", key)
    return bool(closed)


def colour_id(app: App, value: object) -> str:
    if value not in app.catalog.flowers:
        raise UserError("Такого цвета нет в справочнике.")
    return str(value)


def whole(value: object, low_limit: int, high: int, message: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not low_limit <= value <= high:
        raise UserError(message)
    return value


def read_group(query: dict) -> int:
    """Сколько кустов сажать одной группой."""
    text = str(query.get("group") or GROUPS[1])
    if text not in map(str, GROUPS):
        raise UserError("Такого размера группы нет.")
    return int(text)


def seed_view(app: App, colour: str) -> dict | None:
    seed, offer = app.catalog.flowers[colour]["seed"], garden(app.catalog).offers.get(colour)
    if not seed:
        return None
    item = app.catalog.brief(seed["id"]) if seed["id"] else None
    return {
        "ru": seed["ru"],
        "item": item,
        "bag": app.day().ctx.counts.get(seed["id"]),
        "offer": asdict(offer) if offer else None,
    }


def islet_view(app: App, colour: str) -> dict:
    """names: островки, где этот цвет видели. kin: где видели только другие цвета вида, если names пуст."""
    book = garden(app.catalog)
    names = book.islets.get(colour, [])
    return {"grade": book.grade(colour), "names": names, "kin": [] if names else book.kin_islets(colour)}


def bush_view(app: App, colour: str) -> dict:
    """Куст в саду отдельно, срезанные цветы в сумке отдельно."""
    data, book, flower = app.store.data("flower", colour), garden(app.catalog), app.catalog.flowers[colour]
    return {
        **app.catalog.brief(colour),
        "tier": flower["tier"],
        "tier_ru": flower["tier_ru"],
        "plants": data.get("plants"),
        "reserve": reserve_of(app, colour),
        "harvests": data.get("harvests", 0),
        "wear": book.wear(colour),
        "cut": app.day().ctx.counts.get(colour),
        "source": book.source(colour),
    }


@router.get("/list")
def listing(app: App, query: dict) -> dict:
    book, yard = garden(app.catalog), Yard(app.day().ctx)
    have, free = yard.have, yard.free()
    ready = {
        result: pair
        for result, pairs in book.pairs.items()
        for pair in pairs
        if can_pair(free, pair) and yard.plot_for(result) is None
    }
    species: dict[str, dict] = {}
    for colour, flower in app.catalog.flowers.items():
        row = species.setdefault(flower["species"], {"id": flower["species"], "ru": flower["species_ru"], "colours": []})
        row["colours"].append({**bush_view(app, colour), "ready": colour in ready})
    for row in species.values():
        row["colours"].sort(key=lambda colour: (colour["tier"], colour["id"]))
        row["have"] = sum(bool(colour["plants"]) for colour in row["colours"])
        row["origin"] = row["colours"][0]["source"]
        row["bred_known"] = any(colour["source"] == "breed" for colour in row["colours"])
    fresh = sorted((result for result in ready if not have.get(result)), key=lambda key: -app.catalog.flowers[key]["tier"])
    return {
        "species": list(species.values()),
        "marked": bool(app.store.all("flower")),
        "have": sum(qty > 0 for qty in have.values()),
        "total": len(app.catalog.flowers),
        "ready": [
            {
                "result": app.catalog.brief(result),
                "a": app.catalog.brief(ready[result][0]),
                "b": app.catalog.brief(ready[result][1]),
                "pair": list(ready[result]),
            }
            for result in fresh
        ],
        "goals": [goal_view(app, goal) for goal in app.day().ctx.goals("flower") if goal["id"] in app.catalog.flowers],
        "plots": [plot_brief(app, key) for key in plot_ids(app)],
    }


def goal_view(app: App, goal: dict) -> dict:
    cards = app.day().sections["flowers"].data["steps"].get(goal["id"], []) if "flowers" in app.day().sections else []
    return {
        "goal": goal["goal"],
        "item": app.catalog.brief(goal["id"]),
        "qty": goal.get("qty", 1),
        "plants": plants(app).get(goal["id"], 0),
        "next": cards[0] if cards else None,
    }


@router.post("/plants")
def save_plants(app: App, body: dict) -> dict:
    """Сколько кустов растёт в саду. null: снова неизвестно."""
    colour, qty = colour_id(app, body.get("id")), body.get("plants")
    with app.store.change(f"Кусты: {app.catalog.name(colour)}") as change:
        if qty is None:
            change.delete("flower", colour)
            return {"change_id": change.id}
        closed = set_plants(app, change, colour, whole(qty, 0, 999, "Кустов может быть от 0 до 999."))
    return {"change_id": change.id, "goal_closed": closed}


@router.post("/reserve")
def save_reserve(app: App, body: dict) -> dict:
    colour = colour_id(app, body.get("id"))
    with app.store.change(f"Запас кустов: {app.catalog.name(colour)}") as change:
        change.merge("flower", colour, reserve=whole(body.get("reserve"), 0, 999, "Запас может быть от 0 до 999."))
    return {"change_id": change.id}


@router.post("/harvest")
def harvest(app: App, body: dict) -> dict:
    """Срезаны цветы: сбор прибавляется к счётчику кустов, цветы попадают в сумку."""
    colour = colour_id(app, body.get("id"))
    qty = whole(body.get("qty"), 1, 999, "Укажите, сколько цветов срезано.")
    with app.store.change(f"Срезано: {app.catalog.name(colour)}", "action") as change:
        count_harvest(app, change, colour)
        adjust(app, change, {}, {colour: qty})
    return {"change_id": change.id}


def count_harvest(app: App, change: Change, colour: str) -> None:
    change.merge(
        "flower",
        colour,
        harvests=app.store.data("flower", colour).get("harvests", 0) + 1,
        harvested=app.clock().game_day.isoformat(),
    )


@router.post("/faded")
def faded(app: App, body: dict) -> dict:
    """Редкий куст снова стал обычным. Остальные срезали столько же раз, поэтому их счётчик остаётся."""
    colour = colour_id(app, body.get("id"))
    data = app.store.data("flower", colour)
    left = max(0, data.get("plants", 0) - 1)
    with app.store.change(f"Цвет пропал: {app.catalog.name(colour)}") as change:
        change.merge("flower", colour, plants=left, harvests=data.get("harvests", 0) if left else 0)
    return {"change_id": change.id}


@router.post("/fresh")
def fresh_bushes(app: App, body: dict) -> dict:
    """Кусты заменены новыми: счётчик сборов начинается заново."""
    colour = colour_id(app, body.get("id"))
    with app.store.change(f"Новые кусты: {app.catalog.name(colour)}") as change:
        change.merge("flower", colour, harvests=0)
    return {"change_id": change.id}


# Цепочка ---------------------------------------------------------------------------------


@router.get("/colour")
def colour_page(app: App, query: dict) -> dict:
    """Один цвет: мои кусты и все известные цепочки к нему."""
    colour, book, group = colour_id(app, query.get("id")), garden(app.catalog), read_group(query)
    yard, source = Yard(app.day().ctx), book.source(colour)
    routes = book.routes(colour, yard.have, group) if source == "breed" else []
    goal = next((goal for goal in app.day().ctx.goals("flower") if goal["id"] == colour), None)
    return {
        "item": bush_view(app, colour),
        "species": app.catalog.flowers[colour]["species_ru"],
        "source": "unknown" if source == "breed" and not routes else source,
        "seed": seed_view(app, colour),
        "islet": islet_view(app, colour),
        "goal": goal["goal"] if goal else None,
        "group": group,
        "routes": [route_view(app, yard, route, routes) for route in routes],
        "children": [app.catalog.brief(child) for child in book.children.get(colour, [])],
    }


def route_view(app: App, yard: Yard, route: Route, routes: list[Route]) -> dict:
    """Цепочка для экрана. Собирать просим только для тех пар, которые ещё не растут на клумбе."""
    book, free, needs = garden(app.catalog), yard.free(), Counter()
    for step in route.steps:
        if yard.plot_for(step.result) is None:
            needs |= Counter(step.needs)
    shop, dig = [], []
    for colour, need in needs.items():
        missing, seed = need - free.get(colour, 0), seed_view(app, colour)
        if missing <= 0 or colour in book.pairs:
            continue
        row = {"colour": app.catalog.brief(colour), "qty": missing, "seed": seed}
        if seed and seed["offer"]:
            buy = max(0, missing - (seed["bag"] or 0))
            shop.append({**row, "buy": buy, "cost": buy * seed["offer"]["price"], "currency": seed["offer"]["currency"]})
        else:
            dig.append({**row, "islet": islet_view(app, colour)})
    chosen = {step.result: step for step in route.steps}
    return {
        "tree": tree(app, route.target, 1, chosen, yard.have),
        "steps": [step_view(app, yard, step) for step in route.steps],
        "shop": shop,
        "dig": dig,
        "generations": route.generations,
        "days": route.generations,
        "bred": len(route.steps),
        "why": reasons(app, route, routes),
    }


def tree(app: App, colour: str, need: int, chosen: dict[str, Step], have: dict[str, int]) -> dict:
    node = {
        "item": app.catalog.brief(colour),
        "need": need,
        "plants": have.get(colour),
        "parents": [],
        "source": garden(app.catalog).source(colour),
    }
    if colour in chosen:
        step = chosen[colour]
        node["single"] = (step.result, *step.pair) in SINGLE_SOURCE
        node["parents"] = [tree(app, parent, step.needs[parent], chosen, have) for parent in dict.fromkeys(step.pair)]
    return node


def step_view(app: App, yard: Yard, step: Step) -> dict:
    plot, have, free = yard.plot_for(step.result), yard.have, yard.free()
    parents = [{**app.catalog.brief(parent), "need": need, "plants": have.get(parent)} for parent, need in step.needs.items()]
    state = "growing" if plot else "ready" if can_pair(free, step.pair) else "busy" if can_pair(have, step.pair) else "wait"
    return {
        "result": {**app.catalog.brief(step.result), "plants": have.get(step.result)},
        "parents": parents,
        "pair": list(step.pair),
        "state": state,
        "plot": plot,
        "generation": step.generation,
        "single": (step.result, *step.pair) in SINGLE_SOURCE,
        "reserve": reserve_of(app, step.result),
    }


def reasons(app: App, route: Route, routes: list[Route]) -> list[str]:
    """Почему эта цепочка и чем отличаются остальные."""
    out, others = [], [other for other in routes if other is not route]
    sources = [garden(app.catalog).source(colour) for colour in route.needs]
    if not others:
        out.append("Других пар для этой цели источники не называют.")
    elif route is routes[0]:
        fewer = min(len(other.steps) for other in others) - len(route.steps)
        out.append(
            f"Скрещиваний меньше, чем в другой цепочке: {len(route.steps)} вместо {len(route.steps) + fewer}."
            if fewer > 0
            else "Самая простая из известных цепочек."
        )
    else:
        out.append(f"Запасной путь: скрещиваний {len(route.steps)}, в первой цепочке {len(routes[0].steps)}.")
    if any((step.result, *step.pair) in SINGLE_SOURCE for step in route.steps):
        out.append("Одну из пар называет только Miracle Parade.")
    if "islet" in sources:
        out.append("Часть основных цветов в магазинах не найдена. Кусты выкапывают на островках.")
    elif "shop" in sources:
        out.append("Все основные цвета продаются семенами у Гленна.")
    have = plants(app)
    owned = [colour for colour, need in route.needs.items() if have.get(colour, 0) >= need]
    if owned:
        out.append(f"Уже растут: {names(app.catalog, owned)}.")
    return out


# Клумбы ------------------------------------------------------------------------------------


def plot_ids(app: App | Context) -> list[str]:
    return [key for key, _ in sorted(app.store.all("plot").items(), key=lambda row: row[1].data.get("created", ""))]


def bed_of(data: dict) -> Bed:
    return Bed(data["rows"], data["cols"], list(data["cells"]))


def read_bed(app: App, body: dict) -> Bed:
    message = f"Участок может быть от 1 до {MAX_SIDE} клеток в каждую сторону."
    rows, cols = (whole(body.get(side), 1, MAX_SIDE, message) for side in ("rows", "cols"))
    cells = body.get("cells")
    if (
        not isinstance(cells, list)
        or len(cells) != rows * cols
        or any(value not in GROUND and value not in app.catalog.flowers for value in cells)
    ):
        raise UserError("Клумба прочиталась не полностью. Откройте её ещё раз.")
    return Bed(rows, cols, cells)


def read_pairs(app: App, body: dict) -> list[Pair]:
    book, pairs = garden(app.catalog), []
    for row in body.get("pairs") or ():
        pair = tuple(row)
        if len(pair) != 2 or frozenset(pair) not in book.results:
            raise UserError("Эта пара не даёт нового цвета.")
        pairs.append(pair)
    return pairs


def report(app: App, bed: Bed) -> dict:
    view, catalog, book = survey(bed, garden(app.catalog)), app.catalog, garden(app.catalog)
    bred_here = {colour for colour in view.counts for pair in book.pairs.get(colour, ()) if view.counts.keys() >= set(pair)}
    grown = [cell for cell in view.lonely if bed.cells[cell] in bred_here]
    return {
        "counts": [{**catalog.brief(colour), "count": qty} for colour, qty in view.counts.most_common()],
        "pairs": view.pairs,
        "active": view.active,
        "sprouts": {str(cell): found for cell, found in view.sprouts.items()},
        "results": [catalog.brief(result) for result in view.results],
        "grown": grown,
        "lonely": [cell for cell in view.lonely if cell not in grown],
        "unreachable": view.unreachable,
    }


def plot_brief(app: App, key: str) -> dict:
    data, today = app.store.data("plot", key), app.clock().game_day
    bed = bed_of(data)
    view = survey(bed, garden(app.catalog))
    planted = data.get("planted")
    return {
        "id": key,
        "name": data["name"],
        "rows": bed.rows,
        "cols": bed.cols,
        "cells": bed.cells,
        "planted": planted,
        "days": (today - date.fromisoformat(planted)).days if planted else None,
        "watered": app.day().ctx.is_done(f"water:{key}"),
        "bushes": view.counts.total(),
        "free": len(view.sprouts),
        "results": [app.catalog.brief(result) for result in view.results],
        "palette": palette(app, bed),
    }


def palette(app: App, bed: Bed) -> dict:
    return {colour: app.catalog.brief(colour) for colour in dict.fromkeys(bed.cells) if colour not in GROUND}


@router.get("/plots")
def plots(app: App, query: dict) -> dict:
    return {"plots": [plot_brief(app, key) for key in plot_ids(app)]}


@router.get("/plot")
def plot(app: App, query: dict) -> dict:
    """Клумба для экрана. Без id: заготовка новой под выбранные пары."""
    key, book, group = query.get("id"), garden(app.catalog), read_group(query)
    if key:
        if app.store.get("plot", key) is None:
            raise UserError("Такой клумбы уже нет.")
        data = {**plot_brief(app, key), "pairs": app.store.data("plot", key)["pairs"]}
    else:
        text = [pair.split("+") for pair in query.get("pairs", "").split(",") if pair]
        pairs = [list(pair) for pair in read_pairs(app, {"pairs": text})]
        data = {
            "id": None,
            "name": free_name(app, pairs),
            "rows": 6,
            "cols": 10,
            "cells": [BARE] * 60,
            "pairs": pairs,
            "planted": None,
        }
        if pairs:
            wanted = [tuple(pair) for pair in pairs]
            data["cells"] = arrange(Bed(6, 10, data["cells"]), wanted, book, book.amounts(wanted, group)).cells
    bed = bed_of(data)
    return {
        **data,
        "group": group,
        "palette": palette(app, bed),
        "report": report(app, bed),
        "options": pair_options(app, key),
        "colours": list(app.catalog.flowers),
    }


def free_name(app: App, pairs: list[list[str]]) -> str:
    base = app.catalog.flowers[pairs[0][0]]["species_ru"] if pairs else "Клумба"
    taken, number = {row.data["name"] for row in app.store.all("plot").values()}, 2
    name = base
    while name in taken:
        name, number = f"{base} {number}", number + 1
    return name


def pair_options(app: App, plot: str | None) -> list[dict]:
    """Все известные пары. Сначала те, для которых уже есть свободные кусты."""
    book, yard, catalog = garden(app.catalog), Yard(app.day().ctx), app.catalog
    free = yard.free(skip=plot)
    rows = [
        {
            "pair": list(pair),
            "a": catalog.brief(pair[0]),
            "b": catalog.brief(pair[1]),
            "result": catalog.brief(result),
            "species": catalog.flowers[result]["species_ru"],
            "single": (result, *pair) in SINGLE_SOURCE,
            "ready": can_pair(free, pair),
            "have": bool(yard.have.get(result)),
        }
        for result, pairs in book.pairs.items()
        for pair in pairs
    ]
    return sorted(rows, key=lambda row: (not row["ready"], row["have"], row["species"]))


@router.post("/plot/arrange")
def arrange_plot(app: App, body: dict) -> dict:
    """Раскладка без сохранения. По умолчанию каждой паре одна группа.

    whole: занять весь участок. own: сажать не больше, чем есть свободных кустов и семян.
    """
    bed, pairs, book = read_bed(app, body), read_pairs(app, body), garden(app.catalog)
    if not pairs:
        raise UserError("Сначала выберите, какой цвет хотите вывести.")
    limits = None if body.get("whole") else book.amounts(pairs, read_group(body))
    if body.get("own"):
        free = Yard(app.day().ctx).free(skip=body.get("id"))
        hand = {parent: free.get(parent, 0) + seeds_of(app, parent) for pair in pairs for parent in pair}
        limits = hand if limits is None else {parent: min(qty, hand[parent]) for parent, qty in limits.items()}
        if not any(can_pair(limits, pair) for pair in pairs):
            raise UserError("Свободных кустов и семян не хватает даже на одну пару.")
    done = arrange(bed, pairs, book, limits)
    if not done.plants():
        raise UserError("Здесь не помещается ни одна пара.")
    view = report(app, done)
    placed = {row["id"] for row in view["results"]}
    left_out = [pair for pair in pairs if book.results[frozenset(pair)] not in placed]
    return {
        "cells": done.cells,
        "report": view,
        "palette": palette(app, done),
        "left_out": [pair_name(app.catalog, pair) for pair in left_out],
    }


def seeds_of(app: App, colour: str) -> int:
    """Семена в сумке без тех, что игрок запретил тратить."""
    seed, stock = (app.catalog.flowers[colour]["seed"] or {}).get("id"), app.day().stock
    return max(0, (stock.have(seed) or 0) - stock.keep(seed)) if seed else 0


@router.post("/plot/check")
def check_plot(app: App, body: dict) -> dict:
    bed = read_bed(app, body)
    return {"report": report(app, bed), "palette": palette(app, bed)}


@router.post("/plot/save")
def save_plot(app: App, body: dict) -> dict:
    """Сохраняет клумбу. plant: отметить, что она уже посажена в игре."""
    bed, pairs = read_bed(app, body), read_pairs(app, body)
    key = body.get("id") or uuid.uuid4().hex[:8]
    old = app.store.data("plot", key)
    if body.get("id") and not old:
        raise UserError("Такой клумбы уже нет.")
    name = str(body.get("name") or "").strip()[:40] or "Клумба"
    if body.get("plant") and not bed.plants():
        raise UserError("На клумбе пока нет цветов.")
    with app.store.change(f"Клумба: {name}") as change:
        change.put(
            "plot",
            key,
            {
                "created": app.clock().now.isoformat(),
                **old,
                "name": name,
                "rows": bed.rows,
                "cols": bed.cols,
                "cells": bed.cells,
                "pairs": [list(pair) for pair in pairs],
            },
        )
        if body.get("plant") or old.get("planted"):
            put_in_ground(app, change, key)
    return {"change_id": change.id, "id": key}


def put_in_ground(app: App, change: Change, key: str) -> None:
    """Клумба посажена. Новые кусты основных цветов выросли из семян, остальные перенесены с других клумб."""
    data = app.store.data("plot", key)
    if not data.get("planted"):
        data = change.merge("plot", key, planted=app.clock().game_day.isoformat())
    for colour in {value for value in data["cells"] if value not in GROUND}:
        added = standing(app)[colour] - plants(app).get(colour, 0)
        if added <= 0:
            continue
        flower, seeds = app.catalog.flowers[colour], None
        if flower["seed"] and flower["seed"]["id"]:
            seeds = app.store.data("stock", flower["seed"]["id"]).get("qty")
        sown = 0 if flower["tier"] > 1 else added if seeds is None else min(added, seeds)
        if sown:
            set_plants(app, change, colour, plants(app).get(colour, 0) + sown)
            if seeds:
                adjust(app, change, {flower["seed"]["id"]: sown}, {})
        move_here(app, change, key, colour)


def standing(app: App) -> Counter:
    """Сколько кустов каждого цвета стоит на посаженных клумбах."""
    return Counter(
        value
        for row in app.store.all("plot").values()
        if row.data.get("planted")
        for value in row.data["cells"]
        if value not in GROUND
    )


def move_here(app: App, change: Change, key: str, colour: str) -> None:
    """На клумбах стоит больше кустов, чем отмечено в саду: лишние пересажены сюда с других клумб.

    Сначала берём кусты, чья пара уже не нужна. Нужную пару разбираем только ради редкого цвета: купить его нельзя.
    Основной цвет проще докупить, поэтому тогда кустов в саду стало больше.
    """
    extra = standing(app)[colour] - plants(app).get(colour, 0)
    if extra <= 0:
        return
    yard, bred = Yard(Context(app)), app.catalog.flowers[colour]["tier"] > 1
    spots = sorted(
        (cell in yard.busy[other], other, cell)
        for other, bed in yard.beds.items()
        if other != key
        for cell, value in enumerate(bed.cells)
        if value == colour
    )
    moved = [(other, cell) for busy, other, cell in spots if bred or not busy][:extra]
    for other, cell in moved:
        yard.beds[other].cells[cell] = BARE
    for other in {other for other, _ in moved}:
        change.merge("plot", other, cells=yard.beds[other].cells)
    if extra > len(moved):
        set_plants(app, change, colour, plants(app).get(colour, 0) + extra - len(moved))


def planted_plot(app: App, body: dict) -> tuple[str, dict]:
    key = str(body.get("id"))
    data = app.store.data("plot", key)
    if not data:
        raise UserError("Такой клумбы уже нет.")
    if not data.get("planted"):
        raise UserError("Сначала отметьте, что клумба посажена.")
    return key, data


@router.post("/plot/water")
def water_plot(app: App, body: dict) -> dict:
    key, _ = planted_plot(app, body)
    return {"change_id": app.complete(f"water:{key}")}


@router.post("/plot/sprout")
def sprout(app: App, body: dict) -> dict:
    """На клумбе вырос новый куст: он становится растением и закрывает цель, если это нужный цвет."""
    key, data = planted_plot(app, body)
    colour, cells = colour_id(app, body.get("colour")), list(data["cells"])
    cell = whole(body.get("cell"), 0, len(cells) - 1, "Такой клетки на клумбе нет.")
    if cells[cell] != BARE:
        raise UserError("Эта клетка уже занята.")
    cells[cell] = colour
    with app.store.change(f"Вырос куст: {app.catalog.name(colour)}", "action") as change:
        change.merge("plot", key, cells=cells)
        closed = set_plants(app, change, colour, plants(app).get(colour, 0) + 1)
    return {"change_id": change.id, "goal_closed": closed}


@router.post("/plot/dig")
def dig(app: App, body: dict) -> dict:
    """Куст выкопан с клумбы и посажен в другом месте. Кустов в саду столько же."""
    key, data = planted_plot(app, body)
    cells = list(data["cells"])
    cell = whole(body.get("cell"), 0, len(cells) - 1, "Такой клетки на клумбе нет.")
    if cells[cell] in GROUND:
        raise UserError("На этой клетке уже нет куста.")
    cells[cell] = BARE
    with app.store.change("Куст выкопан") as change:
        change.merge("plot", key, cells=cells)
    return {"change_id": change.id}


@router.post("/plot/delete")
def delete_plot(app: App, body: dict) -> dict:
    with app.store.change("Клумба убрана") as change:
        change.delete("plot", str(body.get("id")))
    return {"change_id": change.id}


# План дня ------------------------------------------------------------------------------------


def plan(ctx: Context, stock: Stock) -> Section:
    yard, steps, aims = Yard(ctx), {}, {}
    for colour, route in yard.wanted.items():
        for step in next_steps(ctx, route):
            steps[step.result] = step
            aims.setdefault(step.result, []).append(colour)
    free = yard.free()
    # Одно скрещивание бывает нужно двум целям сразу: карточка и кусты для него общие.
    cards = {result: breed_card(ctx, stock, yard, free, step, aims[result]) for result, step in steps.items()}
    nearest = {colour: [cards[result] for result in cards if colour in aims[result] and cards[result]] for colour in yard.wanted}
    for goal in ctx.goals("flower"):
        colour = goal["id"]
        short = goal.get("qty", 1) - yard.have.get(colour, 0)
        if colour in ctx.catalog.flowers and colour not in yard.wanted and short > 0:
            cards[colour] = base_card(ctx, stock, colour, short)
            nearest[colour] = [cards[colour]]
    section = Section([card for card in cards.values() if card] + water_cards(ctx, yard) + harvest_cards(ctx, yard.wanted))
    section.data["steps"] = {
        colour: [{"title": card.title, "route": card.route, "blocked": card.blocked} for card in found]
        for colour, found in nearest.items()
    }
    return section


def wanted_steps(ctx: Context) -> dict[str, Route]:
    """Цели, которые ещё не выросли, и лучшая цепочка к каждой. Цвета без известных пар сюда не попадают."""
    book, have, out = garden(ctx.catalog), plants(ctx), {}
    for goal in ctx.goals("flower"):
        colour = goal["id"]
        if have.get(colour, 0) < goal.get("qty", 1) and colour in book.pairs and (routes := book.routes(colour, have)):
            out[colour] = routes[0]
    return out


def next_steps(ctx: Context, route: Route) -> list[Step]:
    """Скрещивания, которые можно начать, не дожидаясь других."""
    have, pending = plants(ctx), {step.result for step in route.steps}
    return [
        step
        for step in route.steps
        if all(parent not in pending or have.get(parent, 0) >= need for parent, need in Counter(step.pair).items())
    ]


def breed_card(ctx: Context, stock: Stock, yard: Yard, free: dict[str, int], step: Step, aims: list[str]) -> Card | None:
    """Следующее дело для одного скрещивания: посмотреть бутоны, посадить пару или найти родителей."""
    result, least = low(ctx.catalog.name(step.result)), Counter(step.pair)
    later = [aim for aim in aims if aim != step.result]
    items = [{"id": parent, "qty": need, "role": "родитель"} for parent, need in least.items()]
    card = Card(
        id=f"breed:{step.result}",
        module="flowers",
        kind="breed",
        title=f"Вывести: {result}",
        minutes=4,
        value=55,
        why=[f"Цель: {result}."] if step.result in aims else [],
        route=f"/flowers/{step.result}",
        items=[{"id": step.result, "qty": 1, "role": "новый цвет"}, *items],
        facts=["flowers.pair", "flowers.chance"],
    )
    if later:
        card.why.append(f"Шаг к цели: {names(ctx.catalog, later)}.")
    if plot := yard.plot_for(step.result):
        return watch_card(ctx, card, plot, result)
    card.data = {"pair": list(step.pair), "plant": {}, "sown": {}}
    if absent := gather(ctx, stock, free, card, step):
        card.blocked = "Нужны кусты: " + names(ctx.catalog, absent)
        if busy := [colour for colour in absent if yard.have.get(colour, 0) >= least[colour]]:
            card.why.append(f"Уже растут, но заняты в другой паре: {names(ctx.catalog, busy)}.")
        if any(colour not in yard.have for colour in absent):
            card.why.append("Есть ли они в саду, неизвестно. Если растут, отметьте их в каталоге цветов.")
        return card
    for parent, qty in card.data["plant"].items():
        free[parent] = free.get(parent, 0) + card.data["sown"].get(parent, 0) - qty
    card.why.append(f"Посадите бок о бок и оставьте рядом голую землю: {low(pair_name(ctx.catalog, step.pair))}.")
    if card.spend:
        card.why.append("Семена уже в сумке.")
    return card


def base_card(ctx: Context, stock: Stock, colour: str, short: int) -> Card:
    """Цель без скрещивания: посадить семена, найти куст или признать, что способ неизвестен."""
    name, seed = low(ctx.catalog.name(colour)), (ctx.catalog.flowers[colour]["seed"] or {}).get("id")
    card = Card(
        id=f"breed:{colour}",
        module="flowers",
        kind="plant",
        title=f"Посадить: {name}",
        minutes=2,
        value=45,
        why=[f"Цель: {name}."],
        route=f"/flowers/{colour}",
        items=[{"id": colour, "qty": short, "role": "посадить"}],
        facts=["flowers.seeds"],
        data={"sow": colour},
    )
    if garden(ctx.catalog).source(colour) in ("unknown", "breed"):
        card.blocked = "Как получить этот цвет, пока неизвестно"
        return card
    if got := stock.claim(seed, short, "flowers", card.title) if seed else 0:
        card.spend[seed] = got
        card.why.append("Семена уже в сумке.")
    else:
        card.blocked = "Нужны семена" if colour in garden(ctx.catalog).offers else "Нужен куст с островка"
    if short > got:
        card.needs.append(need_row(ctx, colour, short - got, card.title))
    return card


def watch_card(ctx: Context, card: Card, plot: str, result: str) -> Card | None:
    """Пара уже на клумбе. В день посадки смотреть ещё нечего."""
    data = ctx.store.data("plot", plot)
    if data["planted"] == ctx.clock.game_day.isoformat():
        return None
    card.kind, card.title, card.route = "check", f"Посмотреть новые бутоны: {result}", f"/flowers/plots/{plot}"
    card.minutes, card.value, card.daily, card.until = 1, 62, True, ctx.clock.next_reset.isoformat()
    card.why += [
        f"Пара растёт на клумбе «{data['name']}», новый куст появляется с началом дня.",
        "Это случайность: пара может ждать несколько дней.",
    ]
    card.facts = ["flowers.timing", "flowers.chance"]
    return card


def gather(ctx: Context, stock: Stock, free: dict[str, int], card: Card, step: Step) -> list[str]:
    """Закрывает родителей свободными кустами и семенами из сумки, остальное просит достать. Возвращает, без кого пары нет."""
    absent = []
    for parent, least in Counter(step.pair).items():
        need, seed = step.needs[parent], (ctx.catalog.flowers[parent]["seed"] or {}).get("id")
        grown = min(need, free.get(parent, 0))
        got = stock.claim(seed, need - grown, "flowers", f"Посадить: {low(ctx.catalog.name(parent))}") if seed else 0
        if got:
            card.spend[seed] = card.data["sown"][parent] = got
        if need > grown + got and parent not in garden(ctx.catalog).pairs:
            card.needs.append(need_row(ctx, parent, need - grown - got, card.title))
        card.data["plant"][parent] = grown + got
        if grown + got < least:
            absent.append(parent)
    return absent


def need_row(ctx: Context, colour: str, qty: int, why: str) -> dict:
    """Семена, если их продают, иначе куст с островка."""
    book, flower = garden(ctx.catalog), ctx.catalog.flowers[colour]
    if colour in book.offers and flower["seed"]["id"]:
        return {"id": flower["seed"]["id"], "qty": qty, "why": why}
    grade = book.grade(colour)
    place = f"выкопать на островке{f' ({grade})' if grade else ''}"
    return {"group": f"Куст: {low(ctx.catalog.name(colour))}", "fits": [colour], "qty": qty, "why": f"{why}, {place}"}


def water_cards(ctx: Context, yard: Yard) -> list[Card]:
    cards = []
    for key, view in yard.views.items():
        name, count, results = ctx.store.data("plot", key)["name"], view.counts.total(), view.results
        why = (
            [f"На клумбе {bushes(count)}. Пары поливают каждый день.", f"Здесь может вырасти: {names(ctx.catalog, results)}."]
            if results
            else [f"На клумбе {bushes(count)}, пары с местом для нового цвета нет.", "Нужен ли тогда полив, источники спорят."]
        )
        cards.append(
            Card(
                id=f"water:{key}",
                module="flowers",
                kind="water",
                title=f"Полить клумбу «{name}»",
                why=why,
                minutes=round(1 + count * 0.05, 1),
                value=60 if results else 30,
                daily=True,
                route=f"/flowers/plots/{key}",
                until=ctx.clock.next_reset.isoformat(),
                facts=["flowers.watering", "flowers.wither"],
                items=[{"id": result, "qty": 1, "role": "новый цвет"} for result in results[:4]],
            )
        )
    return cards


def harvest_cards(ctx: Context, wanted: dict[str, Route]) -> list[Card]:
    """Редкие цветы на продажу сверх запаса. Рядом с опасным числом сборов совет меняется на предупреждение."""
    book, cards, today = garden(ctx.catalog), [], ctx.clock.game_day.isoformat()
    parents = sum((Counter(step.pair) for route in wanted.values() for step in route.steps), Counter())
    for colour, qty in plants(ctx).items():
        wear, data = book.wear(colour), ctx.store.data("flower", colour)
        if wear is None or qty <= 0 or ctx.catalog.flowers[colour]["tier"] < 3:
            continue
        keep, cuts, name = max(reserve_of(ctx, colour), parents[colour]), data.get("harvests", 0), ctx.catalog.name(colour)
        spare, price = qty - keep, ctx.catalog.items[colour].get("sell") or 0
        card = Card(
            id=f"harvest:{colour}",
            module="flowers",
            kind="harvest",
            title=f"Срезать: {low(name)}",
            minutes=2,
            value=min(45, 10 + max(spare, 0) * price / 24),
            route=f"/flowers/{colour}",
            gain={colour: spare},
            items=[{"id": colour, "qty": max(spare, 1), "role": "срезать"}],
            data={"harvest": colour},
            why=[
                f"Цветок продаётся по {price}. Можно срезать: {bushes(spare)}.",
                f"Не трогайте {bushes(keep)}: из них цвет разводят заново.",
            ],
            facts=["flowers.reversion", "flowers.reversion-count"],
        )
        if cuts >= wear - 1:
            card.blocked, card.gain = f"Кусты уже срезаны {cuts} раз", {}
            card.title = f"Не срезать больше: {low(name)}"
            card.why = [
                f"Игроки теряли такой цвет примерно после {wear} сборов.",
                "Разведите новые кусты, потом срезайте старые.",
            ]
        elif spare <= 0 or data.get("harvested") == today:
            continue
        elif cuts:
            card.why += [
                f"Сборов уже {cuts}, игроки теряли цвет примерно после {wear}.",
                "Через сколько дней куст зацветёт снова, источники не пишут.",
            ]
        cards.append(card)
    return cards


def complete(app: App, change: Change, card: Card, extra: dict) -> None:
    if colour := card.data.get("harvest"):
        count_harvest(app, change, colour)
    elif card.data.get("pair"):
        plant_from_card(app, change, card.data)
    elif colour := card.data.get("sow"):
        set_plants(app, change, colour, plants(app).get(colour, 0) + sum(card.spend.values()))


def plant_from_card(app: App, change: Change, data: dict) -> None:
    """Пара посажена прямо из плана дня: клумба появляется сама, чтобы было что поливать и где отмечать новые кусты."""
    pair, clock, key = tuple(data["pair"]), app.clock(), uuid.uuid4().hex[:8]
    for parent, qty in data["sown"].items():
        set_plants(app, change, parent, plants(app).get(parent, 0) + qty)
    cols = max(4, -(-sum(data["plant"].values()) // 2) + 2)
    bed = arrange(Bed(4, cols, [BARE] * (4 * cols)), [pair], garden(app.catalog), data["plant"])
    change.put(
        "plot",
        key,
        {
            "name": free_name(app, [list(pair)]),
            "rows": bed.rows,
            "cols": bed.cols,
            "cells": bed.cells,
            "pairs": [list(pair)],
            "planted": clock.game_day.isoformat(),
            "created": clock.now.isoformat(),
        },
    )
    for parent in set(pair):
        move_here(app, change, key, parent)


DEMO_PLANTS = {  # цвет: (кусты, сборы)
    "Белая лилия": (5, 0),
    "Жёлтая лилия": (5, 0),
    "Бирюзовая лилия": (6, 0),
    "Солнечная лилия": (3, 2),
    "Сумеречно-пурпурная лилия": (1, 0),
    "Белая маргаритка": (4, 0),
    "Жёлтая маргаритка": (4, 0),
    "Фиалка": (3, 0),
    "Розовая фиалка": (3, 0),
    "Синяя чайная роза": (2, 0),
    "Красный подсолнух": (2, 0),
    "Сумеречно-огненная протея": (4, 3),
}


def demo(app: App, change: Change) -> None:
    """Сад на середине пути: две посаженные клумбы и две цели."""
    book, today = garden(app.catalog), app.clock().game_day
    for name, (qty, harvests) in DEMO_PLANTS.items():
        change.put("flower", app.catalog.by_name(name), {"plants": qty, "reserve": None, "harvests": harvests})
    white, yellow, teal, golden = (app.catalog.by_name(name) for name in list(DEMO_PLANTS)[:4])
    cells = [BLOCK] * 3 + [BARE] * 57
    for row in range(6):
        cells[row * 10 + 5] = PATH
    lilies = [(white, yellow), (teal, teal)]
    bed = arrange(Bed(6, 10, cells), lilies, book, {white: 5, yellow: 5, teal: 6})
    bed.cells[next(cell for cell, found in survey(bed, book).sprouts.items() if golden in found and cell % 10 > 5)] = golden
    violets = [(app.catalog.by_name("Фиалка"), app.catalog.by_name("Розовая фиалка"))]
    small = arrange(Bed(4, 6, [BARE] * 24), violets, book, dict.fromkeys(violets[0], 3))
    for number, (name, plot, pairs, age) in enumerate((("Лилии у пруда", bed, lilies, 4), ("Фиалки у дома", small, violets, 1))):
        change.put(
            "plot",
            f"demo{number}",
            {
                "name": name,
                "rows": plot.rows,
                "cols": plot.cols,
                "cells": plot.cells,
                "pairs": [list(pair) for pair in pairs],
                "planted": (today - timedelta(days=age)).isoformat(),
                "created": str(number),
            },
        )
    change.put(
        "done",
        f"{today.isoformat()}|water:demo1",
        {"module": "flowers", "kind": "water", "title": "Полить клумбу «Фиалки у дома»", "person": None, "spend": {}, "gain": {}},
    )
    for number, name in enumerate(("Бархатно-чёрная лилия", "Аметистовая маргаритка")):
        change.put("goal", f"demoflower{number}", {"type": "flower", "id": app.catalog.by_name(name), "qty": 1})
