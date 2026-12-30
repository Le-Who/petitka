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
    return {key: row.data["plants"] for key, row in app.store.all("flower").items()
            if row.data.get("plants") is not None and key in app.catalog.flowers}


def can_pair(have: dict[str, int], pair: Pair) -> bool:
    return all(have.get(parent, 0) >= need for parent, need in Counter(pair).items())


def reserve_of(app: App | Context, colour: str) -> int:
    chosen = app.store.data("flower", colour).get("reserve")
    return garden(app.catalog).reserve(colour) if chosen is None else chosen


def set_plants(app: App, change: Change, colour: str, qty: int) -> bool:
    """Записывает число кустов и закрывает достигнутую цель. Возвращает, закрылась ли цель."""
    change.merge("flower", colour, plants=qty)
    closed = [key for key, row in app.store.all("goal").items()
              if row.data["type"] == "flower" and row.data["id"] == colour and qty >= row.data.get("qty", 1)]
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


def seed_view(app: App, colour: str) -> dict | None:
    seed, offer = app.catalog.flowers[colour]["seed"], garden(app.catalog).offers.get(colour)
    if not seed:
        return None
    item = app.catalog.brief(seed["id"]) if seed["id"] else None
    return {"ru": seed["ru"], "item": item, "bag": app.day().ctx.counts.get(seed["id"]),
            "offer": asdict(offer) if offer else None}


def islet_view(app: App, colour: str) -> dict:
    book = garden(app.catalog)
    return {"grade": book.grade(colour), "names": book.islets.get(colour, [])}


def bush_view(app: App, colour: str) -> dict:
    """Куст в саду отдельно, срезанные цветы в сумке отдельно."""
    data, book, flower = app.store.data("flower", colour), garden(app.catalog), app.catalog.flowers[colour]
    return {**app.catalog.brief(colour), "tier": flower["tier"], "tier_ru": flower["tier_ru"], "plants": data.get("plants"),
            "reserve": reserve_of(app, colour), "harvests": data.get("harvests", 0), "wear": book.wear(colour),
            "cut": app.day().ctx.counts.get(colour), "source": book.source(colour)}


@router.get("/list")
def listing(app: App, query: dict) -> dict:
    book, have = garden(app.catalog), plants(app)
    ready = {result: pair for result, pairs in book.pairs.items() for pair in pairs if can_pair(have, pair)}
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
    return {"species": list(species.values()), "marked": bool(app.store.all("flower")),
            "have": sum(qty > 0 for qty in have.values()), "total": len(app.catalog.flowers),
            "ready": [{"result": app.catalog.brief(result), "a": app.catalog.brief(ready[result][0]),
                       "b": app.catalog.brief(ready[result][1]), "pair": list(ready[result])} for result in fresh],
            "goals": [goal_view(app, goal) for goal in app.day().ctx.goals("flower") if goal["id"] in app.catalog.flowers],
            "plots": [plot_brief(app, key) for key in plot_ids(app)]}


def goal_view(app: App, goal: dict) -> dict:
    cards = app.day().sections["flowers"].data["steps"].get(goal["id"], []) if "flowers" in app.day().sections else []
    return {"goal": goal["goal"], "item": app.catalog.brief(goal["id"]), "qty": goal.get("qty", 1),
            "plants": plants(app).get(goal["id"], 0), "next": cards[0] if cards else None}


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
    change.merge("flower", colour, harvests=app.store.data("flower", colour).get("harvests", 0) + 1,
                 harvested=app.clock().game_day.isoformat())


@router.post("/faded")
def faded(app: App, body: dict) -> dict:
    """Редкий куст снова стал обычным: его больше нет, счётчик сборов начинается заново."""
    colour = colour_id(app, body.get("id"))
    left = max(0, app.store.data("flower", colour).get("plants", 0) - 1)
    with app.store.change(f"Цвет пропал: {app.catalog.name(colour)}") as change:
        change.merge("flower", colour, plants=left, harvests=0)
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
    colour, book = colour_id(app, query.get("id")), garden(app.catalog)
    group = int(query.get("group") or 10)
    if group not in GROUPS:
        raise UserError("Такого размера группы нет.")
    routes = book.routes(colour, plants(app), group) if colour in book.pairs else []
    goal = next((goal for goal in app.day().ctx.goals("flower") if goal["id"] == colour), None)
    return {"item": bush_view(app, colour), "species": app.catalog.flowers[colour]["species_ru"],
            "source": book.source(colour), "seed": seed_view(app, colour), "islet": islet_view(app, colour),
            "goal": goal["goal"] if goal else None, "group": group,
            "routes": [route_view(app, route, routes) for route in routes],
            "children": [app.catalog.brief(child) for child in book.children.get(colour, [])]}


