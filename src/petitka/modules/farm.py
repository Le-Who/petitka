"""Огород: грядки по дням, сбор урожая, схемы посадки и коллекция редких сортов."""

from __future__ import annotations

import json
import uuid
from collections import Counter
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

from ..app import App
from ..catalog import Catalog
from ..layouts import CROWNS, GOALS, MAX_SIDE, MODES, PLOT_LIMIT, SPEED, Farmer, Planner, Request, Rules, plants, words
from ..plan import Card, Context, Section, adjust
from ..stock import Stock
from ..store import Change
from ..web import Router, UserError

router = Router("farm")
RARE = ("plump", "strange", *CROWNS)
GRADES = {"stunted": "Невзрачный", "regular": "Обычный", **{key: GOALS[key] for key in RARE}}
AGES = {"today": 0, "yesterday": 1, "ripe": None}
TOOLS = ("water", "plant", "dig", "block", "keep", "ripe", "wait", "feed")
WHERE = "/farm"
Cells = list[dict | None]


@lru_cache(maxsize=2)
def rules(catalog: Catalog) -> Rules:
    return Rules(catalog)


# Состояние грядки -------------------------------------------------------------------------------------


def planted(cell: dict | None) -> bool:
    return bool(cell and "crop" in cell)


def age(cell: dict, today: date) -> int:
    return (today - date.fromisoformat(cell["from"])).days


def ripe(cell: dict | None, today: date) -> bool:
    return planted(cell) and age(cell, today) >= cell["need"]


def dry(cell: dict | None, today: date) -> bool:
    return planted(cell) and not ripe(cell, today) and today.isoformat() not in cell["wet"]


def missed(cell: dict, today: date) -> list[str]:
    """Прошедшие дни роста без отметки о поливе. Дни до первой записи неизвестны и пропуском не считаются."""
    start = date.fromisoformat(cell["from"])
    days = [(start + timedelta(days=shift)).isoformat() for shift in range(min(age(cell, today), cell["need"]))]
    return [day for day in days if day >= cell["seen"] and day not in cell["wet"]]


def new_cell(crop: str, need: int, today: date, days: int | None = 0, cut: int = 0) -> dict:
    """days: сколько суток уже растёт, None значит «спелое»."""
    start = today - timedelta(days=need if days is None else min(days, need))
    return {"crop": crop, "from": start.isoformat(), "need": need, "cut": cut, "wet": [], "seen": today.isoformat()}


def likely_grade(catalog: Catalog, cell: dict, today: date) -> str:
    """Самый вероятный сорт, если игрок его не отметил."""
    if cell.get("grade"):
        return cell["grade"]
    stages = catalog.farm[cell["crop"]]["stages"]
    odds = rules(catalog).odds(cell["crop"], max(0, stages - len(missed(cell, today))))
    return "stunted" if odds["stunted"] > odds["regular"] else "regular"


def regrow_days(app: App, crop: str) -> int:
    """Сколько дней до следующего сбора. Источники молчат, поэтому берём срок первого роста или поправку игрока."""
    return app.store.data("farm", "regrow").get(crop) or app.catalog.farm[crop]["days"]


def after_harvest(app: App, cell: dict, grade: str, today: date) -> dict | None:
    if grade in CROWNS or cell["cut"] + 1 >= app.catalog.farm[cell["crop"]]["harvests"]:
        return None
    return new_cell(cell["crop"], regrow_days(app, cell["crop"]), today, cut=cell["cut"] + 1)


def crown_square(bed: dict, index: int) -> list[int]:
    """Остальные три клетки сказочного растения: квадрат с наливным и удивительным той же культуры."""
    cells, cols, crop = bed["cells"], bed["cols"], bed["cells"][index]["crop"]
    row, col = divmod(index, cols)
    for top in (row - 1, row):
        for left in (col - 1, col):
            if 0 <= top < bed["rows"] - 1 and 0 <= left < cols - 1:
                square = [top * cols + left, top * cols + left + 1, (top + 1) * cols + left, (top + 1) * cols + left + 1]
                plants = [cells[spot] for spot in square]
                if all(planted(plant) and plant["crop"] == crop for plant in plants) and {"plump", "strange"} <= {
                    plant.get("grade") for plant in plants
                }:
                    return [spot for spot in square if spot != index]
    return []


def ready_pair(bed: dict, today: date) -> str | None:
    """Культура, у которой на грядке стоят спелые наливной и удивительный."""
    grown: dict[str, set] = {}
    for cell in bed["cells"]:
        if ripe(cell, today) and cell.get("grade"):
            grown.setdefault(cell["crop"], set()).add(cell["grade"])
    return next((crop for crop, grades in grown.items() if {"plump", "strange"} <= grades), None)


def gatherable(bed: dict, today: date) -> list[int]:
    """Спелое, которое игрок не просил оставить."""
    return [index for index, cell in enumerate(bed["cells"]) if ripe(cell, today) and not cell.get("keep")]


def to_plant(bed: dict) -> dict[int, dict]:
    """Клетки схемы, которые ещё пусты: номер → культура."""
    spots = (bed.get("scheme") or {}).get("cells") or []
    return {
        index: spot
        for index, spot in enumerate(spots)
        if spot and spot.get("crop") and spot["role"] in ("grow", "mate", "new", "color") and bed["cells"][index] is None
    }


