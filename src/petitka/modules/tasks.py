"""Ежедневные вехи, история Снежного сезона и досуг на Галактическом базаре."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import TYPE_CHECKING

from ..web import Router, UserError
from .today import facts
from .travel import SNOW_ENDS, SNOW_ZONE

if TYPE_CHECKING:
    from ..app import App
    from ..catalog import Catalog

router = Router("tasks")
SELFIES = {
    "Take a selfie with Civilla": "Сделайте селфи с Сибиллой",
    "Take a selfie with Aleo": "Сделайте селфи с Алео",
    "Take a selfie with Goodman": "Сделайте селфи с Гудманом",
}


def _text(value: dict | str) -> str:
    if isinstance(value, dict):
        return value.get("ru") or value["en"]
    return SELFIES.get(value, value)


def _task(group: str, row: dict, marks: dict) -> dict:
    task = row.get("title") or row["task"]
    goal = row.get("goal") or task
    key = f"{group}:{goal.get('en') if isinstance(goal, dict) else goal}"
    return {"id": key, "name": _text(goal), "title": _text(task), "done": marks.get(key) is True}


def _sets(catalog: Catalog, marks: dict) -> list:
    sets = []
    for section in ("footprints", "footprints-starter"):
        groups = defaultdict(list)
        for row in catalog.table("daily-tasks", section):
            groups[row["set"]].append(row)
        for number, rows in groups.items():
            group = f"{section}.{number}"
            fixed = [_task(group, row, marks) for row in rows if not row.get("note")]
            variants = [_task(group, row, marks) for row in rows if row.get("note")]
            # В наборе 8 дают только одно задание на изготовление из трёх.
            for variant in variants or [None]:
                sets.append(
                    {
                        "id": variant["id"] if variant else group,
                        "number": number,
                        "starter": section == "footprints-starter",
                        "rows": [*fixed, variant] if variant else fixed,
                    }
                )
    return sets


def _reward(row: dict) -> str:
    return ", ".join(_text(part["name"]) + (f" ×{part['qty']}" if part.get("qty", 1) > 1 else "") for part in row["reward"])


def _journal(app: App) -> dict:
    clock, catalog = app.clock(), app.catalog
    period = f"{clock.game_day}|tasks|{clock.server}"
    daily = app.store.data("day", period)
    kept = app.store.data("quests", clock.server)
    sets = _sets(catalog, daily)
    active = next((s["id"] for s in sets if s["id"] == daily.get("choice")), None)
    return {
        "period": period,
        "server": clock.server,
        "reset": clock.next_reset.isoformat(),
        "active": datetime.fromisoformat(facts()["facts"]["time.snow-season"]["value"]["start"]) <= clock.now < SNOW_ENDS,
        "end": SNOW_ENDS.isoformat(),
        "sets": sets,
        "choice": active,
        "mingle": [
            _task("mingle", row, daily) | {"jelly": row["reward"][0]["qty"]} for row in catalog.table("daily-tasks", "mingle")
        ],
        "first": [_task("first", row, kept) for row in catalog.table("daily-tasks", "bazaar-first-tasks")],
        "story": [
            _task("snowfall", row, kept) | {"chapter": f"{_text(row['part'])} · Глава {row['chapter']}"}
            for row in catalog.table("season-of-snowfall", "story")
        ],
    }


@router.get("/list")
def listing(app: App, query: dict) -> dict:
    catalog = app.catalog
    marks = app.store.all("collect")
    seasonal = {key for isle in catalog.islets.values() if isle["zone"] == SNOW_ZONE for key in isle["creatures"]}
    creatures = [
        catalog.brief(key) | {"caught": key in marks and marks[key].data.get("caught") is True}
        for key in seasonal
        if (item := catalog.item(key)) and item.get("zone")
    ]
    return _journal(app) | {
        "creatures": sorted(creatures, key=lambda row: row["ru"]),
        "milestones": [
            {"count": row["entries"], "reward": _reward(row)} for row in catalog.table("season-of-snowfall", "omnidex")
        ],
        "prizes": [
            {"count": row["count"], "reward": _reward(row)} for row in catalog.table("daily-tasks", "bazaar-first-rewards")
        ],
    }


def _current(app: App, body: dict) -> dict:
    journal = _journal(app)
    if journal["period"] != body.get("period"):
        raise UserError("Сменился день или сервер. Проверьте новый список.")
    return journal


@router.post("/choose")
def choose(app: App, body: dict) -> dict:
    journal = _current(app, body)
    choice = body.get("choice")
    if not any(group["id"] == choice for group in journal["sets"]):
        raise UserError("Выберите набор вех из журнала.")
    with app.store.change("Вехи на сегодня") as change:
        change.merge("day", journal["period"], choice=choice)
    return {"change_id": change.id}


@router.post("/mark")
def mark(app: App, body: dict) -> dict:
    journal = _current(app, body)
    selected = next((s["rows"] for s in journal["sets"] if s["id"] == journal["choice"]), [])
    daily = {r["id"]: r for r in selected + journal["mingle"]}
    permanent = {r["id"]: r for r in journal["first"] + journal["story"]}
    key, on = body.get("id"), body.get("on")
    if not isinstance(key, str) or not isinstance(on, bool) or (key not in daily and key not in permanent):
        raise UserError("Задание изменилось. Проверьте список.")
    kind, scope = ("day", journal["period"]) if key in daily else ("quests", journal["server"])
    with app.store.change((daily.get(key) or permanent[key])["name"]) as change:
        change.merge(kind, scope, **{key: on})
    return {"change_id": change.id}
