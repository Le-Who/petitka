"""Дневной план: общий контекст расчёта, карточки действий и порядок, в котором модули берут запасы."""

from __future__ import annotations

import hashlib
import json
import logging
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, Any

from .catalog import Catalog
from .clock import GameClock
from .stock import Stock
from .store import Record, Store

if TYPE_CHECKING:
    from .app import App

log = logging.getLogger("petitka")

# Кто берёт запасы раньше. Первый экземпляр для коллекции важнее подарка, подарок важнее ужина и продажи.
RESERVE_ORDER = ("travel", "neighbors", "kitchen", "farm", "flowers")


@dataclass
class Card:
    """Одно полезное действие на сегодня.

    id постоянен в пределах игровых суток: «gift:neighbor.11». spend и gain меняют запасы, когда игрок
    отмечает карточку. needs попадает в общий список покупок и сбора.
    """

    id: str
    module: str
    kind: str  # gift, talk, dinner, cook, sell, trip, donate, plant, water, harvest, breed, craft, check
    title: str
    why: list[str]
    minutes: float
    value: float  # 0..100, насколько это полезно сегодня
    route: str
    daily: bool = False  # возможность сгорит со сменой суток
    until: str | None = None
    person: str | None = None
    items: list[dict] = field(default_factory=list)  # [{"id", "qty", "role"}]
    spend: dict[str, int] = field(default_factory=dict)
    gain: dict[str, int] = field(default_factory=dict)
    needs: list[dict] = field(default_factory=list)  # [{"id", "qty", "why"}] или {"group", "fits", "qty", "why"}
    blocked: str | None = None  # чего не хватает, чтобы сделать это прямо сейчас
    facts: list[str] = field(default_factory=list)  # идентификаторы из mechanics.json
    data: dict = field(default_factory=dict)  # поля модуля для своего обработчика complete()
    done: bool = False

    @property
    def stamp(self) -> str:
        """Отпечаток того, что изменит отметка. По нему видно, что карточка на экране устарела."""
        content = json.dumps([self.title, sorted(self.spend.items()), sorted(self.gain.items())], ensure_ascii=False)
        return hashlib.sha256(content.encode()).hexdigest()[:12]


@dataclass
class Section:
    """Ответ модуля: карточки для «Сегодня» и данные для его собственного экрана."""

    cards: list[Card] = field(default_factory=list)
    data: dict = field(default_factory=dict)


class Context:
    """Снимок состояния на один расчёт."""

    def __init__(self, app: App):
        self.app = app
        self.store: Store = app.store
        self.catalog: Catalog = app.catalog
        self.clock: GameClock = app.clock()
        self.settings: dict = app.settings()

    @cached_property
    def counts(self) -> dict[str, int]:
        """Запасы, которые знает справочник. Предмет, исчезнувший из него, остаётся в сумке, но в советах не участвует."""
        return {key: record.data["qty"] for key, record in self.store.all("stock").items() if key in self.catalog.items}

    @cached_property
    def keeps(self) -> dict[str, int | None]:
        return {key: record.data.get("qty") for key, record in self.store.all("keep").items()}

    @cached_property
    def done(self) -> dict[str, Record]:
        """Отметки текущих игровых суток: id карточки → запись."""
        prefix = f"{self.clock.game_day.isoformat()}|"
        return {key.removeprefix(prefix): record for key, record in self.store.all("done", prefix).items()}

    def is_done(self, card_id: str) -> bool:
        return card_id in self.done

    @cached_property
    def _goals(self) -> list[dict]:
        rows = sorted(self.store.all("goal").items(), key=lambda row: row[1].observed_at)
        return [{"goal": key, **record.data} for key, record in rows if record.data["id"] in self.catalog.items]

    def goals(self, kind: str) -> list[dict]:
        """Цели игрока одного вида: dish, flower, crop, critter, item. Поля: goal, type, id, qty."""
        return [goal for goal in self._goals if goal["type"] == kind]

    def price(self, item: str) -> float:
        """Цена единицы запаса для сравнения вариантов: что жалко тратить меньше, то дешевле."""
        entry = self.catalog.item(item) or {}
        return float(entry.get("sell") or 0) + 0.01 * (self.catalog.brief(item).get("rarity") or 1)

    def stock(self) -> Stock:
        return Stock(self.counts, self.keeps, self.price)


