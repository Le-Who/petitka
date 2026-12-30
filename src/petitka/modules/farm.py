"""Огород: грядки по дням, сбор урожая, схемы посадки и коллекция редких сортов."""

from __future__ import annotations

import json
import uuid
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

from ..app import App
from ..catalog import Catalog
from ..layouts import (
    CROWNS,
    GOALS,
    MAX_SIDE,
    MODES,
    PARENTS,
    PLOT_LIMIT,
    QUALITY,
    SOWN,
    SPEED,
    YIELD,
    Farmer,
    Planner,
    Request,
    Rules,
    plants,
)
from ..plan import Card, Context, Section, adjust
from ..stock import Stock
from ..store import Change
from ..web import Router, UserError
from ..words import count

router = Router("farm")
RARE = (*PARENTS, *CROWNS)
GRADES = {"stunted": "Невзрачный", "regular": "Обычный", **{key: GOALS[key] for key in RARE}}
AGES = {"today": 0, "yesterday": 1, "ripe": None}
LABELS = {
    "water": "Полито",
    "plant": "Посажено",
    "dig": "Убрано с грядки",
    "block": "Занятые клетки",
    "keep": "Оставить на грядке",
    "ripe": "Уже созрело",
    "wait": "Ещё растёт",
    "feed": "Удобрено",
}
FEEDS = (QUALITY, YIELD, SPEED)
WHERE = "/farm"
Cells = list[dict | None]
Place = tuple[str, int]  # грядка и клетка


@lru_cache(maxsize=2)
def rules(catalog: Catalog) -> Rules:
    return Rules(catalog)


def crops_of(app: App) -> dict[str, dict]:
    """Культуры, для которых в справочнике есть всё нужное."""
    return rules(app.catalog).farm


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
    stages = rules(catalog).farm[cell["crop"]]["stages"]
    odds = rules(catalog).odds(cell["crop"], max(0, stages - len(missed(cell, today))))
    return "stunted" if odds["stunted"] > odds["regular"] else "regular"


def growth_days(app: App, crop: str, cut: int = 0) -> int:
    """Срок роста. О росте после сбора источники молчат, поэтому берём срок первого роста или поправку игрока."""
    return cut and app.store.data("farm", "regrow").get(crop) or crops_of(app)[crop]["days"]


def lasting(app: App, cell: dict) -> bool:
    """Даст ли растение ещё один урожай после ближайшего сбора."""
    return cell["cut"] + 1 < crops_of(app)[cell["crop"]]["harvests"]


def after_harvest(app: App, cell: dict, grade: str, today: date) -> dict | None:
    if grade in CROWNS or not lasting(app, cell):
        return None
    return new_cell(cell["crop"], growth_days(app, cell["crop"], cell["cut"] + 1), today, cut=cell["cut"] + 1)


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


def next_ripe(bed: dict, today: date) -> int | None:
    """Через сколько дней созреет ближайшее растение."""
    left = [cell["need"] - age(cell, today) for cell in bed["cells"] if planted(cell) and not ripe(cell, today)]
    return min(left, default=None)


def gatherable(bed: dict, today: date) -> list[int]:
    """Спелое, которое игрок не просил оставить."""
    return [index for index, cell in enumerate(bed["cells"]) if ripe(cell, today) and not cell.get("keep")]


# Схема на грядке ----------------------------------------------------------------------------------------------


@dataclass
class Work:
    """Что отделяет грядку от её схемы."""

    dig: list[int] = field(default_factory=list)  # выкопать: стоит на чужом месте
    move: dict[int, Place] = field(default_factory=dict)  # пересадить: куда → откуда
    plant: dict[int, str] = field(default_factory=dict)  # посадить: клетка → культура
    wait: str | None = None  # почему начинать рано

    @property
    def ready(self) -> bool:
        return not self.wait and bool(self.dig or self.move or self.plant)


def scheme_spots(bed: dict) -> dict[int, dict]:
    return {index: spot for index, spot in enumerate((bed.get("scheme") or {}).get("cells") or []) if spot and spot.get("crop")}


def in_place(bed: dict, today: date) -> set[int]:
    """Клетки, где родители уже стоят так, как просит схема."""
    return {
        index
        for index, spot in scheme_spots(bed).items()
        if spot["role"] in PARENTS and parent_kind(bed["cells"][index], today) == (spot["crop"], spot["role"])
    }