def moves(app: App, bed: dict, today: date) -> dict[int, int]:
    """Кого из спелых родителей пересадить на место по схеме: куда → откуда."""
    spots = (bed.get("scheme") or {}).get("cells") or []
    places = {index: spot for index, spot in enumerate(spots) if spot and spot["role"] in ("plump", "strange")}
    out: dict[int, int] = {}
    for index, spot in places.items():
        if bed["cells"][index] is not None:
            continue
        source = next(
            (
                other
                for other, cell in enumerate(bed["cells"])
                if other not in out.values()
                and ripe(cell, today)
                and cell["crop"] == spot["crop"]
                and cell.get("grade") == spot["role"]
                and not (other in places and places[other]["role"] == spot["role"])
            ),
            None,
        )
        if source is not None:
            out[index] = source
    return out


def parents_ready(app: App, bed: dict, today: date) -> bool:
    """Все ли родители схемы стоят на грядке. Для обычных схем всегда да."""
    spots = (bed.get("scheme") or {}).get("cells") or []
    waiting = moves(app, bed, today)
    return all(
        index in waiting or (ripe(bed["cells"][index], today) and bed["cells"][index].get("grade") == spot["role"])
        for index, spot in enumerate(spots)
        if spot and spot["role"] in ("plump", "strange")
    )


def seed_counts(catalog: Catalog, bed: dict) -> Counter:
    return Counter(catalog.farm[spot["crop"]]["seed"]["id"] for spot in to_plant(bed).values())


# Чтение -------------------------------------------------------------------------------------------------


def cell_view(app: App, cell: dict | None, today: date) -> dict | None:
    if not cell or not planted(cell):
        return cell
    catalog, done = app.catalog, ripe(cell, today)
    passed = age(cell, today)
    grade = cell.get("grade")
    skipped = missed(cell, today)
    odds = rules(catalog).odds(
        cell["crop"], max(0, catalog.farm[cell["crop"]]["stages"] - len(skipped)), quality=cell.get("feed") == "item.20081"
    )
    return {
        "crop": cell["crop"],
        "item": catalog.brief(
            rules(catalog).grade_item(cell["crop"], grade or "regular")
            if grade != "radiant"
            else cell.get("item") or rules(catalog).grade_item(cell["crop"], "radiant")
        ),
        "name": catalog.farm[cell["crop"]]["ru"],
        "ripe": done,
        "dry": dry(cell, today),
        "wet": today.isoformat() in cell["wet"],
        "stage": min(passed, cell["need"]),
        "need": cell["need"],
        "left": max(0, cell["need"] - passed),
        "grade": grade,
        "grade_name": GRADES.get(grade),
        "keep": bool(cell.get("keep")),
        "feed": catalog.brief(cell["feed"]) if cell.get("feed") else None,
        "missed": skipped,
        "regrown": cell["cut"] > 0,
        "cut": cell["cut"],
        "harvests": catalog.farm[cell["crop"]]["harvests"],
        "likely": likely_grade(catalog, cell, today) if done else None,
        "odds": odds,
        "part": cell.get("part"),
    }


def bed_view(app: App, key: str, bed: dict, today: date) -> dict:
    cells = bed["cells"]
    waiting = to_plant(bed)
    pair = ready_pair(bed, today)
    level = app.settings()["farm_level"]
    left = [cell["need"] - age(cell, today) for cell in cells if planted(cell) and not ripe(cell, today)]
    scheme = bed.get("scheme")
    return {
        "id": key,
        "name": bed["name"],
        "rows": bed["rows"],
        "cols": bed["cols"],
        "cells": [cell_view(app, cell, today) for cell in cells],
        "plants": sum(planted(cell) for cell in cells),
        "dry": sum(dry(cell, today) for cell in cells),
        "ripe": len(gatherable(bed, today)),
        "kept": sum(1 for cell in cells if ripe(cell, today) and cell.get("keep")),
        "next": min(left) if left else None,
        "scheme": {
            **{name: scheme[name] for name in ("title", "goal", "crop")},
            "left": len(waiting),
            "moves": len(moves(app, bed, today)),
            "ready": parents_ready(app, bed, today),
            "ghosts": {
                str(index): app.catalog.brief(rules(app.catalog).grade_item(spot["crop"], "regular"))
                for index, spot in waiting.items()
            },
        }
        if scheme
        else None,
        "pair": {"crop": pair, "name": app.catalog.farm[pair]["ru"].lower(), "open": level is None or level >= 6}
        if pair
        else None,
    }


def known_part(app: App, bed: dict) -> dict:
    """Культура могла исчезнуть из нового справочника. Клетка с ней считается пустой, схема с ней забывается."""
    known = app.catalog.farm
    bed = {**bed, "cells": [None if planted(cell) and cell["crop"] not in known else cell for cell in bed["cells"]]}
    if any(spot and spot.get("crop") not in (None, *known) for spot in (bed.get("scheme") or {}).get("cells") or ()):
        del bed["scheme"]
    return bed


def all_beds(app: App) -> dict[str, dict]:
    rows = sorted(app.store.all("bed").items(), key=lambda row: (row[1].data.get("order", 0), row[0]))
    return {key: known_part(app, record.data) for key, record in rows}


