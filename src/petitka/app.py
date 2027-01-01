"""Ядро приложения: данные игрока, справочник, модули и дневной план."""

from __future__ import annotations

import gzip
import importlib
import json
import logging
import os
import shutil
import threading
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from types import ModuleType
from typing import Any

from . import catalog_build
from .catalog import Catalog
from .clock import SERVERS, GameClock
from .icons import IconCache
from .modules.market import Boards
from .news import CodeFeed
from .plan import Day, adjust
from .store import Store, utc_now
from .voice import Voice
from .web import Events, UserError

MODULES = (
    "bag",
    "neighbors",
    "kitchen",
    "travel",
    "flowers",
    "farm",
    "imports",
    "today",
    "settings",
    "desktop",
    "market",
    "tasks",
    "voice",
)


def _one_of(names: Iterable[str]) -> Callable[[Any], bool]:
    return lambda value: isinstance(value, str) and value in names


def _whole(low: int, high: int) -> Callable[[Any], bool]:
    return lambda value: type(value) is int and low <= value <= high


def _ordered(names: list[str], minimum: int = 0, maximum: int | None = None) -> Callable[[Any], bool]:
    def valid(value: Any) -> bool:
        return (
            isinstance(value, list)
            and minimum <= len(value) <= (maximum or len(names))
            and all(key in names for key in value)
            and len(set(value)) == len(value)
        )

    return valid


def _maybe(check: Callable[[Any], bool]) -> Callable[[Any], bool]:
    return lambda value: value is None or check(value)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and len(value) <= 200


def _is_region(value: Any) -> bool:
    """Часть окна игры в долях его размера."""
    return (
        isinstance(value, dict)
        and value.keys() == {"x", "y", "w", "h"}
        and all(type(side) in (int, float) and 0 <= side <= 1 for side in value.values())
        and value["w"] > 0
        and value["h"] > 0
    )


# Разделы оверлея. Закрепить в ряду можно до пяти, остальные открываются через «Ещё».
PANEL_SECTIONS = [
    *("today", "shopping", "catch", "tasks", "neighbors", "kitchen", "farm", "flowers"),
    *("bag", "import", "travel", "collections", "market", "codes"),
]
PANEL_TABS = ["today", "shopping", "catch", "tasks", "market"]
PANEL_TOOLS = ["find", "voice", "shot"]
PANEL_FIELDS = {
    "buttons": "compact_buttons",
    "opacity": "panel_opacity",
    "tabs": "panel_tabs",
    "tools": "panel_tools",
    "size": "panel_size",
    "labels": "panel_labels",
}

# Настройка: обычное значение и проверка. Значение из чужой копии, которое её не прошло, заменяется обычным.
RULES: dict[str, tuple[Any, Callable[[Any], bool]]] = {
    "server": ("europe", _one_of(SERVERS)),
    "theme": ("auto", _one_of(("auto", "day", "night"))),
    "onboarded": (False, lambda value: type(value) is bool),
    "minutes": (20, _whole(0, 600)),
    "chef_level": (None, _maybe(_whole(0, 10))),
    "farm_level": (None, _maybe(_whole(0, 12))),
    "hotkey": ("ctrl+shift+s", _is_text),
    "region": (None, _maybe(_is_region)),
    "window_title": (None, _maybe(_is_text)),
    "compact_buttons": (True, lambda value: type(value) is bool),
    "panel_opacity": (0.0, lambda value: type(value) in (int, float) and 0 <= value <= 1),
    "panel_hotkey": ("ctrl+shift+p", _is_text),
    "swap_hotkey": ("ctrl+shift+o", _is_text),
    "panel_tabs": (PANEL_TABS, _ordered(PANEL_SECTIONS, 1, 5)),
    "panel_tools": (PANEL_TOOLS, _ordered(PANEL_TOOLS)),
    "panel_size": ("normal", _one_of(("small", "normal", "large"))),
    "panel_labels": (True, lambda value: type(value) is bool),
    "notify_codes": (True, lambda value: type(value) is bool),
    "notify_season": (True, lambda value: type(value) is bool),
    "auto_prices": (True, lambda value: type(value) is bool),
}
SETTINGS = {key: default for key, (default, _) in RULES.items()}
# Настройки компьютера, а не планеты: пример планеты их не подменяет.
DEVICE = {
    "theme",
    "hotkey",
    "region",
    "window_title",
    "panel_hotkey",
    "swap_hotkey",
    "notify_codes",
    "notify_season",
    "auto_prices",
    *PANEL_FIELDS.values(),
}
log = logging.getLogger("petitka")