class Day:
    """Готовый план на текущий игровой час. После правки любых данных строится заново.

    Сбой одного раздела не отнимает у игрока остальные: раздел попадает в broken, причина в журнал.
    """

    def __init__(self, app: App):
        self.ctx = Context(app)
        self.stock = self.ctx.stock()
        self.sections: dict[str, Section] = {}
        self.broken: list[str] = []
        modules = app.modules
        # Излишки продаются последними, из того, что никто не попросил.
        for step in ("plan", "surplus"):
            for name in RESERVE_ORDER:
                if planner := getattr(modules.get(name), step, None):
                    extra = self._run(name, planner)
                    section = self.sections.setdefault(name, Section())
                    section.cards += extra.cards
                    section.data.update(extra.data)
        for card in self.cards:
            card.done = card.done or self.ctx.is_done(card.id)

    def _run(self, name: str, planner: Callable[[Context, Stock], Section]) -> Section:
        try:
            return planner(self.ctx, self.stock)
        except Exception:
            log.exception("plan of %s", name)
            self.broken.append(name)
            return Section()

    @property
    def cards(self) -> list[Card]:
        return [card for section in self.sections.values() for card in section.cards]

    def card(self, card_id: str) -> Card | None:
        return next((card for card in self.cards if card.id == card_id), None)

    def shopping(self) -> list[dict]:
        """Общий список недостающего по всем модулям. Требования на один предмет складываются."""
        rows: dict[Any, dict] = {}
        for card in self.cards:
            if card.done:
                continue
            for need in card.needs:
                key = need.get("id") or (need["group"], tuple(sorted(need.get("fits", ()))))
                row = rows.setdefault(
                    key,
                    {
                        "id": need.get("id"),
                        "group": need.get("group"),
                        "fits": list(need.get("fits", ()))[:12],
                        "qty": 0,
                        "why": [],
                    },
                )
                row["qty"] += need["qty"]
                reason = {"text": need.get("why") or card.title, "route": card.route, "module": card.module}
                if reason not in row["why"]:
                    row["why"].append(reason)
        return list(rows.values())


def pick(cards: Iterable[Card], minutes: float | None) -> tuple[list[Card], list[Card]]:
    """Делит карточки на «сейчас» и «потом» под выбранное время.

    Сначала самое полезное на минуту, причём то, что сгорит сегодня, ценится выше. Разговор и подарок одному
    соседу идут вместе: второй раз к нему не нужно возвращаться. Без лимита показывается всё по пользе.
    """
    ready = [card for card in cards if not card.done and not card.blocked]
    if minutes is None:
        return sorted(ready, key=_by_value), []
    visits: dict[str, list[Card]] = {}
    for card in ready:
        visits.setdefault(f"visit:{card.person}" if card.person and card.kind in ("talk", "gift") else card.id, []).append(card)

    def worth(group: list[Card]) -> float:
        return sum(card.value * (1.6 if card.daily else 1) for card in group) / max(1.0, sum(card.minutes for card in group))

    now, later, left = [], [], minutes
    for group in sorted(visits.values(), key=worth, reverse=True):
        spent = sum(card.minutes for card in group)
        if spent <= left:
            now += group
            left -= spent
        else:
            later += group
    return sorted(now, key=_by_value), sorted(later, key=_by_value)


def _by_value(card: Card) -> tuple:
    return -card.daily, -card.value


def adjust(app: App, change: Any, spend: dict[str, int], gain: dict[str, int]) -> None:
    """Списывает и добавляет предметы. Неизвестное количество остаётся неизвестным, а не становится нулём.

    Время и источник наблюдения прежние: действие не пересчитывает запас, а только сдвигает его.
    """
    moves: dict[str, int] = defaultdict(int)
    for item, qty in gain.items():
        moves[item] += qty
    for item, qty in spend.items():
        moves[item] -= qty
    for item, delta in moves.items():
        record = app.store.get("stock", item)
        if record:
            change.put(
                "stock",
                item,
                {"qty": max(0, record.data["qty"] + delta)},
                observed_at=record.observed_at,
                source=record.source,
                confidence=record.confidence,
            )
        elif delta > 0:
            # Сколько было раньше, неизвестно: сейчас точно не меньше добавленного.
            change.put("stock", item, {"qty": delta}, confidence=0.5)