@router.get("/state")
def state(app: App, query: dict) -> dict:
    today = app.clock().game_day
    plots = all_beds(app)
    level = app.settings()["farm_level"]
    book = rules(app.catalog)
    counts = app.day().ctx.counts
    crops = [
        {
            "key": key,
            "item": app.catalog.brief(book.grade_item(key, "regular")),
            "days": info["days"],
            "harvests": info["harvests"],
            "seeds": counts.get(info["seed"]["id"]),
            "price": info["seed_price"],
            "grades": [{"grade": row["grade"], "item": app.catalog.brief(row["item"])} for row in info["grades"]],
        }
        for key, info in app.catalog.farm.items()
    ]
    crops.sort(key=lambda row: (not row["seeds"], row["price"] is None, row["item"]["ru"]))
    following = book.levels.get((level or 0) + 1) if level is not None else None
    return {
        "beds": [bed_view(app, key, bed, today) for key, bed in plots.items()],
        "crops": crops,
        "level": level,
        "next_level": {"level": following["level"], "goal": following["goal"]["ru"], "perk": following["perk"]["ru"]}
        if following
        else None,
        "plots": sum(planted(cell) for bed in plots.values() for cell in bed["cells"]),
        "plot_limit": PLOT_LIMIT,
        "grades": GRADES,
        "season": app.clock().season,
        "fertilizers": [
            {**app.catalog.brief(row_id), "have": counts.get(row_id)} for row_id in ("item.20081", "item.20080", "item.20082")
        ],
    }


def wanted(app: App) -> list[dict]:
    """Чего с огорода не хватает целям: блюдам и целям на урожай."""
    ctx, book, out = app.day().ctx, rules(app.catalog), []
    stock = ctx.stock()
    for goal in ctx.goals("dish"):
        dish = app.catalog.dishes.get(goal["id"])
        if dish is None:
            continue
        cover = stock.cover(dish["dish"]["slots"], goal["qty"])
        stock.take(cover, "farm", dish["ru"])
        for slot in cover.slots:
            fits = [book.items[item] for item in slot["fits"] if item in book.items]
            if slot["missing"] and fits:
                order = list(GRADES)
                crop, grade = min(
                    fits,
                    key=lambda fit: (
                        order.index(fit[1]) if fit[1] != "stunted" else 1,
                        not ctx.counts.get(app.catalog.farm[fit[0]]["seed"]["id"]),
                        app.catalog.farm[fit[0]]["seed_price"] is None,
                    ),
                )
                out.append(
                    {
                        "crop": crop,
                        "grade": "regular" if grade == "stunted" else grade,
                        "qty": slot["missing"],
                        "why": f"Нужно для блюда «{dish['ru']}», не хватает {slot['missing']}.",
                    }
                )
    for goal in ctx.goals("crop"):
        if goal["id"] in book.items and (left := goal["qty"] - ctx.counts.get(goal["id"], 0)) > 0:
            crop, grade = book.items[goal["id"]]
            out.append({"crop": crop, "grade": grade, "qty": left, "why": f"Это ваша цель: ещё {left}."})
    return out


def farmer(app: App) -> Farmer:
    """Собирает всё, что генератору нужно знать об игроке."""
    now = app.clock().now.isoformat()
    prices = {
        key: row.data["price"]
        for key, row in app.store.all("price").items()
        if row.data.get("price") and str(row.data.get("until") or "9") > now
    }
    collected = {key for key, row in app.store.all("collect").items() if row.data.get("caught") or row.data.get("donated")}
    return Farmer(rules(app.catalog), app.settings()["farm_level"], app.day().ctx.counts, prices, collected, wanted(app))


def number(query: dict, name: str, low: int, high: int, default: int | None) -> int | None:
    value = query.get(name)
    if value in (None, ""):
        return default
    try:
        result = int(value)
    except (TypeError, ValueError):
        raise UserError("Здесь нужно целое число.") from None
    if not low <= result <= high:
        raise UserError(f"Допустимо от {low} до {high}.")
    return result


def layout_request(app: App, query: dict) -> Request:
    goal, mode, crop = query.get("goal") or "plump", query.get("mode") or "collection", query.get("crop") or None
    if goal not in GOALS or mode not in MODES or (crop and crop not in app.catalog.farm):
        raise UserError("Такой схемы нет.")
    seeds = number(query, "seeds", 1, PLOT_LIMIT, None)
    if query.get("bed"):
        bed, today = require_bed(app, query["bed"]), app.clock().game_day
        stay_all = query.get("stay") != "0"
        standing = {
            index: {"crop": cell["crop"], "ripe": ripe(cell, today), "grade": cell.get("grade")}
            for index, cell in enumerate(bed["cells"])
            if planted(cell) and (stay_all or cell.get("keep") or cell.get("grade") in RARE)
        }
        blocked = frozenset(index for index, cell in enumerate(bed["cells"]) if cell and not planted(cell))
        return Request(goal, bed["rows"], bed["cols"], mode, crop, seeds, query.get("variant") or None, blocked, standing)
    rows, cols = number(query, "rows", 1, MAX_SIDE, 4), number(query, "cols", 1, MAX_SIDE, 6)
    blocked = frozenset(
        int(spot) for spot in str(query.get("blocked") or "").split(",") if spot.isdigit() and int(spot) < rows * cols
    )
    return Request(goal, rows, cols, mode, crop, seeds, query.get("variant") or None, blocked)


@router.get("/layout")
def layout(app: App, query: dict) -> dict:
    """Готовая схема под цель. Ничего не меняет."""
    return Planner(farmer(app), layout_request(app, query)).plan()


