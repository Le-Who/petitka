"""«Сегодня»: общий план, отметки выполненного, отмена и цели."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict
from functools import cache
from pathlib import Path

from .. import news, reminders, words
from ..app import App
from ..clock import SERVERS
from ..plan import Card, adjust, pick
from ..web import Router, UserError

router = Router("today")
FACTS = Path(__file__).parents[1] / "data" / "mechanics.json"
GOAL_TYPES = {"dish": "блюдо", "flower": "цветок", "crop": "урожай", "critter": "существо", "item": "предмет"}


@cache
def facts() -> dict:
    book = json.loads(FACTS.read_text(encoding="utf-8")) if FACTS.is_file() else {"facts": []}
    return {**book, "facts": {fact["id"]: fact for fact in book["facts"]}}


def card_view(app: App, card: Card) -> dict:
    view = {**asdict(card), "stamp": card.stamp}
    view["items"] = [{**row, "item": app.catalog.brief(row["id"])} for row in card.items]
    view["needs"] = [{**row, "name": app.catalog.name(row["id"]) if row.get("id") else row["group"]} for row in card.needs]
    shown = next(iter(card.gain), None) if card.kind == "cook" else card.items[0]["id"] if card.items else None
    view["face"] = app.catalog.brief(shown) if shown else None
    if card.person:
        view["person"] = app.catalog.neighbor_brief(card.person)
    return view


def shopping_view(app: App) -> list[dict]:
    day, rows = app.day(), []
    bought = app.store.data("day", f"{day.ctx.clock.game_day.isoformat()}|shopping").get("got", [])
    for row in day.shopping():
        key = row["id"] or row["group"]
        fits = [app.catalog.brief(fit) for fit in row["fits"]]
        item = (
            app.catalog.brief(row["id"])
            if row["id"]
            else {"id": fits[0]["id"], "ru": row["group"], "kind": fits[0]["kind"], "icon": fits[0].get("icon")}
            if fits
            else {"id": key, "ru": key, "kind": "item"}
        )
        rows.append(
            {
                "key": key,
                "item": item,
                "group": row["group"],
                "fits": fits,
                "qty": row["qty"],
                "why": row["why"],
                "where": where(app, row["id"]) if row["id"] else None,
                "got": key in bought,
            }
        )
    return sorted(rows, key=lambda row: (row["got"], row["item"]["ru"]))


PLACES = ("how", "picked_from", "grown_from", "grows_on", "dropped_by", "habitat_name")


def where(app: App, item_id: str) -> str | None:
    """Одна строка о том, где взять предмет."""
    item = app.catalog.item(item_id) or {}
    if sources := item.get("sources"):
        first = sources[0]
        cost = f", {words.price(first['price'], first.get('currency'))}" if first.get("price") else ""
        return f"{first['label']}{cost}" if first.get("label") else None
    if item_id in app.catalog.made_by:
        return "Можно изготовить"
    text = next((item[key] for key in PLACES if item.get(key)), "")
    text = re.sub(r"^Рекоменд\w+: ", "", text)
    text = re.sub(r"(\d+) (Монетка|Веха)\b", lambda found: words.price(int(found[1]), found[2]), text)
    # Нескольких строк нет в русской версии каталога, английскую подсказку лучше не показывать.
    return text[0].upper() + text[1:] if re.search("[а-яё]", text) else None


@router.get("/state")
def state(app: App, query: dict) -> dict:
    """Лёгкие сведения для оболочки: пример или своя планета, метки в меню, тема."""
    settings = app.settings()
    badges: dict[str, int] = {}
    if settings["onboarded"] or app.is_demo:
        for card in app.day().cards:
            if not card.done and not card.blocked and card.daily:
                badges[card.module] = badges.get(card.module, 0) + 1
        badges["import"] = app.modules["imports"].pending(app)
    return {
        "demo": app.is_demo,
        "onboarded": settings["onboarded"],
        "theme": settings["theme"],
        "badges": badges,
        "desktop": app.desktop is not None,
        "codes_next": app.code_feed.next_check.isoformat(),
    }


@router.get("/plan")
def plan(app: App, query: dict) -> dict:
    day, settings = app.day(), app.settings()
    minutes = settings["minutes"] if query.get("minutes") in (None, "") else int(query["minutes"])
    now, later = pick(day.cards, minutes or None)
    cards = day.cards
    return {
        "clock": day.ctx.clock.view(),
        "minutes": minutes,
        "demo": app.is_demo,
        "now": [card_view(app, card) for card in now],
        "later": [card_view(app, card) for card in later],
        "blocked": [card_view(app, card) for card in cards if card.blocked and not card.done],
        "done": done_view(app),
        "shopping": shopping_view(app),
        "residents": [
            {**app.catalog.neighbor_brief(key), "bond": row.data.get("bond")}
            for key, row in app.store.all("neighbor").items()
            if row.data.get("home") and key in app.catalog.neighbors
        ],
        "freshness": freshness(app),
        "goals": goals(app),
        "pinned": pinned(app),
        "broken": day.broken,
    }


def done_view(app: App) -> list[dict]:
    rows = sorted(app.day().ctx.done.items(), key=lambda row: row[1].observed_at)
    return [
        {
            "id": key,
            "title": row.data["title"],
            "kind": row.data["kind"],
            "module": row.data["module"],
            "person": app.catalog.neighbor_brief(row.data["person"]) if row.data.get("person") in app.catalog.neighbors else None,
        }
        for key, row in rows
    ]


def freshness(app: App) -> dict:
    """Насколько свежи данные, на которых построен план."""
    stock = app.store.all("stock")
    newest = max((row.observed_at for row in stock.values() if row.source != "action"), default=None)
    return {
        "stock": len(stock),
        "observed_at": newest,
        "doubtful": sum(row.confidence < 0.8 for row in stock.values()),
        "neighbors": len(app.store.all("neighbor")),
        "collect": len(app.store.all("collect")),
    }


@router.post("/done")
def done(app: App, body: dict) -> dict:
    return {"change_id": app.complete(str(body.get("id")), body.get("extra"), body.get("seen"))}


@router.post("/undone")
def undone(app: App, body: dict) -> dict:
    """Снимает отметку и возвращает потраченное, даже если те же запасы успели потратить на что-то ещё."""
    key = f"{app.clock().game_day.isoformat()}|{body.get('id')}"
    record = app.store.get("done", key)
    if record is None:
        raise UserError("Отметки уже нет.")
    if _undo(app, record.data.get("change", ""))["status"] == "missing":
        _undo_restored(app, key, record.data)
    return {}


def _undo(app: App, change_id: str) -> dict:
    result = app.store.undo(change_id)
    if result["status"] == "spent":
        names = ", ".join(app.catalog.name(item) for item in result["items"])
        raise UserError(f"Полученное уже потрачено: {names}. Сначала отмените более позднее действие.")
    return result


def _undo_restored(app: App, key: str, mark: dict) -> None:
    """Отметка пришла из копии, а журнала изменений в копии нет. Запас, который после неё пересчитали, уже верен."""

    def untouched(moved: dict[str, int]) -> dict[str, int]:
        rows = {item: app.store.get("stock", item) for item in moved}
        return {item: qty for item, qty in moved.items() if not rows[item] or rows[item].observed_at <= mark["at"]}

    with app.store.change("Снята отметка", "action") as change:
        change.delete("done", key)
        adjust(app, change, untouched(mark["gain"]), untouched(mark["spend"]))


@router.post("/got")
def got(app: App, body: dict) -> dict:
    """Галочка в списке покупок на сегодня."""
    key = f"{app.clock().game_day.isoformat()}|shopping"
    ticked = [row for row in app.store.data("day", key).get("got", []) if row != body["key"]]
    if body.get("on"):
        ticked.append(body["key"])
    with app.store.change("Список покупок") as change:
        change.put("day", key, {"got": ticked})
    return {}


@router.post("/undo")
def undo(app: App, body: dict) -> dict:
    result = _undo(app, str(body.get("change_id")))
    if result["status"] == "missing":
        raise UserError("Это изменение уже не найти.")
    if result["kept"] and not result["restored"]:
        raise UserError("Эти данные уже изменились позже. Отмена их не тронула.")
    if result["kept"]:
        names = [name for row in result["kept"] if (name := _title(app, row["kind"], row["key"]))]
        more = f" и ещё {len(names) - 3}" if len(names) > 3 else ""
        what = f": {', '.join(names[:3])}{more}" if names else ""
        result["note"] = f"Отменено, кроме того, что изменилось позже{what}"
    return result


def _title(app: App, kind: str, key: str) -> str | None:
    """Как назвать запись в сообщении игроку."""
    if kind in ("plot", "bed"):
        return f"«{app.store.data(kind, key).get('name') or 'без названия'}»"
    return app.catalog.name(key) if app.catalog.item(key) or key in app.catalog.neighbors else None


@router.get("/welcome")
def welcome(app: App, query: dict) -> dict:
    """Данные первого запуска."""
    from .settings import icon_names

    homes = app.store.all("neighbor")
    people = [
        {**app.catalog.neighbor_brief(key), "home": bool(homes[key].data.get("home")) if key in homes else False}
        for key, person in app.catalog.neighbors.items()
        if person["role"] == "neighbor"
    ]
    return {
        "settings": app.settings(),
        "clock": app.clock().view(),
        "people": people,
        "servers": [[key, name] for key, (name, _) in SERVERS.items()],
        "missing": len(app.icons.missing(icon_names(app))),
    }


@router.post("/resident")
def resident(app: App, body: dict) -> dict:
    """Отметка первого запуска: сосед живёт на планете."""
    person = app.catalog.neighbors.get(str(body.get("id")))
    if person is None:
        raise UserError("Такого соседа нет в справочнике.")
    with app.store.change(f"{person['ru']}: {'живёт здесь' if body.get('home') else 'не живёт здесь'}") as change:
        change.merge("neighbor", person["id"], home=bool(body.get("home")))
    return {"change_id": change.id}


@router.get("/news")
def game_now(app: App, query: dict) -> dict:
    planners = app.day().sections.values()
    ripening = [timer for section in planners for timer in section.data.get("timers", ())]
    checked, source = app.code_feed.current(app.catalog)
    return {
        "timers": sorted(news.timers(app.clock()) + ripening, key=lambda timer: timer["at"])[:5],
        "codes": news.codes(app, source),
        "codes_checked": checked is not None,
        "events": news.events(app),
        "deadlines": reminders.deadlines(app),
        "updated": checked.isoformat() if checked else app.catalog.version,
    }


@router.post("/codes/refresh")
def refresh_codes(app: App, body: dict) -> dict:
    if body.get("auto") and app.clock().now < app.code_feed.next_check:
        return {}
    return app.jobs.start("codes", "Промокоды", app.code_feed.refresh)


@router.post("/code")
def use_code(app: App, body: dict) -> dict:
    code = body.get("code")
    marks = {key: body[key] for key in ("used", "copied") if key in body}
    if not isinstance(code, str) or not news.CODE.fullmatch(code):
        raise UserError("Неверный промокод.")
    if not marks or not all(type(value) is bool for value in marks.values()):
        raise UserError("Не удалось прочитать отметку промокода.")
    before = app.store.data("code", code)
    if all(before.get(key, False) == value for key, value in marks.items()):
        return {}
    with app.store.change("Промокод", quiet="used" not in marks) as change:
        change.merge("code", code, **marks)
    return {"change_id": change.id} if "used" in marks else {}


@router.get("/facts")
def fact_book(app: App, query: dict) -> dict:
    return facts()


@router.get("/job")
def job(app: App, query: dict) -> dict:
    return app.jobs.state.get(query.get("key", ""), {})


def goals(app: App) -> list[dict]:
    rows = sorted(app.store.all("goal").items(), key=lambda row: row[1].observed_at)
    return [{"goal": key, **row.data, "item": app.catalog.brief(row.data["id"])} for key, row in rows]


@router.post("/goal")
def add_goal(app: App, body: dict) -> dict:
    """Цель игрока: приготовить, вывести, вырастить, поймать или собрать."""
    kind, item, qty = body.get("type"), body.get("id"), int(body.get("qty") or 1)
    if kind not in GOAL_TYPES or app.catalog.item(str(item)) is None or not 1 <= qty <= 999:
        raise UserError("Не получилось добавить цель.")
    goals = app.store.all("goal")
    same = next((key for key, row in goals.items() if row.data["type"] == kind and row.data["id"] == item), None)
    placed = goals[same].observed_at if same else None  # другое количество не меняет очередь за продуктами
    with app.store.change(f"Цель: {app.catalog.name(item)}") as change:
        change.put("goal", same or uuid.uuid4().hex[:10], {"type": kind, "id": item, "qty": qty}, observed_at=placed)
    return {"change_id": change.id}


@router.post("/goal/remove")
def remove_goal(app: App, body: dict) -> dict:
    key = str(body.get("goal"))
    with app.store.change("Цель убрана") as change:
        change.delete("goal", key)
        if app.store.data("pin", "panel").get("goal") == key:
            change.delete("pin", "panel")
    return {"change_id": change.id}


def _valid_counter(data: dict) -> bool:
    current, target = data.get("current"), data.get("target")
    return (
        isinstance(data.get("name"), str)
        and 0 < len(data["name"].strip()) <= 40
        and type(current) is int
        and type(target) is int
        and 0 <= current <= target <= 99999
        and target > 0
    )


def pinned(app: App) -> dict | None:
    """Число из сумки, пока цель в плане, или отдельный счётчик без списания запасов."""
    data = app.store.data("pin", "panel")
    if not isinstance(data.get("id"), str):
        return None
    if "goal" not in data:
        return data if _valid_counter(data) else None
    goal = app.store.data("goal", str(data["goal"]))
    item, qty = goal.get("id"), goal.get("qty")
    if not isinstance(item, str) or not app.catalog.item(item) or type(qty) is not int or qty < 1:
        return None
    count = app.store.data("stock", item).get("qty", 0)
    if goal.get("type") == "critter" and app.store.data("collect", item).get("caught"):
        count = max(1, count)
    return {**data, "name": app.catalog.name(item), "target": qty, "current": min(qty, count)}


@router.post("/pin")
def pin(app: App, body: dict) -> dict:
    if "goal" in body:
        key = str(body["goal"])
        if not app.store.get("goal", key):
            raise UserError("Такой цели уже нет в плане.")
        data = {"goal": key}
    elif _valid_counter(body):
        data = {"name": body["name"].strip(), "current": body["current"], "target": body["target"]}
    else:
        raise UserError("Назовите цель, укажите количество от 1 до 99 999 и сколько уже собрано.")
    with app.store.change("Цель на панели") as change:
        change.put("pin", "panel", {**data, "id": change.id})
    return {"change_id": change.id, "pinned": pinned(app)}


def _active_pin(app: App, body: dict) -> dict:
    data = pinned(app)
    if not data or data["id"] != body.get("id"):
        raise UserError("Цель на панели уже сменилась.")
    return data


@router.post("/pin/step")
def pin_step(app: App, body: dict) -> dict:
    data = _active_pin(app, body)
    step = body.get("step")
    if "goal" in data or type(step) is not int or step not in (-1, 1):
        raise UserError("Менять можно только ручной счётчик, по одному за нажатие.")
    count = data["current"] + step
    if not 0 <= count <= data["target"]:
        return {"pinned": data}
    with app.store.change(f"Цель на панели · {data['name']}") as change:
        change.merge("pin", "panel", current=count)
    return {"change_id": change.id, "pinned": pinned(app)}


@router.post("/pin/remove")
def unpin(app: App, body: dict) -> dict:
    _active_pin(app, body)
    with app.store.change("Цель откреплена") as change:
        change.delete("pin", "panel")
    return {"change_id": change.id}