def parent_kind(cell: dict | None, today: date) -> tuple[str, str] | None:
    """Культура и сорт спелого родителя."""
    return (cell["crop"], cell["grade"]) if ripe(cell, today) and cell.get("grade") in PARENTS else None


def free_parents(app: App, today: date) -> dict[Place, tuple[str, str]]:
    """Спелые наливные и удивительные, которые не заняты в схеме своей грядки."""
    return {
        (key, index): kind
        for key, bed in all_beds(app).items()
        for index, cell in enumerate(bed["cells"])
        if (kind := parent_kind(cell, today)) and index not in in_place(bed, today)
    }


def scheme_work(app: App, key: str, bed: dict, today: date) -> Work:
    """Сравнивает грядку со схемой. Редкое и то, что игрок решил оставить, никогда не выкапывается."""
    work, spots, cells, done = Work(), scheme_spots(bed), bed["cells"], in_place(bed, today)
    waiting = {index: spot for index, spot in spots.items() if spot["role"] in PARENTS and index not in done}
    lacking, crowded, unpicked = [], False, False
    if waiting:
        # Сначала родители с этой грядки, причём те, что стоят на чужом месте схемы.
        spare = sorted(free_parents(app, today).items(), key=lambda row: (row[0][0] != key, row[0][1] not in spots))
        for index, spot in waiting.items():
            if source := next((at for at, kind in spare if kind == (spot["crop"], spot["role"])), None):
                work.move[index] = source
                spare = [row for row in spare if row[0] != source]
            else:
                lacking.append("наливной" if spot["role"] == "plump" else "удивительный")
    leaving = {index for place, index in work.move.values() if place == key}
    for index, spot in spots.items():
        cell = None if index in leaving else cells[index]
        if index in done or planted(cell) and spot["role"] in SOWN and cell["crop"] == spot["crop"]:
            continue
        if cell and (not planted(cell) or cell.get("keep") or cell.get("grade") in RARE):
            crowded |= index in waiting
            continue
        if ripe(cell, today):
            unpicked = True
        elif cell:
            work.dig.append(index)
        if spot["role"] in SOWN:
            work.plant[index] = spot["crop"]
    swap_places(work, key, spots, cells)
    if lacking:
        work.wait = f"Сначала вырастите родителей: нужен {' и '.join(dict.fromkeys(lacking))}."
    elif crowded:
        work.wait = "Место родителя занято. Подберите схему заново."
    elif unpicked:
        work.wait = "Сначала соберите спелое: оно стоит на местах схемы."
    return work


def swap_places(work: Work, key: str, spots: dict[int, dict], cells: Cells) -> None:
    """Растение с места родителя уходит туда, где родитель стоял, если схема не ждёт там другого."""
    for target, (place, source) in list(work.move.items()):
        if target in work.dig and place == key and (source not in spots or work.plant.get(source) == cells[target]["crop"]):
            work.dig.remove(target)
            work.plant.pop(source, None)
            work.move[source] = (key, target)


# Чтение -------------------------------------------------------------------------------------------------


def cell_view(app: App, cell: dict | None, today: date) -> dict | None:
    if not cell or not planted(cell):
        return cell
    catalog, done, info = app.catalog, ripe(cell, today), crops_of(app)[cell["crop"]]
    passed = age(cell, today)
    grade = cell.get("grade")
    skipped = missed(cell, today)
    odds = rules(catalog).odds(cell["crop"], max(0, info["stages"] - len(skipped)), quality=cell.get("feed") == QUALITY)
    return {
        "crop": cell["crop"],
        "item": catalog.brief(
            rules(catalog).grade_item(cell["crop"], grade or "regular")
            if grade != "radiant"
            else cell.get("item") or rules(catalog).grade_item(cell["crop"], "radiant")
        ),
        "name": info["ru"],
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
        "harvests": info["harvests"],
        "likely": likely_grade(catalog, cell, today) if done else None,
        "odds": odds,
        "part": cell.get("part"),
    }