@router.get("/rare")
def rare(app: App, query: dict) -> dict:
    """Какие сорта уже собраны и к какому идти дальше."""
    book, player, ctx = rules(app.catalog), farmer(app), app.day().ctx
    rows, found, total = [], 0, 0
    for key, crop in app.catalog.farm.items():
        grades = []
        for entry in crop["grades"]:
            if entry["grade"] not in RARE:
                continue
            record = app.store.get("collect", entry["item"])
            have = entry["item"] in player.collected
            found, total = found + have, total + 1
            grades.append(
                {
                    "item": app.catalog.brief(entry["item"]),
                    "grade": entry["grade"],
                    "have": have,
                    "known": record is not None,
                    "qty": ctx.counts.get(entry["item"]),
                    "locked": entry["item"] in ctx.keeps,
                }
            )
        rows.append({"key": key, "item": app.catalog.brief(book.grade_item(key, "regular")), "grades": grades})
    return {"rows": rows, "found": found, "total": total, "level": player.level, "aim": next_aim(app, player)}


def next_aim(app: App, player: Farmer) -> dict | None:
    """Следующий редкий сорт: готовая пара важнее всего, затем самый доступный из несобранных."""
    level, today = player.level or 0, app.clock().game_day
    if player.level is None or level >= 6:
        for key, bed in all_beds(app).items():
            if crop := ready_pair(bed, today):
                return aim_view(app, "dreamcrown", crop, key, "Пара уже стоит на грядке: осталось посадить рядом четыре ростка.")
    order = [("strange", 1), ("plump", 1), ("dreamcrown", 6), ("radiant", 12)]
    if level == 4:  # для пятого уровня нужно собрать наливные
        order[:2] = order[1::-1]
    for grade, need in order:
        if player.level is not None and level < need:
            continue
        crops = [crop for crop in app.catalog.farm if player.can_get(crop) and player.missing(crop, grade)]
        if crops:
            crop = max(crops, key=lambda key: ((player.seeds(key) or 0) > 0, -app.catalog.farm[key]["days"]))
            why = {
                "strange": "Удивительный проще всего: хватит двух культур в шахматном порядке.",
                "plump": "Наливной растёт в сплошном блоке одной культуры.",
                "dreamcrown": "Нужна пара из наливного и удивительного, схема проведёт по шагам.",
                "radiant": "Уровень уже позволяет: сказочный иногда вырастает сияющим.",
            }[grade]
            return aim_view(app, grade, crop, None, why)
    return None


def aim_view(app: App, grade: str, crop: str, bed: str | None, why: str) -> dict:
    return {
        "goal": grade,
        "crop": crop,
        "bed": bed,
        "why": why,
        "item": app.catalog.brief(rules(app.catalog).grade_item(crop, grade)),
    }


# Правки -----------------------------------------------------------------------------------------------------


def require_bed(app: App, key: Any) -> dict:
    record = app.store.get("bed", str(key))
    if record is None:
        raise UserError("Этой грядки уже нет.")
    return json.loads(json.dumps(known_part(app, record.data)))


def spots(body: dict, bed: dict) -> list[int]:
    found = [index for index in body.get("cells") or [] if isinstance(index, int) and 0 <= index < len(bed["cells"])]
    if not found:
        raise UserError("Выберите клетки.")
    return found


def resized(bed: dict, rows: int, cols: int) -> Cells:
    cells: Cells = [None] * (rows * cols)
    for index, cell in enumerate(bed["cells"]):
        row, col = divmod(index, bed["cols"])
        if row < rows and col < cols:
            cells[row * cols + col] = cell
        elif planted(cell):
            raise UserError("За новым краем есть растения. Сначала соберите или выкопайте их.")
    return cells


def new_bed(app: App, name: str, rows: int, cols: int) -> dict:
    plots = all_beds(app)
    order = max((bed.get("order", 0) for bed in plots.values()), default=0) + 1
    return {"name": name or f"Грядка {order}", "rows": rows, "cols": cols, "cells": [None] * (rows * cols), "order": order}


@router.post("/bed")
def save_bed(app: App, body: dict) -> dict:
    """Новая грядка или другое имя и размер у прежней."""
    rows, cols = number(body, "rows", 1, MAX_SIDE, 4), number(body, "cols", 1, MAX_SIDE, 6)
    name = str(body.get("name") or "").strip()[:40]
    if key := body.get("bed"):
        bed = require_bed(app, key)
        cells = resized(bed, rows, cols)
        if (rows, cols) != (bed["rows"], bed["cols"]):
            bed.pop("scheme", None)
        bed |= {"name": name or bed["name"], "rows": rows, "cols": cols, "cells": cells}
    else:
        key, bed = uuid.uuid4().hex[:8], new_bed(app, name, rows, cols)
    with app.store.change(f"Огород: {bed['name']}") as change:
        change.put("bed", key, bed)
    return {"change_id": change.id, "bed": key}


@router.post("/bed/remove")
def remove_bed(app: App, body: dict) -> dict:
    bed = require_bed(app, body.get("bed"))
    with app.store.change(f"Убрана грядка: {bed['name']}") as change:
        change.delete("bed", str(body["bed"]))
    return {"change_id": change.id}


def water(bed: dict, cells: list[int], today: date) -> int:
    count = 0
    for index in cells:
        if dry(bed["cells"][index], today):
            bed["cells"][index]["wet"].append(today.isoformat())
            count += 1
    return count


