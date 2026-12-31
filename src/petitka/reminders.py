"""Промокоды и последние дни сезона, пока Петитка запущена, в том числе свёрнутой."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from . import market_history, news
from .modules import market, travel
from .web import UserError

if TYPE_CHECKING:
    from .app import App

log = logging.getLogger("petitka")
WEEK = timedelta(days=7)
DAY = timedelta(days=1)


def _missing(app: App, key: str) -> bool:
    marks = app.store.data("collect", key)
    return not (marks.get("caught") or marks.get("donated") or app.store.data("stock", key).get("qty"))


def _home(app: App) -> Iterator[dict]:
    clock = app.clock()
    season = clock.season
    if season not in travel.SEASON_ORDER:
        return
    following = travel.SEASON_ORDER[(travel.SEASON_ORDER.index(season) + 1) % len(travel.SEASON_ORDER)]
    home = travel.home_place(app.catalog, app.store, clock)
    planets = [home.biome] if home.biome else travel.PLANETS
    for key in home.creatures:
        item = app.catalog.items[key]
        if not _missing(app, key):
            continue
        seasons = {
            planet: {s for rule in item["spawn"] if planet in rule["biomes"] for s in rule.get("seasons") or travel.SEASON_ORDER}
            for planet in planets
        }
        if all(season in names and following not in names for names in seasons.values()):
            found = travel.spot(item, home, season)
            yield {**app.catalog.brief(key), "where": found.when or "На своей планете", "now": found.state == "now"}


def _snow(app: App) -> Iterator[dict]:
    locations: dict[str, list[str]] = {}
    elsewhere = set()
    for place in travel.islet_places(app.catalog).values():
        if place.zone != travel.SNOW_ZONE:
            elsewhere.update(place.creatures)
            continue
        for key in place.creatures:
            if app.catalog.items[key].get("zone"):
                locations.setdefault(key, []).append(place.ru)
    for key, names in locations.items():
        if key not in elsewhere and _missing(app, key):
            yield {**app.catalog.brief(key), "where": ", ".join(sorted(set(names))), "now": False}


def deadlines(app: App) -> list[dict]:
    clock = app.clock()
    groups = []
    windows = [("snow", "Снежный сезон", travel.SNOW_ENDS, _snow)]
    if clock.season_ends:
        end = datetime.fromisoformat(clock.season_ends).replace(tzinfo=clock.zone) + timedelta(seconds=1)
        windows.append(("home", "Смена сезона на планете", end, _home))
    for key, title, end, rows in windows:
        if not clock.now < end <= clock.now + WEEK:
            continue
        items = sorted(rows(app), key=lambda row: (not row["now"], row["ru"]))
        if items:
            groups.append(
                {
                    "key": key,
                    "title": title,
                    "until": end.isoformat(),
                    "items": items,
                    "server_time": end.astimezone(clock.zone).strftime("%d.%m в %H:%M"),
                }
            )
    return sorted(groups, key=lambda group: datetime.fromisoformat(group["until"]))


class Reminders:
    def __init__(self, app: App):
        self.app = app
        self._stop = threading.Event()
        self._worker = threading.Thread(target=self._loop, name="reminders", daemon=True)
        self._sampled: tuple[str, int] | None = None

    def start(self) -> None:
        self._worker.start()

    def stop(self) -> None:
        self._stop.set()
        if self._worker.is_alive():
            self._worker.join(2)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("reminders")
            self._stop.wait(60)

    def scan(self) -> list[tuple[str, str]]:
        app = self.app
        notes = []
        with app.changing:
            settings = app.settings()
            if app.is_demo or not settings["onboarded"]:
                return []
            before = app.store.data("reminders", "seen")
            saved = before.get("codes")
            known = {value for value in saved if isinstance(value, str)} if isinstance(saved, list) else set()
            _, source = app.code_feed.current(app.catalog)
            active = news.codes(app, source)
            fresh = [row["code"] for row in active if row["code"] not in known and not row["used"] and not row["copied"]]
            if fresh and saved is not None and settings["notify_codes"]:
                title = "Новый промокод" if len(fresh) == 1 else "Новые промокоды"
                notes.append((title, ", ".join(fresh[:3]) + (f" и ещё {len(fresh) - 3}" if len(fresh) > 3 else "")))
            known.update(row["code"] for row in active)
            state = {**before, "codes": sorted(known)}
            if settings["notify_season"]:
                for group in deadlines(app):
                    end = datetime.fromisoformat(group["until"])
                    stage = "day" if end - app.clock().now <= DAY else "week"
                    mark = f"{group['until']}|{stage}"
                    if before.get(group["key"]) == mark:
                        continue
                    state[group["key"]] = mark
                    names = ", ".join(row["ru"] for row in group["items"][:2])
                    left = len(group["items"])
                    rest = f" и ещё {left - 2}" if left > 2 else ""
                    notes.append((group["title"], f"До {group['server_time']} по серверу · {names}{rest}. Список в «Сегодня»."))
            if state != before:
                with app.store.change("Уведомления", quiet=True) as change:
                    change.put("reminders", "seen", state)
        return notes

    def tick(self) -> None:
        app = self.app
        for title, text in self.scan():
            if self._stop.is_set():
                return
            app.events.publish("notice", text=f"{title} · {text}")
            if app.desktop:
                app.desktop.notify(title, text)
        settings = app.settings()
        if self._stop.is_set() or app.is_demo or not settings["onboarded"]:
            return
        now = app.clock().now
        if now >= app.code_feed.next_check:
            app.jobs.start("codes", "Промокоды", app.code_feed.refresh)
        hour = settings["server"], int(now.timestamp()) // 3600
        if self._sampled != hour and settings["auto_prices"] and (app.folder / market_history.FILE).is_file():
            self._sampled = hour
            app.jobs.start("prices", "История цен", lambda progress: self._prices(hour[0], progress))

    def _prices(self, server: str, progress: Callable[[str, float], None]) -> None:
        for index, section in enumerate(("shop", "crops", "racks")):
            settings = self.app.settings()
            if self._stop.is_set() or self.app.is_demo or not settings["auto_prices"] or settings["server"] != server:
                return
            progress("Цены на своём сервере", index / 3)
            try:
                market.board(self.app, {"server": server, "section": section})
            except UserError:
                continue