def route_view(app: App, route: Route, routes: list[Route]) -> dict:
    have = plants(app)
    chosen = {step.result: step for step in route.steps}
    shop, dig = [], []
    for colour, need in route.needs.items():
        if colour in chosen or need <= have.get(colour, 0):
            continue
        missing, seed = need - have.get(colour, 0), seed_view(app, colour)
        row = {"colour": app.catalog.brief(colour), "qty": missing, "seed": seed}
        if seed and seed["offer"]:
            buy = max(0, missing - (seed["bag"] or 0))
            shop.append({**row, "buy": buy, "cost": buy * seed["offer"]["price"], "currency": seed["offer"]["currency"]})
        else:
            dig.append({**row, "islet": islet_view(app, colour)})
    return {"tree": tree(app, route.target, 1, chosen, have), "steps": [step_view(app, step, have) for step in route.steps],
            "shop": shop, "dig": dig, "generations": route.generations, "days": route.generations,
            "bred": len(route.steps), "why": reasons(app, route, routes)}


def tree(app: App, colour: str, need: int, chosen: dict[str, Step], have: dict[str, int]) -> dict:
    node = {"item": app.catalog.brief(colour), "need": need, "plants": have.get(colour), "parents": [],
            "source": garden(app.catalog).source(colour)}
    if colour in chosen:
        step = chosen[colour]
        node["single"] = (step.result, *step.pair) in SINGLE_SOURCE
        node["parents"] = [tree(app, parent, step.needs[parent], chosen, have) for parent in dict.fromkeys(step.pair)]
    return node


def step_view(app: App, step: Step, have: dict[str, int]) -> dict:
    plot = next((key for key, results in growing(app.day().ctx).items() if step.result in results), None)
    parents = [{**app.catalog.brief(parent), "need": need, "plants": have.get(parent)} for parent, need in step.needs.items()]
    ready = can_pair(have, step.pair)
    return {"result": {**app.catalog.brief(step.result), "plants": have.get(step.result)}, "parents": parents,
            "pair": list(step.pair),
            "state": "growing" if plot else "ready" if ready else "wait", "plot": plot, "generation": step.generation,
            "single": (step.result, *step.pair) in SINGLE_SOURCE, "reserve": reserve_of(app, step.result)}


def reasons(app: App, route: Route, routes: list[Route]) -> list[str]:
    """Почему эта цепочка и чем отличаются остальные."""
    out, others = [], [other for other in routes if other is not route]
    sources = [garden(app.catalog).source(colour) for colour in route.needs]
    if not others:
        out.append("Других пар для этой цели источники не называют.")
    elif route is routes[0]:
        fewer = min(len(other.steps) for other in others) - len(route.steps)
        out.append(f"Скрещиваний меньше, чем в другой цепочке: {len(route.steps)} вместо {len(route.steps) + fewer}." if fewer > 0
                   else "Самая простая из известных цепочек.")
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


def plot_ids(app: App) -> list[str]:
    return [key for key, _ in sorted(app.store.all("plot").items(), key=lambda row: row[1].data.get("created", ""))]


def growing(ctx: Context) -> dict[str, list[str]]:
    """Посаженная клумба → какие новые цвета на ней возможны."""
    book = garden(ctx.catalog)
    return {key: survey(bed_of(row.data), book).results for key, row in ctx.store.all("plot").items() if row.data.get("planted")}


def bed_of(data: dict) -> Bed:
    return Bed(data["rows"], data["cols"], list(data["cells"]))


def read_bed(app: App, body: dict) -> Bed:
    message = f"Участок может быть от 1 до {MAX_SIDE} клеток в каждую сторону."
    rows, cols = (whole(body.get(side), 1, MAX_SIDE, message) for side in ("rows", "cols"))
    cells = body.get("cells")
    if not isinstance(cells, list) or len(cells) != rows * cols \
            or any(value not in GROUND and value not in app.catalog.flowers for value in cells):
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
    return {"counts": [{**catalog.brief(colour), "count": qty} for colour, qty in view.counts.most_common()],
            "pairs": view.pairs, "active": view.active, "sprouts": {str(cell): found for cell, found in view.sprouts.items()},
            "results": [catalog.brief(result) for result in view.results], "grown": grown,
            "lonely": [cell for cell in view.lonely if cell not in grown], "unreachable": view.unreachable}