def plant_cells(app: App, change: Change, bed: dict, crops: dict[int, str], today: date, days: int | None = 0) -> int:
    """Сажает в пустые клетки. Семена списываются, только если посадка сделана сегодня."""
    fresh = {index: crop for index, crop in crops.items() if bed["cells"][index] is None}
    growing = sum(planted(cell) for plot in all_beds(app).values() for cell in plot["cells"])
    if growing + len(fresh) > PLOT_LIMIT:
        raise UserError(f"Больше {PLOT_LIMIT} растений в игре держать нельзя. Сейчас отмечено {growing}.")
    for index, crop in fresh.items():
        bed["cells"][index] = new_cell(crop, app.catalog.farm[crop]["days"], today, days)
    if days == 0:
        adjust(app, change, Counter(app.catalog.farm[crop]["seed"]["id"] for crop in fresh.values()), {})
    return len(fresh)


@router.post("/paint")
def paint(app: App, body: dict) -> dict:
    """Одно действие над несколькими клетками: инструмент и список клеток."""
    bed, today, tool = require_bed(app, body.get("bed")), app.clock().game_day, body.get("tool")
    cells = spots(body, bed)
    if tool not in TOOLS:
        raise UserError("Такого инструмента нет.")
    labels = {
        "water": "Полито",
        "plant": "Посажено",
        "dig": "Убрано с грядки",
        "block": "Занятые клетки",
        "keep": "Оставить на грядке",
        "ripe": "Уже созрело",
        "wait": "Ещё растёт",
        "feed": "Удобрено",
    }
    with app.store.change(f"{labels[tool]}: {bed['name']}", "action") as change:
        if tool == "water":
            touched = water(bed, cells, today)
        elif tool == "plant":
            if body.get("crop") not in app.catalog.farm or body.get("age", "today") not in AGES:
                raise UserError("Выберите культуру.")
            touched = plant_cells(
                app, change, bed, {index: body["crop"] for index in cells}, today, AGES[body.get("age", "today")]
            )
        else:
            touched = retouch(app, change, bed, cells, tool, body, today)
        if not touched:
            raise UserError("Для этих клеток действие не подходит.")
        change.put("bed", str(body["bed"]), bed)
    return {"change_id": change.id, "count": touched}


def retouch(app: App, change: Change, bed: dict, cells: list[int], tool: str, body: dict, today: date) -> int:
    count = 0
    for index in cells:
        cell = bed["cells"][index]
        if tool == "block" and not planted(cell) and "part" not in (cell or {}):
            bed["cells"][index] = None if cell else {"block": True}
        elif not planted(cell):
            continue
        elif tool == "dig":
            for other in crown_parts(bed, index):
                bed["cells"][other] = None
            bed["cells"][index] = None
        elif tool == "keep" and ripe(cell, today):
            mark(bed, index, body.get("grade") if body.get("grade") in GRADES else cell.get("grade"), body.get("keep", True))
        elif tool == "ripe" and not ripe(cell, today):
            if cell["cut"] and (days := age(cell, today)) > 0:
                change.merge("farm", "regrow", **{cell["crop"]: days})
            cell["need"] = age(cell, today)
        elif tool == "wait" and ripe(cell, today):
            cell["need"] = age(cell, today) + 1
            if cell["cut"]:
                change.merge("farm", "regrow", **{cell["crop"]: cell["need"]})
        elif tool == "feed" and body.get("item") in ("item.20080", "item.20081", "item.20082") and not ripe(cell, today):
            feed(app, cell, body["item"], today)
        else:
            continue
        count += 1
    return count


def feed(app: App, cell: dict, item: str, today: date) -> None:
    """Удобрение идёт вместе с водой, поэтому клетка становится политой. На грядке действует одно удобрение."""
    if item == SPEED and app.catalog.farm[cell["crop"]]["days"] == 1:
        raise UserError("«Суперскорость» не действует на культуры, которые растут один день.")
    if cell.get("feed") == SPEED:
        cell["need"] += 1
    if item == SPEED:
        cell["need"] = max(1, cell["need"] - 1)
    cell["feed"] = item
    if today.isoformat() not in cell["wet"]:
        cell["wet"].append(today.isoformat())


def crown_parts(bed: dict, index: int) -> list[int]:
    return [spot for spot, cell in enumerate(bed["cells"]) if cell and cell.get("part") == index]


def mark(bed: dict, index: int, grade: str | None, keep: bool) -> None:
    """Сорт растения. Сказочное занимает весь квадрат, поэтому родители исчезают."""
    cell = bed["cells"][index]
    if cell.get("grade") in CROWNS and grade not in CROWNS:
        for spot in crown_parts(bed, index):
            bed["cells"][spot] = None
    if grade in CROWNS and cell.get("grade") not in CROWNS:
        for spot in crown_square(bed, index):
            bed["cells"][spot] = {"block": True, "part": index}
    cell["grade"], cell["keep"] = grade, bool(keep)


@router.post("/water")
def water_all(app: App, body: dict) -> dict:
    """Вся грядка одним нажатием. Та же отметка появится в плане дня."""
    key = str(body.get("bed"))
    require_bed(app, key)
    card = next(
        (card for card in app.day().cards if card.kind == "water" and card.data.get("bed") == key and not card.done), None
    )
    if card is None:
        raise UserError("Здесь уже всё полито.")
    return {"change_id": app.complete(card.id)}


