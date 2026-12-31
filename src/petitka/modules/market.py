"""Чужие магазины, прилавки и закупочные цены. Запасы и цены своей планеты остаются у игрока."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import TYPE_CHECKING

import httpx

from .. import market_history
from ..catalog_build import AGENT, API
from ..clock import SERVERS
from ..web import Router, UserError

if TYPE_CHECKING:
    from ..app import App
    from ..catalog import Catalog

router = Router("market")
MARKET = f"{API}/market"
RACKS = "https://glennsgoods.com/data/racks.js"
REGIONS = {"europe": ("eu", "EUR"), "america": ("us", "USA"), "asia": ("asia", "ASIA"), "tw_hk_mo": ("cht", "THM")}
PAGE = 12
FEED_LIMIT = 8 * 1024 * 1024


def api_server(server: str) -> str:
    return "tw" if server == "tw_hk_mo" else server


def _time(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if not stamp.tzinfo:
        raise ValueError
    return stamp


def _amount(value: object) -> bool:
    return type(value) is int and 0 < value <= 999_999_999


def _code(server: str, value: str) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(REGIONS[server][1] + r"-[A-Z0-9]{8}", value))


def _get(url: str, **params: str | int) -> dict:
    content = bytearray()
    with httpx.stream("GET", url, params=params, timeout=12, headers={"User-Agent": AGENT}) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes(128 * 1024):
            if len(content) + len(chunk) > FEED_LIMIT:
                raise ValueError
            content.extend(chunk)
    if url == RACKS:
        # Статический файл содержит присваивание. Читаем только JSON, без выполнения скрипта.
        prefix, sep, payload = content.decode("utf-8").partition("=")
        if not sep or prefix.strip() != "window.RACKS":
            raise ValueError
        return json.loads(payload.strip().removesuffix(";"))
    return json.loads(content)


@dataclass
class _Snapshot:
    lock: threading.Lock = field(default_factory=threading.Lock)
    data: dict | None = None
    checked: datetime | None = None
    failed: bool = False

    def read(self, fetch: Callable[[], dict], now: datetime, refresh: bool, ttl: int) -> dict:
        with self.lock:
            delay = 5 if refresh else 30 if self.failed else ttl
            if not self.checked or (now - self.checked).total_seconds() >= delay:
                try:
                    self.data = fetch()
                    self.failed = False
                except (httpx.HTTPError, AttributeError, ValueError, TypeError, KeyError, OverflowError, OSError, RecursionError):
                    self.failed = True
                self.checked = now
            if self.data is None:
                raise UserError("Не удалось получить цены. Проверьте подключение или откройте доску на сайте.")
            return {**self.data, "stale": self.failed}


class Boards:
    """Главное окно и панель делят один снимок. Списки продавцов нужны только для открытых товаров."""

    def __init__(self) -> None:
        self.snapshot = lru_cache(maxsize=48)(lambda key: _Snapshot())


def _offers(rows: list, server: str, selling: bool, now: datetime) -> list:
    by_code = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        code, price = row.get("starCode"), row.get("price")
        if not _code(server, code) or not _amount(price):
            continue
        try:
            until, at = _time(row["until"]), _time(row["savedAt"])
        except (KeyError, TypeError, ValueError):
            continue
        if until <= now or until <= at:
            continue
        previous = by_code.get(code)
        if previous and _time(previous["at"]) > at:
            continue
        by_code[code] = {
            "code": code,
            "price": price,
            "name": str(row.get("name") or "")[:64],
            "at": at.isoformat(),
            "until": until.isoformat(),
        }
    return sorted(by_code.values(), key=lambda o: (-o["price"] if selling else o["price"], -_time(o["at"]).timestamp()))


def _board(catalog: Catalog, server: str, now: datetime) -> dict:
    data = _get(f"{MARKET}/board", server=api_server(server), shopLimit=2000, langs="rus,eng")
    if data["server"] != api_server(server):
        raise ValueError
    result = {}
    for section in ("crops", "shop"):
        selling = section == "crops"
        until = _time(data[section + "Until"])
        rows = []
        for entry in data[section]:
            if selling and not entry.get("wanted"):
                continue
            key = entry["entity"]["id"] if selling else entry["id"]
            item = catalog.brief(key)
            if item["kind"] == "unknown":
                names = entry["name"]
                item = {"id": key, "ru": names.get("rus") or names["eng"], "en": names["eng"], "kind": entry.get("kind", "crop")}
            price = entry.get("best")
            if not _amount(price) or not _amount(entry["planets"]):
                continue
            row = {"id": entry["id"], "item": item, "price": price, "planets": entry["planets"]}
            if selling:
                offers = _offers(entry["offers"], server, True, now)
                best = next((o for o in offers if o["price"] == price), None)
                if best:
                    row.update(code=best["code"], code_until=best["until"])
                row.update(low=entry.get("min"), high=entry.get("max"))
            rows.append(row)
        result[section] = {
            "rows": rows,
            "until": until.isoformat(),
            "at": _time(data["now"]).isoformat(),
            "planets": data["planets" if selling else "shopPlanets"],
        }
        if not selling and _amount(data.get("shopItems")) and data["shopItems"] > len(rows):
            result[section]["partial"] = True
    return result


def _racks(catalog: Catalog) -> dict:
    data = _get(RACKS)
    result = {}
    for server, (region, _) in REGIONS.items():
        if region not in data:
            continue
        feed = data[region]
        at = datetime.fromtimestamp(feed["checked"], UTC)
        rows = []
        for entry in feed["items"]:
            codes = list(dict.fromkeys(code for code in entry.get("codes", []) if _code(server, code)))
            if not codes or not _amount(entry["price"]) or not _amount(entry["n"]):
                continue
            name = entry["name"]
            key = catalog.by_name(name)
            item = catalog.brief(key) if key else {"id": str(entry["id"]), "ru": name, "en": name, "kind": "item"}
            rows.append({"id": str(entry["id"]), "item": item, "price": entry["price"], "planets": entry["n"], "codes": codes})
        result[server] = {"rows": rows, "at": at.isoformat(), "until": None, "planets": feed["racks"]}
    if not result:
        raise ValueError
    return result


def _region(body: dict) -> str:
    server = body.get("server")
    if not isinstance(server, str) or server not in REGIONS:
        raise UserError("Укажите игровой сервер.")
    return server


@router.get("/regions")
def regions(app: App, query: dict) -> dict:
    return {"home": app.settings()["server"], "names": {key: name for key, (name, _) in SERVERS.items()}}


@router.get("/history")
def history(app: App, query: dict) -> dict:
    server, section, item = _region(query), query.get("section"), query.get("item")
    if section not in ("shop", "racks", "crops"):
        raise UserError("Такой доски нет.")
    if item is not None and (not isinstance(item, str) or not 1 <= len(item) <= 128):
        raise UserError("Выберите товар на доске.")
    return market_history.read(app, server, section, item)


@router.post("/board", waits=True)
def board(app: App, body: dict) -> dict:
    server, section = _region(body), body.get("section")
    now, refresh = app.clock().now, body.get("refresh") is True
    demo = app.is_demo
    catalog = app.catalog
    if section == "racks":
        snapshot = app.boards.snapshot(("racks", catalog.version))
        data = snapshot.read(lambda: _racks(catalog), now, refresh, 300)
        if server not in data or now - _time(data[server]["at"]) >= timedelta(days=1):
            raise UserError("На этом сервере нет свежих данных о прилавках. Откройте торговлю на Gameta.")
        result = data[server]
    elif section in ("crops", "shop"):
        snapshot = app.boards.snapshot((server, catalog.version))
        data = snapshot.read(lambda: _board(catalog, server, now), now, refresh, 60)
        result = data[section]
        if _time(result["until"]) <= now:
            raise UserError("На сервере сменились цены. Ждём новый список с доски.")
        if section == "crops":
            result = {**result, "rows": [r for r in result["rows"] if not r.get("code") or _time(r["code_until"]) > now]}
    else:
        raise UserError("Такой доски нет.")
    if not demo and not data["stale"]:
        market_history.record(app, server, section, result, now)
    return {**result, "stale": data["stale"], "server": server, "section": section}


@router.post("/offers", waits=True)
def offers(app: App, body: dict) -> dict:
    server, section = _region(body), body.get("section")
    item, offset = body.get("item"), body.get("offset", 0)
    if section not in ("shop", "crops") or not isinstance(item, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", item):
        raise UserError("Выберите товар на доске.")
    if type(offset) is not int or not 0 <= offset <= 100_000:
        raise UserError("Такой страницы нет.")
    now = app.clock().now

    def fetch() -> dict:
        data = _get(f"{MARKET}/offers", server=api_server(server), item=item, offset=offset, limit=PAGE)
        if data["item"] != item or data["server"] != api_server(server):
            raise ValueError
        following = data.get("next")
        if following is not None and (type(following) is not int or following <= offset):
            raise ValueError
        return {
            "offers": _offers(data["offers"], server, section == "crops", now),
            "next": following,
            "complete": data.get("complete") is True,
            "at": _time(data["now"]).isoformat(),
        }

    snapshot = app.boards.snapshot((server, section, item, offset))
    result = snapshot.read(fetch, now, body.get("refresh") is True, 60)
    result["offers"] = [o for o in result["offers"] if _time(o["until"]) > now]
    return result