def plot_brief(app: App, key: str) -> dict:
    data, today = app.store.data("plot", key), app.clock().game_day
    bed = bed_of(data)
    view = survey(bed, garden(app.catalog))
    planted = data.get("planted")
    return {"id": key, "name": data["name"], "rows": bed.rows, "cols": bed.cols, "cells": bed.cells, "planted": planted,
            "days": (today - date.fromisoformat(planted)).days if planted else None,
            "watered": data.get("watered") == today.isoformat(), "bushes": view.counts.total(), "free": len(view.sprouts),
            "results": [app.catalog.brief(result) for result in view.results], "palette": palette(app, bed)}


def palette(app: App, bed: Bed) -> dict:
    return {colour: app.catalog.brief(colour) for colour in dict.fromkeys(bed.cells) if colour not in GROUND}


@router.get("/plots")
def plots(app: App, query: dict) -> dict:
    return {"plots": [plot_brief(app, key) for key in plot_ids(app)]}


@router.get("/plot")
def plot(app: App, query: dict) -> dict:
    """Клумба для экрана. Без id: заготовка новой под выбранные пары."""
    key, book = query.get("id"), garden(app.catalog)
    if key:
        if app.store.get("plot", key) is None:
            raise UserError("Такой клумбы уже нет.")
        data = {**plot_brief(app, key), "pairs": app.store.data("plot", key)["pairs"]}
    else:
        text = [pair.split("+") for pair in query.get("pairs", "").split(",") if pair]
        pairs = [list(pair) for pair in read_pairs(app, {"pairs": text})]
        data = {"id": None, "name": free_name(app, pairs), "rows": 6, "cols": 10, "cells": [BARE] * 60, "pairs": pairs,
                "planted": None}
        if pairs:
            data["cells"] = arrange(Bed(6, 10, data["cells"]), [tuple(pair) for pair in pairs], book).cells
    bed = bed_of(data)
    return {**data, "palette": palette(app, bed), "report": report(app, bed), "options": pair_options(app)}


def free_name(app: App, pairs: list[list[str]]) -> str:
    base = app.catalog.flowers[pairs[0][0]]["species_ru"] if pairs else "Клумба"
    taken, number = {row.data["name"] for row in app.store.all("plot").values()}, 2
    name = base
    while name in taken:
        name, number = f"{base} {number}", number + 1
    return name


def pair_options(app: App) -> list[dict]:
    """Все известные пары. Сначала те, для которых уже есть кусты."""
    book, have, catalog = garden(app.catalog), plants(app), app.catalog
    rows = [{"pair": list(pair), "a": catalog.brief(pair[0]), "b": catalog.brief(pair[1]), "result": catalog.brief(result),
             "species": catalog.flowers[result]["species_ru"], "single": (result, *pair) in SINGLE_SOURCE,
             "ready": can_pair(have, pair), "have": bool(have.get(result))}
            for result, pairs in book.pairs.items() for pair in pairs]
    return sorted(rows, key=lambda row: (not row["ready"], row["have"], row["species"]))


@router.post("/plot/arrange")
def arrange_plot(app: App, body: dict) -> dict:
    """Раскладка без сохранения. own: сажать не больше, чем есть кустов и семян."""
    bed, pairs = read_bed(app, body), read_pairs(app, body)
    if not pairs:
        raise UserError("Сначала выберите, какой цвет хотите вывести.")
    limits = None
    if body.get("own"):
        limits = {parent: available(app, parent, body.get("id")) for pair in pairs for parent in pair}
    done = arrange(bed, pairs, garden(app.catalog), limits)
    if not done.plants():
        raise UserError("Здесь не помещается ни одна пара." if limits is None else "Кустов и семян не хватает даже на одну пару.")
    view = report(app, done)
    placed = {row["id"] for row in view["results"]}
    left_out = [pair for pair in pairs if garden(app.catalog).results[frozenset(pair)] not in placed]
    return {"cells": done.cells, "report": view, "palette": palette(app, done),
            "left_out": [pair_name(app.catalog, pair) for pair in left_out]}