@router.post("/harvest")
def harvest(app: App, body: dict) -> dict:
    """Сбор: marks {клетка: сорт или предмет}, keep [клетки], counts {предмет: сколько вышло}."""
    key = str(body.get("bed"))
    bed = require_bed(app, key)
    card = next(
        (card for card in app.day().cards if card.kind == "harvest" and card.data.get("bed") == key and not card.done), None
    )
    if card is None:
        with app.store.change(f"Сбор урожая: {bed['name']}", "action") as change:
            gather(app, change, key, body)
        return {"change_id": change.id}
    return {"change_id": app.complete(card.id, body)}


def gather(app: App, change: Change, key: str, extra: dict) -> None:
    """Убирает спелое. Если сорта и количества не отмечены, записывает вероятные с пометкой «проверьте»."""
    bed, today, book = require_bed(app, key), app.clock().game_day, rules(app.catalog)
    marks, stay = {int(index): value for index, value in (extra.get("marks") or {}).items()}, set(extra.get("keep") or ())
    cells = extra.get("cells")
    chosen = [index for index in (cells if cells is not None else gatherable(bed, today)) if ripe(bed["cells"][index], today)]
    if not chosen:
        raise UserError("Спелого сейчас нет.")
    got: Counter = Counter()
    items = {index: harvested_item(app, bed["cells"][index], marks.get(index), today) for index in chosen}
    # Сказочное растение занимает соседние клетки, поэтому его записываем раньше тех, кого оно вытеснило.
    chosen.sort(key=lambda index: book.items[items[index]][1] not in CROWNS)
    for index in chosen:
        if not planted(bed["cells"][index]):
            continue
        item, grade = items[index], book.items[items[index]][1]
        mark(bed, index, grade, index in stay)
        if grade == "radiant":
            bed["cells"][index]["item"] = item
        if index not in stay:
            got[item] += 1
    for index in (index for index in chosen if index not in stay and planted(bed["cells"][index])):
        cell = bed["cells"][index]
        for spot in crown_parts(bed, index):
            bed["cells"][spot] = None
        bed["cells"][index] = after_harvest(app, cell, cell["grade"], today)
    change.put("bed", key, bed)
    store_crops(app, change, got, extra.get("counts"))


def harvested_item(app: App, cell: dict, value: str | None, today: date) -> str:
    """Предмет по отметке игрока: сорт, точный предмет или самый вероятный сорт."""
    book = rules(app.catalog)
    value = value or cell.get("item") or likely_grade(app.catalog, cell, today)
    if value not in book.items and value not in GRADES:
        raise UserError("Такого сорта нет.")
    item = value if value in book.items else book.grade_item(cell["crop"], value)
    if book.items[item][0] != cell["crop"]:
        raise UserError("Этот сорт от другой культуры.")
    return item


def store_crops(app: App, change: Change, got: Counter, counts: dict | None) -> None:
    """Кладёт урожай в запасы и отмечает сорта в коллекции. Первый сказочный и сияющий сразу под защитой."""
    known = {item: int(qty) for item, qty in (counts or {}).items() if item in got and isinstance(qty, int) and 0 <= qty <= 9999}
    for item, least in got.items():
        qty, before = known.get(item, least), app.store.get("stock", item)
        sure = min(before.confidence if before else 0.5, 1.0 if item in known else 0.6)
        if qty and before:  # урожай прибавляется к запасу, а не пересчитывает его
            change.put("stock", item, {"qty": before.data["qty"] + qty}, observed_at=before.observed_at, source=before.source,
                       confidence=sure)
        elif qty:
            change.put("stock", item, {"qty": qty}, confidence=sure)
        if not app.store.data("collect", item).get("caught"):
            change.put("collect", item, {"donated": None, "stars": None, **app.store.data("collect", item), "caught": True})
        if rules(app.catalog).items[item][1] in CROWNS and app.store.get("keep", item) is None:
            change.put("keep", item, {"qty": 1})


@router.post("/sow")
def sow(app: App, body: dict) -> dict:
    """«Посадить по схеме»: пустые клетки схемы засажены сегодня."""
    key = str(body.get("bed"))
    bed = require_bed(app, key)
    card = next(
        (card for card in app.day().cards if card.kind == "plant" and card.data.get("bed") == key and not card.done), None
    )
    if card is not None and not card.blocked:
        return {"change_id": app.complete(card.id)}
    with app.store.change(f"Посадка: {bed['name']}", "action") as change:
        sow_scheme(app, change, key, spend=True)
    return {"change_id": change.id}


def sow_scheme(app: App, change: Change, key: str, spend: bool) -> None:
    bed, today = require_bed(app, key), app.clock().game_day
    for target, source in moves(app, bed, today).items():
        bed["cells"][target], bed["cells"][source] = bed["cells"][source], None
    crops = {index: spot["crop"] for index, spot in to_plant(bed).items()}
    if not crops:
        raise UserError("По схеме всё уже посажено.")
    for index, spot in enumerate(bed["scheme"]["cells"]):
        if spot and spot["role"] in ("plump", "strange") and planted(bed["cells"][index]):
            bed["cells"][index]["keep"] = True
    if spend:
        plant_cells(app, change, bed, crops, today)
    else:  # семена уже списала карточка плана
        for index, crop in crops.items():
            bed["cells"][index] = new_cell(crop, app.catalog.farm[crop]["days"], today)
    change.put("bed", key, bed)