class Jobs:
    """Долгие задачи в фоне: загрузка иконок, обновление справочника, чтение снимков."""

    def __init__(self, events: Events):
        self.events = events
        self.state: dict[str, dict] = {}
        self._lock = threading.Lock()

    def start(self, key: str, title: str, work: Callable[[Callable[[str, float], None]], Any]) -> dict:
        with self._lock:
            if self.state.get(key, {}).get("running"):
                return self.state[key]
            self.state[key] = {
                "key": key,
                "title": title,
                "text": "",
                "part": 0.0,
                "running": True,
                "error": None,
                "result": None,
            }
        threading.Thread(target=self._run, args=(key, work), name=f"job-{key}", daemon=True).start()
        return self.state[key]

    def _run(self, key: str, work: Callable) -> None:
        def progress(text: str, part: float) -> None:
            self.state[key].update(text=text, part=round(part, 3))
            self.events.publish("job", job=self.state[key])

        try:
            progress("", 0.0)
            self.state[key]["result"] = work(progress)
        except UserError as error:
            self.state[key]["error"] = str(error)
        except Exception:
            log.exception("job %s", key)
            self.state[key]["error"] = "Не получилось. Подробности записаны в журнал."
        self.state[key].update(running=False, part=1.0)
        self.events.publish("job", job=self.state[key])