def available(app: App, colour: str, plot: str | None) -> int:
    """Семена в сумке и кусты, которые не заняты в парах на других клумбах."""
    seed, busy = app.catalog.flowers[colour]["seed"], 0
    for key, row in app.store.all("plot").items():
        if key != plot and row.data.get("planted"):
            lonely = survey(bed_of(row.data), garden(app.catalog)).lonely
            busy += sum(value == colour and cell not in lonely for cell, value in enumerate(row.data["cells"]))
    return max(0, plants(app).get(colour, 0) - busy) + (app.day().ctx.counts.get(seed["id"], 0) if seed and seed["id"] else 0)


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
        change.put("plot", key, {"created": app.clock().now.isoformat(), **old, "name": name, "rows": bed.rows, "cols": bed.cols,
                                 "cells": bed.cells, "pairs": [list(pair) for pair in pairs]})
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
    return Counter(value for row in app.store.all("plot").values() if row.data.get("planted")
                   for value in row.data["cells"] if value not in GROUND)


def move_here(app: App, change: Change, key: str, colour: str) -> None:
    """Лишние кусты пересажены с других клумб: сначала те, что стояли там без пары. Если их нет, кустов больше, чем отмечено."""
    extra = standing(app)[colour] - plants(app).get(colour, 0)
    for other, row in app.store.all("plot").items():
        if other == key or not row.data.get("planted") or extra <= 0:
            continue
        bed = bed_of(row.data)
        lonely = set(survey(bed, garden(app.catalog)).lonely)
        here = [cell for cell, value in enumerate(bed.cells) if value == colour]
        found = sorted(here, key=lambda cell: cell not in lonely)[:extra]
        for cell in found:
            bed.cells[cell] = BARE
        if found:
            change.merge("plot", other, cells=bed.cells)
            extra -= len(found)
    if extra > 0:
        set_plants(app, change, colour, standing(app)[colour])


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
    beds = growing(ctx)
    section, steps, seen = Section(), {}, set()
    wanted = wanted_steps(ctx)
    for colour, route in wanted.items():
        mine = []
        for step in next_steps(ctx, route):
            card = breed_card(ctx, stock, step, colour, beds)
            if card is None:
                continue
            mine.append({"title": card.title, "route": card.route, "blocked": card.blocked})
            if card.id not in seen:
                seen.add(card.id)
                section.cards.append(card)
        steps[colour] = mine
    for goal in ctx.goals("flower"):
        colour = goal["id"]
        short = goal.get("qty", 1) - plants(ctx).get(colour, 0)
        if colour in ctx.catalog.flowers and colour not in wanted and short > 0:
            card = base_card(ctx, stock, colour, short)
            steps[colour] = [{"title": card.title, "route": card.route, "blocked": card.blocked}]
            section.cards.append(card)
    section.cards += water_cards(ctx, beds, set(wanted))
    section.cards += harvest_cards(ctx, wanted)
    section.data["steps"] = steps
    return section


def wanted_steps(ctx: Context) -> dict[str, Route]:
    """Цели, которые ещё не выросли, и лучшая цепочка к каждой. Цвета без известных пар сюда не попадают."""
    book, have, out = garden(ctx.catalog), plants(ctx), {}
    for goal in ctx.goals("flower"):
        colour = goal["id"]
        if colour in ctx.catalog.flowers and have.get(colour, 0) < goal.get("qty", 1) and colour in book.pairs:
            out[colour] = book.routes(colour, have)[0]
    return out


def next_steps(ctx: Context, route: Route) -> list[Step]:
    """Скрещивания, которые можно начать, не дожидаясь других."""
    have, pending = plants(ctx), {step.result for step in route.steps}
    return [step for step in route.steps
            if all(parent not in pending or have.get(parent, 0) >= need for parent, need in Counter(step.pair).items())]