@router.post("/scheme")
def save_scheme(app: App, body: dict) -> dict:
    """Сохраняет шаг генератора на грядке. Без bed создаёт новую."""
    query = body.get("query") or {}
    request = layout_request(app, query)
    steps = Planner(farmer(app), request).plan()["steps"]
    step = number(body, "step", 0, len(steps) - 1, 0) if steps else None
    if step is None or not steps[step]["plants"]:
        raise UserError("В этой схеме пока нечего сажать.")
    key = query.get("bed") or uuid.uuid4().hex[:8]
    bed = require_bed(app, key) if query.get("bed") else new_bed(app, "", request.rows, request.cols)
    for index in request.blocked:
        bed["cells"][index] = bed["cells"][index] or {"block": True}
    bed["scheme"] = {
        "title": steps[step]["title"],
        "goal": request.goal,
        "crop": steps[step]["seeds"][0]["crop"],
        "cells": [spot if spot and spot["role"] not in ("block", "stay") else None for spot in steps[step]["cells"]],
    }
    with app.store.change(f"Схема: {bed['scheme']['title']}") as change:
        change.put("bed", key, bed)
    return {"change_id": change.id, "bed": key}


@router.post("/scheme/remove")
def remove_scheme(app: App, body: dict) -> dict:
    bed = require_bed(app, body.get("bed"))
    bed.pop("scheme", None)
    with app.store.change(f"Схема убрана: {bed['name']}") as change:
        change.put("bed", str(body["bed"]), bed)
    return {"change_id": change.id}


@router.post("/rare")
def set_rare(app: App, body: dict) -> dict:
    item, have = str(body.get("item")), bool(body.get("have"))
    if item not in rules(app.catalog).items:
        raise UserError("Это не урожай.")
    with app.store.change(f"Коллекция: {app.catalog.name(item)}") as change:
        change.merge("collect", item, caught=have)
    return {"change_id": change.id}


@router.post("/level")
def set_level(app: App, body: dict) -> dict:
    app.save_settings(farm_level=number(body, "level", 0, 12, None))
    return {}


# План дня ------------------------------------------------------------------------------------------------------


def plan(ctx: Context, stock: Stock) -> Section:
    app, today, cards = ctx.app, ctx.clock.game_day, []
    for key, bed in all_beds(app).items():
        for card in (water_card(app, bed, today), harvest_card(app, bed, today), plant_card(app, bed, stock, today)):
            if card is not None:
                card.id = free_id(ctx, f"{card.kind}:{key}")
                card.data["bed"] = key
                cards.append(card)
    cards += goal_cards(ctx, stock, today)
    return Section(cards)


def free_id(ctx: Context, base: str) -> str:
    """Вторая посадка за день тоже просит полива, поэтому у повторной карточки свой номер."""
    turn, key = 1, base
    while ctx.is_done(key):
        turn += 1
        key = f"{base}:{turn}"
    return key


def crop_names(app: App, bed: dict, cells: list[int]) -> str:
    counts = Counter(bed["cells"][index]["crop"] for index in cells)
    return ", ".join(f"{app.catalog.farm[crop]['ru'].lower()} × {count}" for crop, count in counts.most_common())


def water_card(app: App, bed: dict, today: date) -> Card | None:
    cells = [index for index, cell in enumerate(bed["cells"]) if dry(cell, today)]
    if not cells:
        return None
    last = sum(bed["cells"][index]["need"] - age(bed["cells"][index], today) == 1 for index in cells)
    why = [
        f"Растёт: {crop_names(app, bed, cells)}.",
        "Без полива урожай выйдет невзрачным и вдвое дешевле. Если сегодня дождь или снег, грядки уже политы.",
    ]
    if last:
        why.append(f"Завтра созреет: {plants(last)}.")
    return Card(
        id="",
        module="farm",
        kind="water",
        title=f"Полить: {bed['name']}, {plants(len(cells))}",
        why=why,
        minutes=round(1 + len(cells) / 20, 1),
        value=72,
        route=WHERE,
        daily=True,
        items=crop_items(app, bed, cells),
        facts=["farm.watering"],
    )


def crop_items(app: App, bed: dict, cells: list[int]) -> list[dict]:
    counts = Counter(bed["cells"][index]["crop"] for index in cells)
    return [
        {"id": rules(app.catalog).grade_item(crop, "regular"), "qty": count, "role": "crop"}
        for crop, count in counts.most_common()
    ]


def harvest_card(app: App, bed: dict, today: date) -> Card | None:
    cells = gatherable(bed, today)
    if not cells:
        return None
    again = sum(bed["cells"][index]["cut"] + 1 < app.catalog.farm[bed["cells"][index]["crop"]]["harvests"] for index in cells)
    why = [f"Созрело: {crop_names(app, bed, cells)}."]
    if again:
        why.append(
            f"{words(again, 'растение даст', 'растения дадут', 'растений дадут')} ещё урожай, новый рост начнётся после сбора."
        )
    why.append("Крупные и необычные растения отметьте на экране огорода, тогда в сумку попадёт верный сорт.")
    return Card(
        id="",
        module="farm",
        kind="harvest",
        title=f"Собрать урожай: {bed['name']}",
        why=why,
        minutes=round(1 + len(cells) / 15, 1),
        value=78,
        route=WHERE,
        daily=True,
        items=crop_items(app, bed, cells),
        facts=["farm.ripe-stays"],
    )


