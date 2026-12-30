"""Сумка: количества, защита запасов и карточка любого предмета."""

from __future__ import annotations

from ..app import App
from ..catalog import KIND_NAMES
from ..store import SOURCES
from ..web import Router, UserError
from .neighbors import taste
from .today import GOAL_TYPES, where

router = Router("bag")
STALE_HOURS = 72
GROUPS = {
    "food": "Блюда",
    "crop": "Урожай",
    "forage": "Находки",
    "critter": "Существа",
    "seed": "Семена",
    "furniture": "Мебель",
    "item": "Прочее",
    "gone": "Нет в новом справочнике",
}


def group_of(item: dict | None) -> str:
    if item is None:
        return "gone"
    if "dish" in item:
        return "food"
    if "crop" in item:
        return "crop"
    if item["kind"] in ("forage", "critter", "furniture"):
        return item["kind"]
    return "seed" if "seed" in (item.get("cat") or "") or "Семена" in item["ru"] else "item"


def require(app: App, key: str) -> None:
    """Предмет известен справочнику либо уже лежит в сумке: после обновления справочника его нельзя потерять."""
    if app.catalog.item(key) is None and app.store.get("stock", key) is None:
        raise UserError("Такого предмета нет в справочнике.")


def row_view(app: App, key: str) -> dict:
    """Запас предмета с пометками: сколько свободно, кому обещано, насколько свежо."""
    day = app.day()
    record, keep = app.store.get("stock", key), app.store.get("keep", key)
    out = {
        **app.catalog.brief(key),
        "qty": record.data["qty"] if record else None,
        "free": day.stock.free(key) if record else None,
        "keep": keep.data.get("qty") if keep else 0,
        "locked": bool(keep),
        "all_locked": bool(keep) and keep.data.get("qty") is None,
        "promised": day.stock.reserved([key]).get(key, []),
    }
    if record:
        out |= {
            "observed_at": record.observed_at,
            "source": SOURCES.get(record.source, record.source),
            "sure": record.confidence >= 0.8,
            "stale": record.age_hours > STALE_HOURS,
        }
    return out


@router.get("/list")
def listing(app: App, query: dict) -> dict:
    rows = [{**row_view(app, key), "group": group_of(app.catalog.item(key))} for key in app.store.all("stock")]
    rows.sort(key=lambda row: (list(GROUPS).index(row["group"]), -(row.get("rarity") or 0), row["ru"]))
    return {"rows": rows, "groups": GROUPS, "value": sum((row.get("sell") or 0) * row["qty"] for row in rows)}


@router.get("/search")
def search(app: App, query: dict) -> dict:
    """Поиск по каталогу. Без текста показывает то, что уже есть в сумке."""
    kinds = {kind for kind in query.get("kinds", "").split(",") if kind} or None
    allow = {key for key in query.get("allow", "").split(",") if key} or None
    limit = min(200, int(query.get("limit") or 40))
    text = query.get("q", "")
    if text.strip():
        found = app.catalog.search(text, kinds, limit, allow)
    else:
        keys = allow or [key for key, row in app.store.all("stock").items() if row.data["qty"] > 0]
        found = [
            app.catalog.brief(key) for key in keys if (item := app.catalog.item(key)) and (not kinds or item["kind"] in kinds)
        ][:limit]
    counts = app.day().ctx.counts
    people = [person for person in app.catalog.people(text) if query.get("people")]
    return {"items": [{**item, "qty": counts.get(item["id"])} for item in found], "people": people}


def goal_of(app: App, key: str, item: dict) -> dict | None:
    """Какой целью может стать предмет и поставлена ли она. None: цели из него не выйдет."""
    kind = next((name for name in ("dish", "flower", "crop") if name in item), item["kind"])
    kind = "item" if kind == "forage" else kind
    if kind not in GOAL_TYPES:
        return None
    goals = app.store.all("goal").items()
    mine = next(((goal, row.data["qty"]) for goal, row in goals if row.data["type"] == kind and row.data["id"] == key), (None, 0))
    return {"type": kind, "goal": mine[0], "qty": mine[1]}


@router.get("/item")
def item_card(app: App, query: dict) -> dict:
    """Всё о предмете на одной карточке."""
    key = query.get("id", "")
    require(app, key)
    catalog = app.catalog
    item = catalog.item(key) or {"kind": "unknown"}
    likes = {"loved": [], "liked": [], "disliked": [], "unsure": []}
    for person in catalog.neighbors.values() if key in catalog.items else ():
        if person["role"] == "neighbor" and (mood := taste(catalog, person["id"], key).mood) in likes:
            likes[mood].append(catalog.neighbor_brief(person["id"]))
    uses = [catalog.brief(use) | {"dish": "dish" in catalog.items[use]} for use in catalog.used_in.get(key, ())]
    collect = app.store.get("collect", key)
    return {
        "item": row_view(app, key),
        "kind": KIND_NAMES.get(item["kind"]),
        "desc": item.get("desc"),
        "sell": item.get("sell"),
        "where": where(app, key),
        "link": catalog.link(key),
        "likes": likes,
        "dishes": [use for use in uses if use["dish"]],
        "crafts": [use for use in uses if not use["dish"]],
        "made_by": catalog.brief(catalog.made_by[key]) if key in catalog.made_by else None,
        "dish": item.get("dish"),
        "goal": goal_of(app, key, item),
        "collect": collect.data if collect else None,
        "facts": {
            name: item[name]
            for name in ("habitat_name", "zone", "shadow", "stars", "seasons", "spawn", "exhibit", "grows_on", "how")
            if item.get(name)
        },
    }


@router.post("/set")
def set_count(app: App, body: dict) -> dict:
    """Точное количество, которое игрок видит в игре. null: снова неизвестно."""
    key, qty = str(body.get("id")), body.get("qty")
    require(app, key)
    if qty is not None and not (isinstance(qty, int) and 0 <= qty <= 99999):
        raise UserError("Количество должно быть от 0 до 99 999.")
    with app.store.change(f"{app.catalog.name(key)}: {'неизвестно' if qty is None else qty}") as change:
        if qty is None:
            change.delete("stock", key)
        else:
            change.put("stock", key, {"qty": qty})
    return {"change_id": change.id}


@router.post("/keep")
def keep(app: App, body: dict) -> dict:
    """Защита запаса. qty: сколько не тратить, null: не тратить совсем, 0: снять защиту."""
    key, qty = str(body.get("id")), body.get("qty")
    require(app, key)
    with app.store.change(f"Защита: {app.catalog.name(key)}") as change:
        if qty == 0:
            change.delete("keep", key)
        else:
            change.put("keep", key, {"qty": qty})
    return {"change_id": change.id}