def bed_view(app: App, key: str, bed: dict, today: date, pair: dict | None) -> dict:
    cells = bed["cells"]
    return {
        "id": key,
        "name": bed["name"],
        "rows": bed["rows"],
        "cols": bed["cols"],
        "cells": [cell_view(app, cell, today) for cell in cells],
        "plants": growing([bed]),
        "dry": sum(dry(cell, today) for cell in cells),
        "ripe": len(gatherable(bed, today)),
        "kept": sum(1 for cell in cells if ripe(cell, today) and cell.get("keep")),
        "next": next_ripe(bed, today),
        "scheme": scheme_view(app, key, bed, today) if bed.get("scheme") else None,
        "pair": pair,
    }


def scheme_view(app: App, key: str, bed: dict, today: date) -> dict:
    work, spots, book = scheme_work(app, key, bed, today), scheme_spots(bed), rules(app.catalog)
    ghosts = {index: book.grade_item(crop, "regular") for index, crop in work.plant.items() if bed["cells"][index] is None}
    ghosts |= {index: book.grade_item(spots[index]["crop"], spots[index]["role"]) for index in work.move if index in spots}
    ghosts |= {
        index: spot["flower"]
        for index, spot in enumerate(bed["scheme"]["cells"])
        if spot and spot.get("flower") and bed["cells"][index] is None
    }
    return {
        "title": bed["scheme"]["title"],
        "goal": bed["scheme"]["goal"],
        "ready": work.ready,
        "wait": work.wait,
        "todo": chores(app, key, work, spots),
        "sows": bool(work.plant),
        "ghosts": {str(index): app.catalog.brief(item) for index, item in ghosts.items()},
        "leave": [*work.dig, *(index for place, index in work.move.values() if place == key)],
    }


def chores(app: App, key: str, work: Work, spots: dict[int, dict]) -> str:
    """Что осталось сделать по схеме, одной строкой."""
    homes = Counter(place for index, (place, _) in work.move.items() if index in spots and spots[index]["role"] in PARENTS)
    swapped = len(work.move) - homes.total()
    parts = [
        f"выкопать {len(work.dig)}" if work.dig else "",
        f"пересадить родителей: {homes[key]}" if homes[key] else "",
        *(f"взять родителей с грядки «{all_beds(app)[place]['name']}»: {homes[place]}" for place in homes if place != key),
        f"на их прежние места перенести {plants(swapped)}" if swapped else "",
        f"посадить {len(work.plant)}" if work.plant else "",
    ]
    text = ", ".join(part for part in parts if part)
    return text[:1].upper() + text[1:]


def grown_pairs(app: App, plots: dict[str, dict], today: date) -> dict[str, dict]:
    """Грядки, с которых можно продолжить путь к сказочному.

    here: пара стоит здесь, apart: второй родитель на другой грядке, half: второго ещё нет.
    """
    level, out, spare = app.settings()["farm_level"], {}, set(free_parents(app, today).values())
    for key, bed in plots.items():
        here = {kind for cell in bed["cells"] if (kind := parent_kind(cell, today))}
        options = []
        for crop, grade in here:
            other = "strange" if grade == "plump" else "plump"
            state = "here" if (crop, other) in here else "apart" if (crop, other) in spare else "half"
            options.append((("here", "apart", "half").index(state), crop, state, other))
        if not options:
            continue
        _, crop, state, other = min(options)
        if state == "half" and (bed.get("scheme") or {}).get("goal") in ("pair", other):
            continue  # второго родителя здесь уже растят
        out[key] = {
            "crop": crop,
            "name": crops_of(app)[crop]["ru"].lower(),
            "state": state,
            "lacks": GOALS[other].lower(),
            "open": level is None or level >= 6,
        }
    return out


def known(app: App, bed: dict) -> dict:
    """После обновления справочника культура может пропасть. Клетка тогда занята, а отметка о растении хранится внутри."""
    farm = crops_of(app)

    def fit(cell: dict | None) -> dict | None:
        cell = (cell or {}).get("lost") or cell
        return {"block": True, "lost": cell} if planted(cell) and cell["crop"] not in farm else cell

    out = {**bed, "cells": [fit(cell) for cell in bed["cells"]]}
    if scheme := bed.get("scheme"):
        fits = [spot if not planted(spot) or spot["crop"] in farm else None for spot in scheme["cells"]]
        out["scheme"] = {**scheme, "cells": fits}
    return out