def breed_card(ctx: Context, stock: Stock, step: Step, goal: str, beds: dict[str, list[str]]) -> Card | None:
    """Следующее дело для одного скрещивания: посмотреть бутоны, посадить пару или найти родителей."""
    result, target = low(ctx.catalog.name(step.result)), low(ctx.catalog.name(goal))
    items = [{"id": parent, "qty": need, "role": "родитель"} for parent, need in Counter(step.pair).items()]
    card = Card(id=f"breed:{step.result}", module="flowers", kind="breed", title=f"Вывести: {result}", minutes=4, value=55,
                why=[f"Цель: {target}." if step.result == goal else f"Шаг к цели: {target}."], route=f"/flowers/{step.result}",
                items=[*items, {"id": step.result, "qty": 1, "role": "новый цвет"}], facts=["flowers.pair", "flowers.chance"])
    if plot := next((key for key, results in beds.items() if step.result in results), None):
        return watch_card(ctx, card, plot, result)
    card.data = {"plant": dict(step.needs), "pair": list(step.pair)}
    if absent := gather(ctx, stock, card, step):
        card.blocked = "Не хватает кустов: " + names(ctx.catalog, absent)
        return card
    card.why.append(f"Посадите бок о бок и оставьте рядом голую землю: {low(pair_name(ctx.catalog, step.pair))}.")
    if card.spend:
        card.why.append("Семена уже в сумке.")
    return card


def base_card(ctx: Context, stock: Stock, colour: str, short: int) -> Card:
    """Цель без скрещивания: посадить семена, найти куст или признать, что способ неизвестен."""
    name, seed = low(ctx.catalog.name(colour)), (ctx.catalog.flowers[colour]["seed"] or {}).get("id")
    card = Card(id=f"breed:{colour}", module="flowers", kind="plant", title=f"Посадить: {name}", minutes=2, value=45,
                why=[f"Цель: {name}."], route=f"/flowers/{colour}", items=[{"id": colour, "qty": short, "role": "посадить"}],
                facts=["flowers.seeds"], data={"sow": colour})
    if garden(ctx.catalog).source(colour) == "unknown":
        card.blocked = "Как получить этот цвет, пока неизвестно"
        return card
    if got := stock.claim(seed, short, "flowers", card.title) if seed else 0:
        card.spend[seed] = got
        card.why.append("Семена уже в сумке.")
    else:
        card.blocked = "Нет семян" if colour in garden(ctx.catalog).offers else "Нужен куст с островка"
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
    card.why += [f"Пара растёт на клумбе «{data['name']}», новый куст появляется с началом дня.",
                 "Это случайность: пара может ждать несколько дней."]
    card.facts = ["flowers.timing", "flowers.chance"]
    return card


def gather(ctx: Context, stock: Stock, card: Card, step: Step) -> list[str]:
    """Закрывает родителей кустами и семенами из сумки, остальное просит купить. Возвращает цвета, без которых пары нет."""
    have, absent = plants(ctx), []
    for parent, least in Counter(step.pair).items():
        need, grown = step.needs[parent], have.get(parent, 0)
        short = max(0, need - grown)
        seed = (ctx.catalog.flowers[parent]["seed"] or {}).get("id")
        got = stock.claim(seed, short, "flowers", f"Посадить: {low(ctx.catalog.name(parent))}") if seed else 0
        if got:
            card.spend[seed] = got
        if short > got:
            card.needs.append(need_row(ctx, parent, short - got, card.title))
        card.data["plant"][parent] = min(need, grown + got)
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


def water_cards(ctx: Context, beds: dict[str, list[str]], goals: set[str]) -> list[Card]:
    cards, today = [], ctx.clock.game_day.isoformat()
    for key, results in beds.items():
        data = ctx.store.data("plot", key)
        count = sum(value not in GROUND for value in data["cells"])
        why = [f"На клумбе {bushes(count)}. Пары поливают каждый день."]
        if results:
            why.append(f"Здесь может вырасти: {names(ctx.catalog, results)}.")
        cards.append(Card(id=f"water:{key}", module="flowers", kind="water", title=f"Полить клумбу «{data['name']}»", why=why,
                          minutes=round(1 + count * 0.05, 1), value=60 if results else 30, daily=True,
                          route=f"/flowers/plots/{key}", until=ctx.clock.next_reset.isoformat(), data={"plot": key},
                          facts=["flowers.watering", "flowers.wither"],
                          items=[{"id": result, "qty": 1, "role": "новый цвет"} for result in results[:4]],
                          done=data.get("watered") == today))
    return cards