def plant_card(app: App, bed: dict, stock: Stock, today: date) -> Card | None:
    left = to_plant(bed)
    if not left or not parents_ready(app, bed, today):
        return None
    scheme, needs, short, unknown = bed["scheme"], [], [], []
    seeds = seed_counts(app.catalog, bed)
    for seed, qty in seeds.items():
        name = app.catalog.name(seed)
        got = stock.claim(seed, qty, "farm", f"Схема «{scheme['title']}»")
        if stock.have(seed) is None:
            unknown.append(name)
        if got < qty:
            needs.append({"id": seed, "qty": qty - got, "why": f"Посадка: {bed['name']}"})
            if stock.have(seed) is not None:
                short.append(f"{name} × {qty - got}")
    why = [f"Схема: {scheme['title']}."]
    if places := len(moves(app, bed, today)):
        why.append(f"Сначала пересадите родителей на места по схеме: {places}.")
    if unknown:
        why.append(f"Сколько у вас семян, неизвестно: {', '.join(unknown)}. Проверьте сумку.")
    return Card(
        id="",
        module="farm",
        kind="plant",
        title=f"Посадить: {bed['name']}, {plants(len(left))}",
        why=why,
        minutes=round(2 + len(left) / 10, 1),
        value=64,
        route=WHERE,
        items=[{"id": seed, "qty": qty, "role": "seed"} for seed, qty in seeds.items()],
        spend=dict(seeds),
        needs=needs,
        blocked=f"Не хватает: {', '.join(short)}" if short else None,
        facts=["farm.growth"],
    )


def goal_cards(ctx: Context, stock: Stock, today: date) -> list[Card]:
    """Цель на урожай, которой ещё нет ни на грядке, ни в сумке."""
    app, book, cards = ctx.app, rules(ctx.catalog), []
    plots = all_beds(app).values()
    growing = {cell["crop"] for bed in plots for cell in bed["cells"] if planted(cell)} | {
        spot["crop"] for bed in plots for spot in to_plant(bed).values()
    }
    for goal in ctx.goals("crop"):
        if goal["id"] not in book.items:
            continue
        crop, grade = book.items[goal["id"]]
        left = goal["qty"] - (stock.have(goal["id"]) or 0)
        if left <= 0 or crop in growing:
            continue
        aim = "regular" if grade == "stunted" else grade
        cards.append(
            Card(
                id=f"grow:{goal['goal']}",
                module="farm",
                kind="plant",
                title=f"Начать растить: {ctx.catalog.name(goal['id'])}",
                why=[f"Это ваша цель, осталось {left}.", "Схема посадки уже готова, выберите грядку."],
                minutes=4,
                value=52,
                route=f"/farm/plan/{aim}/{crop}",
                items=[{"id": goal["id"], "qty": left, "role": "goal"}],
                data={"goal": goal["goal"]},
            )
        )
    return cards


def complete(app: App, change: Change, card: Card, extra: dict) -> None:
    key = card.data.get("bed")
    if key is None:  # напоминание о цели: сама посадка отмечается на грядке
        return
    if card.kind == "harvest":
        gather(app, change, key, extra)
    elif card.kind == "plant":
        sow_scheme(app, change, key, spend=False)
    else:
        bed = require_bed(app, key)
        water(bed, list(range(len(bed["cells"]))), app.clock().game_day)
        change.put("bed", key, bed)


# Пример планеты ---------------------------------------------------------------------------------------------------


def demo(app: App, change: Change) -> None:
    today = app.clock().game_day
    yesterday = (today - timedelta(days=1)).isoformat()

    def plant(crop: str, days: int | None, grade: str | None = None, cut: int = 0) -> dict:
        cell = new_cell(crop, app.catalog.farm[crop]["days"], today, days, cut)
        return (
            cell
            | {"seen": cell["from"], "wet": [yesterday, (today - timedelta(days=2)).isoformat()]}
            | ({"grade": grade, "keep": True} if grade else {})
        )

    home: Cells = [
        {"block": True},
        *[plant("strawberry", None, cut=1) for _ in range(5)],
        *[plant("strawberry", None, cut=1) for _ in range(4)],
        plant("corn", 1),
        plant("corn", 1),
        *[plant("corn", 1) for _ in range(6)],
        *[plant("carrot", 0) for _ in range(4)],
        None,
        None,
    ]
    pair: Cells = [
        None,
        None,
        None,
        None,
        plant("tomato", None, "plump"),
        plant("tomato", None, "strange"),
        None,
        None,
        None,
        None,
        None,
        None,
    ]
    change.put("bed", "demo-home", {"name": "У дома", "rows": 4, "cols": 6, "cells": home, "order": 1})
    change.put("bed", "demo-pond", {"name": "У пруда", "rows": 3, "cols": 4, "cells": pair, "order": 2})
    cells = [
        {
            "role": "grow" if (index // 5 + index % 5) % 2 == 0 else "mate",
            "crop": "melon" if (index // 5 + index % 5) % 2 == 0 else "tomato",
        }
        for index in range(10)
    ]
    change.put(
        "bed",
        "demo-hill",
        {
            "name": "На холме",
            "rows": 2,
            "cols": 5,
            "cells": [None] * 10,
            "order": 3,
            "scheme": {"title": "Шахматный порядок: дыня и помидор", "goal": "strange", "crop": "melon", "cells": cells},
        },
    )
    for crop, grades in {
        "tomato": ("strange", "plump", "dreamcrown"),
        "strawberry": ("plump", "strange"),
        "wheat": ("plump",),
        "carrot": ("strange",),
    }.items():
        for grade in grades:
            change.put("collect", rules(app.catalog).grade_item(crop, grade), {"caught": True, "donated": None, "stars": None})