def growing(beds: Iterable[dict]) -> int:
    return sum(planted(cell) for bed in beds for cell in bed["cells"])


def all_beds(app: App) -> dict[str, dict]:
    rows = sorted(app.store.all("bed").items(), key=lambda row: (row[1].data.get("order", 0), row[0]))
    return {key: known(app, record.data) for key, record in rows}


@router.get("/state")
def state(app: App, query: dict) -> dict:
    today = app.clock().game_day
    plots = all_beds(app)
    pairs = grown_pairs(app, plots, today)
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
        for key, info in book.farm.items()
    ]
    crops.sort(key=lambda row: (not row["seeds"], row["price"] is None, row["item"]["ru"]))
    following = book.levels.get((level or 0) + 1) if level is not None else None
    return {
        "beds": [bed_view(app, key, bed, today, pairs.get(key)) for key, bed in plots.items()],
        "crops": crops,
        "level": level,
        "next_level": {"level": following["level"], "goal": following["goal"]["ru"], "perk": following["perk"]["ru"]}
        if following
        else None,
        "plots": growing(plots.values()),
        "grades": GRADES,
        "fertilizers": [{**app.catalog.brief(item), "have": counts.get(item)} for item in FEEDS],
    }


def wanted(app: App) -> list[dict]:
    """Чего с огорода не хватает целям и карточкам других разделов. Обещанное им общий план уже вычел."""
    day, book, out = app.day(), rules(app.catalog), []

    def ease(fit: tuple[str, str]) -> tuple:
        """Обычный сорт раньше редкого, затем культура, семена которой есть или продаются."""
        info = book.farm[fit[0]]
        return max(1, list(GRADES).index(fit[1])), not day.ctx.counts.get(info["seed"]["id"]), info["seed_price"] is None

    for card in day.cards:
        for need in card.needs if card.module != "farm" and not card.done else ():
            if fits := [book.items[item] for item in need.get("fits") or [need.get("id")] if item in book.items]:
                crop, grade = min(fits, key=ease)
                why = f"{need.get('why') or card.title}, не хватает {need['qty']}."
                out.append({"crop": crop, "grade": "regular" if grade == "stunted" else grade, "qty": need["qty"], "why": why})
    for goal in day.ctx.goals("crop"):
        if goal["id"] in book.items and (left := goal["qty"] - day.ctx.counts.get(goal["id"], 0)) > 0:
            crop, grade = book.items[goal["id"]]
            grade = "regular" if grade == "stunted" else grade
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
    if goal not in GOALS or mode not in MODES or (crop and crop not in crops_of(app)):
        raise UserError("Такой схемы нет.")
    key, today = query.get("bed") or None, app.clock().game_day
    away = Counter(kind for (place, _), kind in free_parents(app, today).items() if place != key)
    common = {
        "goal": goal,
        "mode": mode,
        "crop": crop,
        "seeds": number(query, "seeds", 1, PLOT_LIMIT, None),
        "variant": query.get("variant") or None,
        "away": {name: (away[name, "plump"], away[name, "strange"]) for name, _ in away},
        "elsewhere": growing(bed for place, bed in all_beds(app).items() if place != key),
    }
    if key:
        bed = require_bed(app, key)
        standing = {
            index: {
                "crop": cell["crop"],
                "ripe": ripe(cell, today),
                "grade": cell.get("grade"),
                "keep": cell.get("keep"),
                "lasts": not ripe(cell, today) or lasting(app, cell),
                "age": age(cell, today),
            }
            for index, cell in enumerate(bed["cells"])
            if planted(cell)
        }
        blocked = frozenset(index for index, cell in enumerate(bed["cells"]) if cell and not planted(cell))
        stay = {"1": True, "0": False}.get(query.get("stay"))
        return Request(rows=bed["rows"], cols=bed["cols"], blocked=blocked, standing=standing, stay=stay, marked=True, **common)
    rows, cols = number(query, "rows", 1, MAX_SIDE, 4), number(query, "cols", 1, MAX_SIDE, 6)
    blocked = frozenset(
        int(spot) for spot in str(query.get("blocked") or "").split(",") if spot.isdigit() and int(spot) < rows * cols
    )
    return Request(rows=rows, cols=cols, blocked=blocked, **common)