class App:
    def __init__(self, folder: Path, now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self._now = now
        self.events = Events()
        self.jobs = Jobs(self.events)
        self.catalog = Catalog.load(self.folder / "catalog.json.gz")
        self.code_feed = CodeFeed(self.folder / "redeem-codes.json", now)
        self.icons = IconCache(self.folder / "icons")
        self.boards = Boards()
        self.voice = Voice(self.folder / "voice")
        self.own_store = Store(self.folder / "petitka.sqlite3")
        self.demo_store: Store | None = None
        self.example = self.folder / "example"  # снимки, которые добавили в пример планеты
        shutil.rmtree(self.example, ignore_errors=True)  # остаются, только если прошлый раз программу прервали
        self.desktop: Any = None  # окна Windows; None, если приложение открыто в обычном браузере
        self.capture: Any = None  # захват снимка по горячей клавише
        self._day: tuple[tuple, Day] | None = None
        self._day_lock = threading.RLock()
        self.changing = threading.RLock()  # правки игрока идут по одной, чтобы два нажатия не потратили предмет дважды

    # Данные ---------------------------------------------------------------------

    @property
    def store(self) -> Store:
        return self.demo_store or self.own_store

    @property
    def is_demo(self) -> bool:
        return self.demo_store is not None

    def enter_demo(self) -> None:
        """Пример живёт в памяти и никогда не смешивается с данными игрока."""
        from .demo import fill

        store = Store(":memory:")
        store.version = self.store.version + 1
        with self.changing:
            self.demo_store = store
            try:
                fill(self)
            except BaseException:
                self.demo_store = None
                raise
        self.events.publish("version", version=self.store.version)

    def leave_demo(self) -> None:
        with self.changing:
            if not self.demo_store:
                return
            version = self.demo_store.version
            self.demo_store = None
            self.own_store.version = max(self.own_store.version, version) + 1
        self.events.publish("version", version=self.store.version)

    def settings(self) -> dict:
        own = {
            key: value for key, value in self.own_store.data("settings", "app").items() if key in RULES and RULES[key][1](value)
        }
        if not self.is_demo:
            return {**SETTINGS, **own}
        return {**SETTINGS, **self.store.data("settings", "app"), **{key: own[key] for key in DEVICE & own.keys()}}

    @staticmethod
    def check_settings(**fields: Any) -> None:
        wrong = [key for key, value in fields.items() if key not in RULES or not RULES[key][1](value)]
        if wrong:
            raise UserError("Не получилось сохранить настройку: " + ", ".join(sorted(wrong)))

    def save_settings(self, **fields: Any) -> dict:
        self.check_settings(**fields)
        store = self.own_store if fields.keys() <= DEVICE else self.store
        with store.change("Настройки", quiet=True) as change:
            change.merge("settings", "app", **fields)
        return self.settings()

    def clock(self) -> GameClock:
        seasons = tuple((self.catalog.table("calendar") or {}).get("seasons") or ())
        return GameClock(self.settings()["server"], self._now(), seasons)

    # Модули и план ------------------------------------------------------------------

    @cached_property
    def modules(self) -> dict[str, ModuleType]:
        found = {}
        for name in MODULES:
            try:
                found[name] = importlib.import_module(f".modules.{name}", __package__)
            except ImportError:
                if os.environ.get("PETITKA_DEV") != "1":
                    raise
                log.exception("module %s", name)
        return found

    def handler(self, module: str, method: str, path: str, missing_ok: bool = False) -> Callable:
        router = getattr(self.modules.get(module), "router", None)
        found = router.handlers.get((method, path)) if router else None
        if found is None and not missing_ok:
            raise UserError("Такой команды нет. Обновите окно.")
        return found

    def day(self) -> Day:
        """План пересчитывается, только когда изменились данные, справочник или игровой час."""
        with self._day_lock:
            clock = self.clock()
            key = (id(self.store), self.store.version, self.catalog.version, clock.game_day, clock.hour)
            if self._day is None or self._day[0] != key:
                self._day = (key, Day(self))
            day = self._day[1]
            day.ctx.clock = clock  # внутри часа план тот же, а минуты на экране идут
            return day

    def complete(self, card_id: str, extra: dict | None = None, seen: str | None = None) -> str:
        """Отмечает карточку выполненной и списывает потраченное. Возвращает номер изменения для отмены.

        seen: отпечаток карточки на экране игрока. План мог смениться, пока она была открыта, а списать
        нужно ровно то, что игрок видел.
        """
        with self.changing:
            day = self.day()
            card = day.card(card_id)
            if card and card.done:
                raise UserError("Это уже отмечено.")
            if card is None or seen and seen != card.stamp:
                raise UserError("План уже изменился. Посмотрите на обновлённый список.")
            if card.blocked:
                raise UserError(f"Пока не получится. {card.blocked}")
            with self.store.change(card.title, "action") as change:
                change.put(
                    "done",
                    f"{day.ctx.clock.game_day.isoformat()}|{card.id}",
                    {
                        "module": card.module,
                        "kind": card.kind,
                        "title": card.title,
                        "person": card.person,
                        "spend": card.spend,
                        "gain": card.gain,
                        "at": utc_now(),
                        "change": change.id,
                    },
                )
                adjust(self, change, card.spend, card.gain)
                if hook := getattr(self.modules.get(card.module), "complete", None):
                    hook(self, change, card, extra or {})
        return change.id

    def receive_capture(self, image: Any, meta: dict) -> None:
        """Снимок по горячей клавише сразу уходит в черновик импорта."""
        self.modules["imports"].receive(self, image, meta)
        self.events.publish("notice", text="Снимок добавлен в импорт", route="/import")

    # Справочник --------------------------------------------------------------------------

    def update_catalog(self, progress: Callable[[str, float], None]) -> dict:
        """Скачивает свежий справочник. Прогресс игрока хранится отдельно и не меняется."""
        import httpx

        try:
            snapshot = catalog_build.build(progress)
        except (catalog_build.CatalogError, httpx.HTTPError) as error:
            log.warning("catalogue update: %s", error)
            raise UserError("Не удалось обновить справочник. Прежний остался на месте.") from error
        target = self.folder / "catalog.json.gz"
        draft = target.with_suffix(".tmp")
        draft.write_bytes(gzip.compress(catalog_build.dumps(snapshot), 9))
        draft.replace(target)
        before, self.catalog = self.catalog, Catalog(json.loads(catalog_build.dumps(snapshot)), "updated")
        self.icons.forget_absent()
        self.events.publish("version", version=self.store.version)
        added = [key for key in self.catalog.items if key not in before.items]
        return {"built_at": self.catalog.version, "added": len(added), "names": [self.catalog.name(key) for key in added[:12]]}

    def close(self) -> None:
        self.voice.close()
        if self.demo_store:
            self.demo_store.close()
        shutil.rmtree(self.example, ignore_errors=True)
        self.own_store.close()