def harvest_cards(ctx: Context, wanted: dict[str, Route]) -> list[Card]:
    """Редкие цветы на продажу сверх запаса. Рядом с опасным числом сборов совет меняется на предупреждение."""
    book, cards, today = garden(ctx.catalog), [], ctx.clock.game_day.isoformat()
    parents = {parent: need for route in wanted.values() for step in route.steps for parent, need in Counter(step.pair).items()}
    for colour, qty in plants(ctx).items():
        wear, data = book.wear(colour), ctx.store.data("flower", colour)
        if wear is None or qty <= 0 or ctx.catalog.flowers[colour]["tier"] < 3:
            continue
        keep, cuts, name = max(reserve_of(ctx, colour), parents.get(colour, 0)), data.get("harvests", 0), ctx.catalog.name(colour)
        spare, price = qty - keep, ctx.catalog.items[colour].get("sell") or 0
        card = Card(id=f"harvest:{colour}", module="flowers", kind="harvest", title=f"Срезать: {low(name)}", minutes=2,
                    value=min(45, 10 + max(spare, 0) * price / 24), route=f"/flowers/{colour}", gain={colour: spare},
                    items=[{"id": colour, "qty": max(spare, 1), "role": "срезать"}], data={"harvest": colour},
                    why=[f"Цветок продаётся по {price}. Можно срезать: {bushes(spare)}.",
                         f"Не трогайте {bushes(keep)}: из них цвет разводят заново."],
                    facts=["flowers.reversion", "flowers.reversion-count"])
        if cuts >= wear - 1:
            card.blocked, card.gain = f"Кусты уже срезаны {cuts} раз", {}
            card.title = f"Не срезать больше: {low(name)}"
            card.why = [f"Игроки теряли такой цвет примерно после {wear} сборов.",
                        "Разведите новые кусты, потом срезайте старые."]
        elif spare <= 0 or data.get("harvested") == today:
            continue
        elif cuts:
            card.why.append(f"Сборов уже {cuts}, игроки теряли цвет примерно после {wear}.")
        cards.append(card)
    return cards


def complete(app: App, change: Change, card: Card, extra: dict) -> None:
    if key := card.data.get("plot"):
        change.merge("plot", key, watered=app.clock().game_day.isoformat())
    elif colour := card.data.get("harvest"):
        count_harvest(app, change, colour)
    elif card.data.get("pair"):
        plant_from_card(app, change, card.data)
    elif colour := card.data.get("sow"):
        set_plants(app, change, colour, plants(app).get(colour, 0) + sum(card.spend.values()))


def plant_from_card(app: App, change: Change, data: dict) -> None:
    """Пара посажена прямо из плана дня: клумба появляется сама, чтобы было что поливать и где отмечать новые кусты."""
    pair, have = tuple(data["pair"]), plants(app)
    for parent, qty in data["plant"].items():
        if qty > have.get(parent, 0):
            set_plants(app, change, parent, qty)
    limits = {parent: min(qty, 10) for parent, qty in data["plant"].items()}
    cols = max(4, -(-sum(limits.values()) // 2) + 2)
    bed = arrange(Bed(4, cols, [BARE] * (4 * cols)), [pair], garden(app.catalog), limits)
    clock = app.clock()
    key = uuid.uuid4().hex[:8]
    change.put("plot", key,
               {"name": free_name(app, [list(pair)]), "rows": bed.rows, "cols": bed.cols, "cells": bed.cells,
                "pairs": [list(pair)], "planted": clock.game_day.isoformat(), "created": clock.now.isoformat()})
    for parent in set(pair):
        move_here(app, change, key, parent)


DEMO_PLANTS = {  # цвет: (кусты, сборы)
    "Белая лилия": (5, 0), "Жёлтая лилия": (5, 0), "Бирюзовая лилия": (6, 0), "Солнечная лилия": (3, 2),
    "Сумеречно-пурпурная лилия": (1, 0), "Белая маргаритка": (4, 0), "Жёлтая маргаритка": (4, 0), "Фиалка": (3, 0),
    "Розовая фиалка": (3, 0), "Синяя чайная роза": (2, 0), "Красный подсолнух": (2, 0), "Сумеречно-огненная протея": (4, 3),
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
    for number, (name, plot, pairs, age, watered) in enumerate((
            ("Лилии у пруда", bed, lilies, 4, None), ("Фиалки у дома", small, violets, 1, today.isoformat()))):
        change.put("plot", f"demo{number}", {
            "name": name, "rows": plot.rows, "cols": plot.cols, "cells": plot.cells, "pairs": [list(pair) for pair in pairs],
            "planted": (today - timedelta(days=age)).isoformat(), "created": str(number), "watered": watered})
    for number, name in enumerate(("Бархатно-чёрная лилия", "Аметистовая маргаритка")):
        change.put("goal", f"demoflower{number}", {"type": "flower", "id": app.catalog.by_name(name), "qty": 1})