@router.get("/layout")
def layout(app: App, query: dict) -> dict:
    """Готовая схема под цель. Ничего не меняет."""
    return Planner(farmer(app), layout_request(app, query)).plan()


@router.get("/rare")
def rare(app: App, query: dict) -> dict:
    """Какие сорта уже собраны и к какому идти дальше."""
    book, player, ctx = rules(app.catalog), farmer(app), app.day().ctx
    rows, found, total = [], 0, 0
    for key, crop in book.farm.items():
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
    known = any(entry["known"] or entry["have"] for row in rows for entry in row["grades"])
    return {"rows": rows, "found": found, "total": total, "known": known, "level": player.level, "aim": next_aim(app, player)}


def next_aim(app: App, player: Farmer) -> dict | None:
    """Следующий редкий сорт: готовая пара важнее всего, затем самый доступный из несобранных."""
    level, farm = player.level or 0, crops_of(app)
    if player.level is None or level >= 6:
        pairs = grown_pairs(app, all_beds(app), app.clock().game_day)
        for state in ("here", "apart"):
            if found := next((row for row in pairs.items() if row[1]["state"] == state), None):
                why = "Пара родителей уже выросла: осталось посадить рядом новые ростки."
                return aim_view(app, "dreamcrown", found[1]["crop"], found[0], why)
    order = [("strange", 1), ("plump", 1), ("dreamcrown", 6), ("radiant", 12)]
    if level == 4:  # для пятого уровня нужно собрать наливные
        order[:2] = order[1::-1]
    for grade, need in order:
        if player.level is not None and level < need:
            continue
        if crops := [crop for crop in farm if player.can_get(crop) and player.missing(crop, grade)]:
            crop = max(crops, key=lambda key: ((player.seeds(key) or 0) > 0, -farm[key]["days"]))
            why = {
                "strange": "В шахматном порядке шанс на удивительный сорт есть сразу у двух культур.",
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
    return json.loads(json.dumps(known(app, record.data)))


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
        elif planted(cell) or (cell or {}).get("lost"):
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
    thirsty = [bed["cells"][index] for index in cells if dry(bed["cells"][index], today)]
    for cell in thirsty:
        cell["wet"].append(today.isoformat())
    return len(thirsty)


def plant_cells(app: App, key: str, bed: dict, crops: dict[int, str], today: date, days: int | None = 0) -> None:
    """Сажает культуры в пустые клетки."""
    total = len(crops) + growing((all_beds(app) | {key: bed}).values())
    if total > PLOT_LIMIT:
        raise UserError(f"Больше {PLOT_LIMIT} растений в игре держать нельзя, а получится {total}.")
    for index, crop in crops.items():
        bed["cells"][index] = new_cell(crop, growth_days(app, crop), today, days)


def spend_seeds(app: App, change: Change, crops: dict[int, str]) -> None:
    adjust(app, change, Counter(crops_of(app)[crop]["seed"]["id"] for crop in crops.values()), {})


@router.post("/paint")
def paint(app: App, body: dict) -> dict:
    """Одно действие над несколькими клетками: инструмент и список клеток."""
    key, today, tool = str(body.get("bed")), app.clock().game_day, body.get("tool")
    bed = require_bed(app, key)
    cells = spots(body, bed)
    if tool not in LABELS:
        raise UserError("Такого инструмента нет.")
    with app.store.change(f"{LABELS[tool]}: {bed['name']}", "action") as change:
        if tool == "water":
            touched = water(bed, cells, today)
        elif tool == "plant":
            crop, when = body.get("crop"), body.get("age", "today")
            if crop not in crops_of(app) or when not in AGES:
                raise UserError("Выберите культуру.")
            touched = plant_by_hand(app, change, key, bed, cells, crop, today, AGES[when])
        else:
            touched = retouch(app, change, bed, cells, tool, body, today)
        if not touched:
            raise UserError("Для этих клеток действие не подходит.")
        change.put("bed", key, bed)
    return {"change_id": change.id, "count": touched}


def plant_by_hand(
    app: App, change: Change, key: str, bed: dict, cells: list[int], crop: str, today: date, days: int | None
) -> int:
    """Семена списываются, только если посадка сделана сегодня. Клетка с другой культурой больше не ждёт схемы."""
    fresh = {index: crop for index in cells if bed["cells"][index] is None}
    plant_cells(app, key, bed, fresh, today, days)
    if days == 0:
        spend_seeds(app, change, fresh)
    for index in fresh.keys() & scheme_spots(bed).keys():
        if bed["scheme"]["cells"][index]["crop"] != crop:
            bed["scheme"]["cells"][index] = None
    return len(fresh)


def retouch(app: App, change: Change, bed: dict, cells: list[int], tool: str, body: dict, today: date) -> int:
    touched, spent, returned = 0, Counter(), Counter()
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
        elif tool == "feed" and body.get("item") in FEEDS and body["item"] != cell.get("feed") and not ripe(cell, today):
            spent[body["item"]] += 1
            if cell.get("feed"):  # два удобрения сразу игра не даёт, значит прежняя отметка была ошибкой
                returned[cell["feed"]] += 1
            feed(app, cell, body["item"], today)
        else:
            continue
        touched += 1
    adjust(app, change, spent, returned)
    return touched


def feed(app: App, cell: dict, item: str, today: date) -> None:
    """Удобрение идёт вместе с водой, поэтому клетка становится политой. На грядке действует одно удобрение."""
    if item == SPEED and crops_of(app)[cell["crop"]]["days"] == 1:
        raise UserError("«Суперскорость» не действует на культуры, которые растут один день.")
    if cell.get("feed") == SPEED:
        cell["need"] = min(cell["need"] + 1, growth_days(app, cell["crop"], cell["cut"]))
    if item == SPEED:  # раньше завтрашнего дня урожай не созреет
        cell["need"] = max(age(cell, today) + 1, cell["need"] - 1)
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
    if any(book.items[item][1] in CROWNS for item in got) and (bed.get("scheme") or {}).get("goal") in CROWNS:
        del bed["scheme"]  # родители ушли в сказочный урожай, по этой схеме больше сажать нечего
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
            change.put(
                "stock",
                item,
                {"qty": before.data["qty"] + qty},
                observed_at=before.observed_at,
                source=before.source,
                confidence=sure,
            )
        elif qty:
            change.put("stock", item, {"qty": qty}, confidence=sure)
        if not app.store.data("collect", item).get("caught"):
            change.put("collect", item, {"donated": None, "stars": None, **app.store.data("collect", item), "caught": True})
        if rules(app.catalog).items[item][1] in CROWNS and app.store.get("keep", item) is None:
            change.put("keep", item, {"qty": 1})


@router.post("/sow")
def sow(app: App, body: dict) -> dict:
    """«Посадить по схеме»: игрок сделал на грядке всё, чего не хватало до схемы."""
    key = str(body.get("bed"))
    bed = require_bed(app, key)
    card = next(
        (card for card in app.day().cards if card.kind == "plant" and card.data.get("bed") == key and not card.done), None
    )
    if card is not None and not card.blocked:
        return {"change_id": app.complete(card.id)}
    with app.store.change(f"Посадка: {bed['name']}", "action") as change:
        spend_seeds(app, change, follow_scheme(app, change, key).plant)
    return {"change_id": change.id}


def follow_scheme(app: App, change: Change, key: str) -> Work:
    """Выкапывает лишнее, пересаживает родителей и сажает недостающее. Семена списывает тот, кто вызвал."""
    bed, today = require_bed(app, key), app.clock().game_day
    work = scheme_work(app, key, bed, today)
    if not work.ready:
        raise UserError(work.wait or "По схеме всё уже посажено.")
    beds = {key: bed} | {place: require_bed(app, place) for place, _ in work.move.values() if place != key}
    moved = {target: beds[place]["cells"][index] for target, (place, index) in work.move.items()}
    for place, index in work.move.values():
        beds[place]["cells"][index] = None
    for index in work.dig:
        bed["cells"][index] = None
    for index, cell in moved.items():
        bed["cells"][index] = cell
    for index in in_place(bed, today):
        bed["cells"][index]["keep"] = True
    for place, changed in beds.items():
        change.put("bed", place, changed)
    plant_cells(app, key, bed, work.plant, today)
    change.put("bed", key, bed)
    return work


@router.post("/scheme")
def save_scheme(app: App, body: dict) -> dict:
    """Сохраняет шаг генератора на грядке. Без bed создаёт новую."""
    query = body.get("query") or {}
    request = layout_request(app, query)
    steps = Planner(farmer(app), request).plan()["steps"]
    step = steps[number(body, "step", 0, len(steps) - 1, 0)] if steps else None
    if step is None or not step["plants"] or step["later"] or step["locked"]:
        raise UserError("В этой схеме пока нечего сажать.")
    key = query.get("bed") or uuid.uuid4().hex[:8]
    bed = require_bed(app, key) if query.get("bed") else new_bed(app, "", request.rows, request.cols)
    for index in request.blocked:
        bed["cells"][index] = bed["cells"][index] or {"block": True}
    bed["scheme"] = {
        "title": step["title"],
        "goal": step["goal"],
        "feed": step["fertilizer"]["id"] if step["fertilizer"] else None,
        "cells": [spot if spot and spot["role"] not in ("block", "stay") else None for spot in step["cells"]],
    }
    with app.store.change(f"Схема: {step['title']}") as change:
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
    app, today, cards, plots = ctx.app, ctx.clock.game_day, [], all_beds(ctx.app)
    for key, bed in plots.items():
        for card in (water_card(app, bed, today), harvest_card(app, bed, today), plant_card(app, key, bed, stock, today)):
            if card is not None:
                card.id = free_id(ctx, f"{card.kind}:{key}")
                card.data["bed"] = key
                cards.append(card)
    cards += goal_cards(ctx, stock, plots)
    return Section(cards, {"timers": timers(ctx, plots, today)})


def timers(ctx: Context, plots: dict[str, dict], today: date) -> list[dict]:
    """Когда созреет ближайший урожай. Грядки с одним сроком стоят в одной строке."""
    waiting: dict[int, list[str]] = {}
    for bed in plots.values():
        if (left := next_ripe(bed, today)) is not None:
            waiting.setdefault(left, []).append(bed["name"])
    rows = []
    for left, names in waiting.items():
        others = f" и ещё {count(len(names) - 1, 'грядка', 'грядки', 'грядок')}" if len(names) > 1 else ""
        ripens = ctx.clock.day_start + timedelta(days=left)
        rows.append({"icon": "plant", "at": ripens.isoformat(), "title": f"Созреет: {names[0]}{others}"})
    return rows


def free_id(ctx: Context, base: str) -> str:
    """Вторая посадка за день тоже просит полива, поэтому у повторной карточки свой номер."""
    turn, key = 1, base
    while ctx.is_done(key):
        turn += 1
        key = f"{base}:{turn}"
    return key


def crop_names(app: App, bed: dict, cells: list[int]) -> str:
    counts = Counter(bed["cells"][index]["crop"] for index in cells)
    return ", ".join(f"{crops_of(app)[crop]['ru'].lower()} × {amount}" for crop, amount in counts.most_common())


def water_card(app: App, bed: dict, today: date) -> Card | None:
    cells = [index for index, cell in enumerate(bed["cells"]) if dry(cell, today)]
    if not cells:
        return None
    last = sum(bed["cells"][index]["need"] - age(bed["cells"][index], today) == 1 for index in cells)
    why = [
        f"Растёт: {crop_names(app, bed, cells)}.",
        "Без полива урожай может выйти невзрачным, он вдвое дешевле. Если сегодня дождь или снег, грядки уже политы.",
    ]
    if last:
        why.append(f"Завтра созреет: {plants(last)}.")
    if hungry := unfed(bed, cells, today):
        name = app.catalog.name(bed["scheme"]["feed"])
        why.append(f"По схеме вместе с водой нужно {name[0].lower()}{name[1:]} × {hungry}.")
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


def unfed(bed: dict, cells: list[int], today: date) -> int:
    """Сколько сегодняшних посадок схемы ждут удобрения. Оно одно на урожай, поэтому позже не напоминаем."""
    spots = scheme_spots(bed) if (bed.get("scheme") or {}).get("feed") else {}
    fresh = [index for index in cells if index in spots and spots[index]["role"] in ("grow", "mate", "new")]
    return sum(not bed["cells"][index].get("feed") and age(bed["cells"][index], today) == 0 for index in fresh)


def crop_items(app: App, bed: dict, cells: list[int]) -> list[dict]:
    counts = Counter(bed["cells"][index]["crop"] for index in cells)
    return [
        {"id": rules(app.catalog).grade_item(crop, "regular"), "qty": amount, "role": "crop"}
        for crop, amount in counts.most_common()
    ]


def harvest_card(app: App, bed: dict, today: date) -> Card | None:
    cells = gatherable(bed, today)
    if not cells:
        return None
    again = sum(lasting(app, bed["cells"][index]) for index in cells)
    why = [f"Созрело: {crop_names(app, bed, cells)}."]
    if again:
        why.append(
            f"{count(again, 'растение даст', 'растения дадут', 'растений дадут')} ещё урожай, новый рост начнётся после сбора."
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


def plant_card(app: App, key: str, bed: dict, stock: Stock, today: date) -> Card | None:
    work = scheme_work(app, key, bed, today)
    if not work.ready:
        return None
    seeds, needs, short, unknown = Counter(crops_of(app)[crop]["seed"]["id"] for crop in work.plant.values()), [], [], []
    for seed, qty in seeds.items():
        name, known = app.catalog.name(seed), stock.have(seed) is not None
        got = stock.claim(seed, qty, "farm", f"Схема «{bed['scheme']['title']}»")
        if got < qty:
            why = f"Посадка: {bed['name']}" + ("" if known else ", если семян нет в сумке")
            needs.append({"id": seed, "qty": qty - got, "why": why})
            (short if known else unknown).append(f"{name} × {qty - got}")
    spots = scheme_spots(bed)
    why = [f"Схема: {bed['scheme']['title']}."]
    if work.dig or work.move:
        why.append(f"{chores(app, key, work, spots)}.")
    if unknown:
        why.append(f"Сколько у вас семян, неизвестно. Проверьте сумку: {', '.join(unknown)}.")
    parents = [
        {"id": rules(app.catalog).grade_item(spots[index]["crop"], spots[index]["role"]), "qty": 1, "role": "parent"}
        for index in work.move
        if index in spots and spots[index]["role"] in PARENTS
    ]
    return Card(
        id="",
        module="farm",
        kind="plant",
        title=f"Посадить: {bed['name']}, {plants(len(work.plant))}" if seeds else f"Пересадить по схеме: {bed['name']}",
        why=why,
        minutes=round(2 + (len(work.plant) + len(work.dig) + len(work.move)) / 10, 1),
        value=64,
        route=WHERE,
        items=[{"id": seed, "qty": qty, "role": "seed"} for seed, qty in seeds.items()] or parents,
        spend={seed: qty for seed, qty in seeds.items() if stock.have(seed) is not None},
        needs=needs,
        blocked=f"Не хватает: {', '.join(short)}" if short else None,
        facts=["farm.growth"],
    )


def goal_cards(ctx: Context, stock: Stock, plots: dict[str, dict]) -> list[Card]:
    """Цель на урожай, которой ещё нет ни на грядке, ни в сумке."""
    book, cards = rules(ctx.catalog), []
    started = {cell["crop"] for bed in plots.values() for cell in bed["cells"] if planted(cell)} | {
        spot["crop"] for bed in plots.values() for spot in scheme_spots(bed).values()
    }
    for goal in ctx.goals("crop"):
        if goal["id"] not in book.items:
            continue
        crop, grade = book.items[goal["id"]]
        left = goal["qty"] - (stock.have(goal["id"]) or 0)
        if left <= 0 or crop in started:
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
    elif card.kind == "plant":  # известные семена уже списала карточка
        follow_scheme(app, change, key)
    else:
        bed = require_bed(app, key)
        water(bed, list(range(len(bed["cells"]))), app.clock().game_day)
        change.put("bed", key, bed)


# Пример планеты ---------------------------------------------------------------------------------------------------


def demo(app: App, change: Change) -> None:
    today = app.clock().game_day
    yesterday = (today - timedelta(days=1)).isoformat()

    def plant(crop: str, days: int | None, grade: str | None = None, cut: int = 0) -> dict:
        cell = new_cell(crop, crops_of(app)[crop]["days"], today, days, cut)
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
            "scheme": {"title": "Шахматный порядок: дыня и помидор", "goal": "strange", "feed": QUALITY, "cells": cells},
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
