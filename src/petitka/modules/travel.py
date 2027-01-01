"""Экспедиции и коллекции: куда отправиться сейчас, что там искать и что уже поймано, отдано или лежит в сумке."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import lru_cache
from typing import NamedTuple

from ..app import App
from ..catalog import Catalog
from ..clock import GameClock
from ..plan import Card, Context, Section, adjust
from ..stock import Stock
from ..store import Change, Store
from ..web import Router, UserError
from ..words import count

router = Router("travel")

ANCHOR = "item.30200"
HOME = "home"
DONATE = "donate:gallery"
SNOW_ZONE = "season-of-snowfall-h84"
SNOW_ENDS = datetime(2027, 2, 21, 22, tzinfo=UTC)
ZONES = {"hexia-h83": "Хэся", SNOW_ZONE: "Снежный сезон", "taffeh-t31": "Тафис"}
PLANETS = {"hexia": "Хэся", "tafa": "Тафис"}
SKIES = {"clear": "Без осадков", "rain": "Дождь", "snow": "Снег"}
WET = {"rain": "дождь", "snow": "снег"}
SEASON_WHEN = {"spring": "весной", "summer": "летом", "autumn": "осенью", "winter": "зимой"}
SEASON_ORDER = ("winter", "spring", "summer", "autumn")
KIND_NAMES = {
    "ore": "Руда",
    "crop": "Урожай",
    "specialty": "Местная диковинка",
    "insect": "Насекомые",
    "shore": "Прибрежные существа",
    "freshwater-fish": "Пресноводные рыбы",
    "saltwater-fish": "Морские рыбы",
    "mixed-fish": "Речные и морские рыбы",
    "gameplay": "Развлечения",
}
SKILLS = {
    "ore": "mining",
    "crop": "harvesting",
    "insect": "bug-catching",
    "shore": "beachcombing",
    "freshwater-fish": "fishing",
    "saltwater-fish": "fishing",
    "mixed-fish": "fishing",
}
SKILL_NAMES = {
    "mining": "добыча руды",
    "harvesting": "сбор",
    "bug-catching": "ловля насекомых",
    "beachcombing": "пляжная охота",
    "fishing": "рыбалка",
}
# Погода островков и ночь там, где о ней не говорят сами обитатели: petitplanet.wiki/Islet, проверено 30.12.2026.
NIGHT_ISLETS = {"cabin-islet", "snowmine-islet"}
SNOWY_ISLETS = {"snowspring-islet", "snowtide-islet"}
# Дерево островка → что с него падает при рубке: miracleparade.com/guides/tree-sap-bamboo-wood, проверено 30.12.2026.
TIMBER = {
    "forage.50270": "forage.30109",
    "forage.50134": "forage.30106",
    "forage.50345": "forage.30113",
    "forage.50362": "forage.30114",
    "forage.50366": "forage.30115",
}
# Задания вех, которые можно закрыть в поездке: английская цель → виды добычи, пусто значит любая высадка.
ERRANDS = {
    "Land on an Islet in the Starsea": (),
    "Fish on an Islet": ("fish",),
    "Catch fish today": ("fish",),
    "Catch insects today": ("bug",),
    "Catch Rare insects": ("bug",),
    "Catch shore-dwellers today": ("shore",),
    "Beachcomb and catch shore-dwellers": ("shore",),
    "Go mining today": ("ore",),
    "Obtain flowers": ("flower",),
}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
ISLET_ONLY = {"Land on an Islet in the Starsea", "Fish on an Islet"}
MINUTES = {HOME: 10, "islet": 15}  # оценка приложения, источников о длительности нет
LATE_AFTER = 8
NO_ANCHOR = "Нет свободного звёздного якоря. В Люмикс-сторе можно взять три в день"
SEEN_TARGETS = 8  # за один выход рассчитываем не больше чем на восемь видов, остальные почти не влияют
STATUS_WEIGHT = {"goal": 14, "new": 10, "need": 9, "gallery": 8, "unknown": 4}
STATE_WEIGHT = {"now": 1.0, "maybe": 0.4, "later": 0.15, "off": 0.0}
RARITY_WEIGHT = {1: 1.0, 2: 1.2, 3: 1.6}
STATES = ("now", "maybe", "later", "off")


# Места и условия ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    """Своя планета или островок. night и sky: что известно о времени суток и погоде именно там.

    chance: осадки, которые возможны сверх известного. На островке погоду видно только в телефоне перед отплытием.
    """

    id: str
    ru: str
    zone: str | None
    biome: str | None
    kind: str
    creatures: tuple[str, ...]
    specialties: tuple[str, ...]
    late: bool
    night: bool
    sky: str | None
    chance: frozenset[str] = frozenset(WET)

    @property
    def is_home(self) -> bool:
        return self.id == HOME


@dataclass
class Trip:
    """Оценка одного места: что искать, почему и насколько это полезно."""

    place: Place
    targets: list[dict]
    resources: list[dict]
    errands: list[str]
    value: float
    why: list[str] = field(default_factory=list)


class Spot(NamedTuple):
    """Можно ли встретить существо: состояние, короткое условие, пропадёт ли оно при ближайшей смене дня и ночи."""

    state: str
    when: str = ""
    brief: bool = False


def sky_today(store: Store, clock: GameClock) -> str | None:
    return store.data("day", f"{clock.game_day.isoformat()}|weather").get("sky")


def map_today(catalog: Catalog, store: Store, clock: GameClock) -> list[str]:
    chosen = store.data("day", f"{clock.game_day.isoformat()}|map").get("islets", [])
    return [key for key in chosen if key in islet_places(catalog)]


def errands_today(store: Store, clock: GameClock) -> list[str]:
    return store.data("day", f"{clock.game_day.isoformat()}|errands").get("goals", [])


def planet_of(store: Store) -> str | None:
    return store.data("zone", HOME).get("planet")


@lru_cache(maxsize=4)
def islet_places(catalog: Catalog) -> dict[str, Place]:
    places = {}
    for row in catalog.islets.values():
        if row["zone"] in ZONES:
            creatures = tuple(key for key in row["creatures"] if key in catalog.items)
            finds = tuple(key for tree in row["specialties"] for key in (tree, TIMBER.get(tree)) if key in catalog.items)
            places[row["id"]] = Place(
                row["id"],
                row["ru"],
                row["zone"],
                "starsea",
                row["type"],
                creatures,
                finds,
                "8" in (row.get("unlock") or ""),
                is_night(catalog, creatures, row["slug"]),
                "snow" if row["slug"] in SNOWY_ISLETS else "clear",
            )
    return places


def is_night(catalog: Catalog, creatures: Iterable[str], slug: str) -> bool:
    """Ночь на островке видно по обитателям: дневные и ночные виды вместе там не живут."""
    halves = {fits_hours(rule["hours"], True) for key in creatures for rule in catalog.items[key]["spawn"] if rule.get("hours")}
    return halves.pop() if len(halves) == 1 else slug in NIGHT_ISLETS


@lru_cache(maxsize=8)
def home_creatures(catalog: Catalog, planet: str | None) -> tuple[str, ...]:
    """Обитатели своей планеты. Пока галактика неизвестна, только те, кто живёт в обеих."""
    wanted = {planet} if planet else set(PLANETS)
    return tuple(
        key
        for key, item in catalog.items.items()
        if item["kind"] == "critter" and all(any(biome in rule["biomes"] for rule in item["spawn"]) for biome in wanted)
    )


def home_place(catalog: Catalog, store: Store, clock: GameClock) -> Place:
    planet, sky = planet_of(store), sky_today(store, clock)
    calendar = forecast(catalog, clock) or dict.fromkeys(WET, 1)
    return Place(
        HOME,
        "Ваша планета",
        None,
        planet,
        HOME,
        home_creatures(catalog, planet),
        (),
        False,
        not clock.is_day,
        sky,
        frozenset() if sky else frozenset(name for name, share in calendar.items() if share),
    )


def fits_hours(hours: list[list[int]], night: bool) -> bool:
    """Дневные виды живут с 06:00 до 18:00, ночные с 18:00 до 06:00. Других промежутков в игре нет."""
    return any((start > end) == night for start, end in hours)


def appearance(rule: dict, place: Place, season: str | None) -> Spot:
    """Проверяет одно правило появления для места."""
    seasons, hours, weather = rule.get("seasons"), rule.get("hours"), rule.get("weather")
    notes, state, brief = [], "now", False
    if seasons and season not in seasons:
        when = " и ".join(SEASON_WHEN[name] for name in seasons)
        if season and place.is_home:
            return Spot("off", f"появится {when}")
        state = "maybe"  # действует ли время года на островках, неизвестно: travel.season-effect
        notes.append(f"по справочнику {when}")
    if weather and place.sky not in weather:
        wet = " или ".join(WET[name] for name in weather)
        likely = not place.chance.isdisjoint(weather)
        state = "maybe" if likely else "off"
        notes.append(f"если идёт {wet}" if likely else f"нужен {wet}")
    elif weather:
        notes.append(f"пока {WET[place.sky or '']}")
    if hours and not fits_hours(hours, place.night):
        if place.is_home:
            state = "off" if state == "off" else "later"
            notes.append("с 06:00" if place.night else "с 18:00")
        else:
            state = "off"
            notes.append("нужен день" if place.night else "нужна ночь")
    elif hours and place.is_home:
        brief = state == "now"
        notes.append("до 06:00" if place.night else "до 18:00")
    if not notes and seasons:
        notes.append(" и ".join(SEASON_WHEN[name] for name in seasons))
    return Spot(state, ", ".join(notes), brief)


def spot(item: dict, place: Place, season: str | None) -> Spot:
    """Лучшее из правил появления существа в этом месте."""
    rules = [rule for rule in item["spawn"] if place.biome is None or place.biome in rule["biomes"]]
    found = (appearance(rule, place, season) for rule in rules)
    return min(found, key=lambda one: STATES.index(one.state), default=Spot("off"))


# Оценка поездок --------------------------------------------------------------------------------------


class Finder:
    """Что игрок ищет: состояние коллекции, цели и нехватка для других разделов."""

    def __init__(self, ctx: Context, stock: Stock, needs: dict[str, list[str]]):
        self.catalog, self.store, self.clock, self.stock, self.needs = ctx.catalog, ctx.store, ctx.clock, stock, needs
        self.collect = {key: record.data for key, record in ctx.store.all("collect").items()}
        self.goals = {goal["id"] for goal in ctx.goals("critter")}
        self.errands = errands_today(ctx.store, ctx.clock)
        self.snow_left = SNOW_ENDS - ctx.clock.now
        self.leaving = self._leaving_season()

    def _leaving_season(self) -> str | None:
        """Следующее время года, если текущее кончается в ближайшие две недели."""
        season, ends = self.clock.season, self.clock.season_ends
        if not season or not ends or (datetime.fromisoformat(ends) - self.clock.local.replace(tzinfo=None)).days > 14:
            return None
        return SEASON_ORDER[(SEASON_ORDER.index(season) + 1) % 4]

    def status(self, key: str) -> str | None:
        """Зачем ловить этот вид. None: уже не нужен. Экземпляр в сумке не меняет отметок, но и искать его незачем."""
        marks, have = self.collect.get(key, {}), self.stock.have(key) or 0
        if key in self.goals and key in self.needs:
            return "goal"
        if key in self.needs:
            return "need"
        if have:
            return None
        if marks.get("caught") is False:
            return "new"
        if marks.get("caught"):
            return "gallery" if marks.get("donated") is False else None
        return None if marks.get("donated") else "unknown"

    def targets(self, place: Place) -> list[dict]:
        rows = []
        for key in place.creatures:
            if status := self.status(key):
                item = self.catalog.items[key]
                found = spot(item, place, self.clock.season)
                rows.append({"id": key, "status": status, **found._asdict(), "weight": self._weight(item, status, found, place)})
        return sorted(rows, key=lambda row: (-row["weight"], STATES.index(row["state"]), row["id"]))

    def _weight(self, item: dict, status: str, found: Spot, place: Place) -> float:
        weight = STATUS_WEIGHT[status] * STATE_WEIGHT[found.state] * RARITY_WEIGHT[item.get("rarity") or 1]
        if found.brief:
            weight *= 1.3
        if place.zone == SNOW_ZONE and item.get("zone"):
            weight *= 1.25
        if self.leaving and all(self.leaving not in rule.get("seasons", (self.leaving,)) for rule in item["spawn"]):
            weight *= 1.5
        return weight

    def trip(self, place: Place) -> Trip:
        targets, resources = self.targets(place), self.finds(place)
        errands = [goal for goal in self.errands if self._closes(goal, place)]
        weights = [row["weight"] for row in targets]
        points = sum(weights[:SEEN_TARGETS]) + 0.1 * sum(weights[SEEN_TARGETS:]) + 10 * len(resources) + 8 * len(errands)
        trip = Trip(place, targets, resources, errands, round(100 * (1 - math.exp(-points / 70)), 1))
        trip.why = self.reasons(trip)
        return trip

    def finds(self, place: Place) -> list[dict]:
        """Местные растения, руды и урожай, которые нужны для дела или ещё не найдены."""
        rows = []
        for key in place.specialties:
            missing = self.collect.get(key, {}).get("caught") is False and not self.stock.have(key)
            if key in self.needs or missing:
                rows.append({"id": key, "new": key not in self.needs, "why": self.needs.get(key, ["Ещё не найдено"])[0]})
        return rows

    def _closes(self, goal: str, place: Place) -> bool:
        if place.is_home:
            return goal not in ISLET_ONLY
        cats = {self.catalog.items[key]["cat"] for key in place.creatures}
        types = {self.catalog.items[key].get("type") for key in place.specialties}
        found = cats | ({"ore"} if place.kind == "ore" else set()) | ({"flower"} if "Цветок" in types else set())
        return not ERRANDS[goal] or bool(found & set(ERRANDS[goal]))

    def reasons(self, trip: Trip) -> list[str]:
        out = []
        ready = [row for row in trip.targets if row["state"] == "now"]
        by_status = {status: [row for row in ready if row["status"] == status] for status in STATUS_WEIGHT}
        for row in by_status["goal"] + by_status["need"]:
            out.append(f"Нужно: {self.catalog.name(row['id'])}. {self.needs[row['id']][0]}")
        out += [f"Нужно: {self.catalog.name(row['id'])}. {row['why']}" for row in trip.resources if not row["new"]]
        if new := by_status["new"]:
            out.append(f"Ещё не поймано и доступно сейчас: {species(len(new))}. {self._names(new)}")
        if brief := [row for row in new if row["brief"]]:
            out.append(f"Только {'ночью, до 06:00' if trip.place.night else 'днём, до 18:00'}: {self._names(brief)}")
        if again := by_status["gallery"]:
            out.append(f"Поймано раньше, но не отдано Морзу: {species(len(again))}. {self._names(again)}")
        if not new and (unknown := by_status["unknown"]):
            out.append(f"Не отмечено, поймано ли: {species(len(unknown))}. Среди них могут быть новые")
        if fresh := [row for row in trip.resources if row["new"]]:
            out.append(f"Ещё не найдено, но есть здесь: {self._names(fresh)}")
        if maybe := [row for row in trip.targets if row["state"] == "maybe"]:
            doubt = "Зависит от погоды" if trip.place.is_home else "Под вопросом"
            out.append(f"{doubt}: {species(len(maybe))}. {self._names(maybe)}")
        if trip.place.zone == SNOW_ZONE and trip.targets:
            left = self.snow_left.days
            out.insert(0 if left < 14 else len(out), season_note(left))  # срочное первым: в план попадают две причины
        out += [f"Закроет веху «{errand_name(self.catalog, goal)}»" for goal in trip.errands]
        return out

    def _names(self, rows: list[dict]) -> str:
        names = ", ".join(self.catalog.name(row["id"]) for row in rows[:3])
        return names + (f" и ещё {len(rows) - 3}" if len(rows) > 3 else "")


def season_note(left: int) -> str:
    """Сколько полных дней осталось Снежному сезону. Останется ли потом зона, источники расходятся: travel.snow-zone."""
    if left < 0:
        return "Снежный сезон закончился. Если этой зоны больше нет на карте, выключите её в «Открытых зонах»"
    return f"Снежный сезон кончится {f'через {days(left)}' if left else 'меньше чем через сутки'}"


def species(number: int) -> str:
    return count(number, "вид", "вида", "видов")


def days(number: int) -> str:
    return count(number, "день", "дня", "дней")


@lru_cache(maxsize=4)
def errand_names(catalog: Catalog) -> dict[str, str]:
    goals = [
        row["goal"]
        for section in catalog.table("daily-tasks").get("sections", ())
        for row in section["rows"]
        if isinstance(row.get("goal"), dict)
    ]
    return {goal["en"]: goal["ru"] for goal in goals if goal["en"] in ERRANDS}


def errand_name(catalog: Catalog, goal: str) -> str:
    return errand_names(catalog).get(goal, goal)


def goal_needs(ctx: Context) -> dict[str, list[str]]:
    """Чего не хватает для целей игрока: существа, растения, урожай и предметы."""
    return {
        goal["id"]: [f"Ваша цель, нужно {goal['qty']}"]
        for kind in ("critter", "item", "flower", "crop")
        for goal in ctx.goals(kind)
        if ctx.counts.get(goal["id"], 0) < goal["qty"]
    }


def all_needs(app: App) -> dict[str, list[str]]:
    """То же вместе с нехваткой всех разделов плана. Большие группы вроде «любая рыба» поездку не определяют."""
    needs = goal_needs(app.day().ctx)
    for row in app.day().shopping():
        for key in [row["id"]] if row["id"] else row["fits"] if len(row["fits"]) < 12 else ():
            needs.setdefault(key, []).extend(why["text"] for why in row["why"])
    return needs


def open_zones(store: Store) -> list[str]:
    return [zone for zone in ZONES if store.data("zone", zone).get("open")]


def reachable(place: Place, store: Store) -> bool:
    zone = store.data("zone", place.zone or "")
    return not place.late or bool(zone.get("late")) or len(zone.get("landed", ())) >= LATE_AFTER


def trip_id(key: str, night: bool) -> str:
    """Отметка поездки. Своя планета днём и ночью разная, поэтому прогулок по ней в сутках две."""
    return f"trip:{key}:night" if key == HOME and night else f"trip:{key}"


def zone_trips(finder: Finder, zone: str) -> list[Trip]:
    """Открытые островки зоны от самого полезного. Они постоянные, игрок сам ведёт лодку к любому."""
    places = [place for place in islet_places(finder.catalog).values() if place.zone == zone and reachable(place, finder.store)]
    return sorted((finder.trip(place) for place in places), key=lambda trip: -trip.value)


# План ---------------------------------------------------------------------------------------------------


def plan(ctx: Context, stock: Stock) -> Section:
    finder = Finder(ctx, stock, goal_needs(ctx))
    cards = [card for card in (donate_card(ctx, stock),) if card]
    home = finder.trip(home_place(ctx.catalog, ctx.store, ctx.clock))
    trips = [trip_card(home, HOME, "Обойти свою планету" + ("" if ctx.clock.is_day else " ночью"), stock)]
    if chosen := map_today(ctx.catalog, ctx.store, ctx.clock):
        islets = islet_places(ctx.catalog)
        ranked = sorted((finder.trip(islets[key]) for key in chosen), key=lambda trip: -trip.value)
        trips += [trip_card(trip, trip.place.id, f"Высадиться: {trip.place.ru}", stock) for trip in ranked[:3]]
    else:
        zones = [found for zone in open_zones(ctx.store) if (found := zone_trips(finder, zone))]
        trips += [zone_card(found, stock) for found in sorted(zones, key=lambda found: -found[0].value)[:2]]
    return Section(cards + [card for card in trips if card.value >= 10])


def trip_card(trip: Trip, key: str, title: str, stock: Stock) -> Card:
    islet = key != HOME
    shown = [row for row in trip.targets if row["state"] in ("now", "maybe")][:6]
    card = Card(
        trip_id(key, trip.place.night),
        "travel",
        "trip",
        title,
        trip.why[:3],
        MINUTES["islet" if islet else HOME],
        min(90, trip.value),
        f"/travel/{key}",
        items=[{"id": row["id"], "qty": 1, "role": "target"} for row in shown],
        facts=["travel.random", "travel.anchor-cost"] if islet else ["time.day-night"],
        data={"place": key},
    )
    if islet:
        if stock.claim(ANCHOR, 1, "travel", title):
            card.spend = {ANCHOR: 1}
        elif stock.have(ANCHOR) is not None:
            card.blocked = NO_ANCHOR
    return card


def zone_card(trips: list[Trip], stock: Stock) -> Card:
    best, zone = trips[0], trips[0].place.zone or ""
    card = trip_card(best, zone, f"Отправиться в зону «{ZONES[zone]}»", stock)
    names = ", ".join(f"«{trip.place.ru}»" for trip in trips[:2])
    card.why = [
        f"Лучше всего высадиться здесь: {names}",
        *best.why[:2],
        "Островки, где вы ещё не были, на карте отмечены знаком вопроса",
    ]
    card.facts = ["travel.choose-islet", *card.facts]
    return card


def donate_card(ctx: Context, stock: Stock) -> Card | None:
    """Одна прогулка к Морзу на все новые виды из сумки. Первый экземпляр обещан ему раньше кухни и рынка."""
    ready: list[str] = []
    for key in ctx.counts:
        item = ctx.catalog.item(key)
        if (
            item
            and item["kind"] == "critter"
            and not ctx.store.data("collect", key).get("donated")
            and stock.claim(key, 1, "travel", "Морзу, первый экземпляр вида")
        ):
            ready.append(key)
    if not ready:
        return None
    sure = [key for key in ready if ctx.store.data("collect", key).get("donated") is False]
    doubt = len(ready) - len(sure)
    why = [f"В сумке есть {species(len(sure))}, которых ещё нет у Морза"] if sure else []
    if doubt:
        why.append(f"Про {species(doubt)} не отмечено, отданы ли они. Морз возьмёт только новые")
    why.append("По одному экземпляру придержано: на кухню и продажу пойдут остальные")
    ready.sort(key=lambda key: (key not in sure, -(ctx.catalog.items[key].get("rarity") or 1)))
    visits = sum(key.startswith(DONATE) for key in ctx.done)
    return Card(
        f"{DONATE}:{visits + 1}",
        "travel",
        "donate",
        f"Отнести Морзу {species(len(ready))}",
        why,
        3,
        min(90, 55 + 5 * len(sure) + 2 * doubt),
        "/collections",
        items=[{"id": key, "qty": 1, "role": "spend"} for key in ready],
        spend=dict.fromkeys(ready, 1),
        facts=["collections.accepts", "collections.states"],
        data={"unsure": [key for key in ready if key not in sure]},
    )


def complete(app: App, change: Change, card: Card, extra: dict) -> None:
    if card.kind == "donate":
        for key in card.spend:
            change.merge("collect", key, donated=True)
        for key in set(extra.get("already") or ()) & set(card.spend):
            adjust(app, change, {}, {key: 1})
        return
    record_landing(app, change, str(extra.get("islet") or card.data["place"]))
    record_catch(app, change, extra.get("caught") or {})


def record_catch(app: App, change: Change, caught: dict) -> None:
    """Улов: вид отмечен пойманным, количество прибавлено к сумке. О галерее это ничего не говорит."""
    for key, qty in caught.items():
        if app.catalog.item(key) is None or not isinstance(qty, int) or not 1 <= qty <= 999:
            raise UserError("Не получилось записать улов. Проверьте количество.")
        change.merge("collect", key, caught=True)
    adjust(app, change, {}, caught)


def record_landing(app: App, change: Change, key: str) -> None:
    place = islet_places(app.catalog).get(key)
    if place:
        landed = app.store.data("zone", place.zone or "").get("landed", [])
        change.merge("zone", place.zone or "", open=True, landed=sorted({*landed, key}))


# Экран экспедиций ----------------------------------------------------------------------------------------


def target_view(catalog: Catalog, row: dict) -> dict:
    return {**{key: row[key] for key in ("status", "state", "when")}, "item": catalog.brief(row["id"])}


def trip_view(app: App, trip: Trip, limit: int | None = None) -> dict:
    place, catalog = trip.place, app.catalog
    rows = [row for row in trip.targets if limit is None or row["state"] != "off"]
    counts = {state: sum(row["state"] == state for row in trip.targets) for state in STATES}
    return {
        "id": place.id,
        "ru": place.ru,
        "zone": place.zone,
        "zone_name": ZONES.get(place.zone or ""),
        "kind": place.kind,
        "kind_name": KIND_NAMES.get(place.kind),
        "night": place.night,
        "sky": place.sky,
        "late": place.late,
        "value": trip.value,
        "why": trip.why,
        "counts": counts,
        "targets": [target_view(catalog, row) for row in rows[:limit]],
        "more": max(0, len(rows) - limit) if limit else 0,
        "minutes": MINUTES[HOME if place.is_home else "islet"],
        "blocked": None if place.is_home else no_anchor(app),
        "done": app.day().ctx.is_done(trip_id(place.id, place.night)),
    }


def no_anchor(app: App) -> str | None:
    """Почему сейчас не высадиться. Пока число якорей неизвестно, поездку это не останавливает."""
    stock = app.day().stock
    have = stock.have(ANCHOR)
    return NO_ANCHOR if have is not None and have <= stock.keep(ANCHOR) else None


def crew(app: App, kind: str) -> list[dict]:
    """Кого из знакомых соседей взять: сначала мастера нужного дела."""
    if not (skill := SKILLS.get(kind)):
        return []
    known = {key for key, record in app.store.all("neighbor").items() if record.data.get("home") or record.data.get("bond")}
    out = []
    for row in app.catalog.table("voyage-companions", "skills"):
        key, grade = row["neighbor"][0]["ref"], row.get(skill)
        level = (grade or {}).get("en") if isinstance(grade, dict) else grade
        if key in known and level in ("Expert", "Enthusiast"):
            out.append({**app.catalog.neighbor_brief(key), "expert": level == "Expert", "skill": SKILL_NAMES[skill]})
    return sorted(out, key=lambda row: not row["expert"])


def encounters(app: App, zone: str) -> list[dict]:
    """Соседи, которых можно случайно встретить в зоне и которые ещё не живут на планете."""
    found: list[dict] = []
    if season_state(app, zone) == "over":
        return found  # сезонные соседи уходят вместе с сезоном: travel.snow-zone
    for row in app.catalog.table("islets", "encounters"):
        if zone_of(row["zone"]["en"]) == zone:
            for person in row["neighbor"]:
                if not app.store.data("neighbor", person["ref"]).get("home"):
                    found.append(app.catalog.neighbor_brief(person["ref"]))
    return found


def season_state(app: App, zone: str | None) -> str | None:
    """Идёт ли ещё сезон чудес, которому принадлежит зона. None: зона постоянная."""
    return None if zone != SNOW_ZONE else "on" if app.clock().now < SNOW_ENDS else "over"


def zone_of(title: str) -> str:
    return SNOW_ZONE if "Snowfall" in title else "taffeh-t31" if "Taffeh" in title else "hexia-h83"


def forecast(catalog: Catalog, clock: GameClock) -> dict | None:
    """Шансы снежного и дождливого дня на своей планете по календарю Miracle Parade. Он составлен только для зимы."""
    if clock.season != "winter":
        return None
    day = clock.game_day
    for row in catalog.table("weather", "winter-calendar"):
        text = row["dates"]["en"] if isinstance(row["dates"], dict) else row["dates"]
        marks = [(MONTHS.index(month) + 1, int(number)) for month, number in re.findall(rf"({'|'.join(MONTHS)}) (\d+)", text)]
        if not marks:
            continue
        start, end, today = marks[0], marks[-1], (day.month, day.day)
        if start <= today <= end or (start > end and (today >= start or today <= end)):
            return {"snow": row.get("snowy", 0), "rain": row.get("rainy", 0)}
    return None


@router.get("/board")
def board(app: App, query: dict) -> dict:
    """Все направления по убыванию пользы для этого игрока."""
    day, store, catalog = app.day(), app.store, app.catalog
    clock, finder = day.ctx.clock, Finder(day.ctx, day.stock, all_needs(app))
    chosen, places = map_today(catalog, store, clock), islet_places(catalog)
    rows = [{"type": "place", **trip_view(app, finder.trip(home_place(catalog, store, clock)), 8)}]
    if chosen:
        rows += [{"type": "place", **trip_view(app, finder.trip(places[key]), 8)} for key in chosen]
    else:
        rows += [zone_view(app, finder, trips, 8) for zone in open_zones(store) if (trips := zone_trips(finder, zone))]
    rows.sort(key=lambda row: (row["done"], bool(row["blocked"]), -row["value"]))
    switch = {"at": "18:00", "to": "ночь"} if clock.is_day else {"at": "06:00", "to": "день"}
    return {
        "clock": clock.view(),
        "switch": switch,
        "sky": sky_today(store, clock),
        "forecast": forecast(catalog, clock),
        "planet": planet_of(store),
        "anchors": day.ctx.counts.get(ANCHOR),
        "anchor": ANCHOR,
        "map": chosen,
        "rows": rows,
        "marked": len(finder.collect),
        "zones": [zone_state(app, zone) for zone in ZONES],
        "errands": [{"goal": goal, "ru": name, "on": goal in finder.errands} for goal, name in errand_names(catalog).items()],
    }


def zone_state(app: App, zone: str) -> dict:
    record = app.store.get("zone", zone)
    data, landed = record.data if record else {}, set()
    landed.update(data.get("landed", ()))
    late_open = bool(data.get("late")) or len(landed) >= LATE_AFTER
    return {
        "id": zone,
        "ru": ZONES[zone],
        "open": data.get("open"),
        "late": late_open,
        "landed": len(landed),
        "islets": [
            {"id": place.id, "ru": place.ru, "kind": place.kind, "kind_name": KIND_NAMES.get(place.kind), "late": place.late}
            for place in islet_places(app.catalog).values()
            if place.zone == zone
        ],
    }


def whole_zone(finder: Finder, trips: list[Trip]) -> Trip:
    """Зона как одно место: каждый вид и каждая находка по одному разу, вид с лучшими из условий на островках."""
    targets: dict[str, dict] = {}
    for row in (row for trip in trips for row in trip.targets):
        if row["id"] not in targets or row["weight"] > targets[row["id"]]["weight"]:
            targets[row["id"]] = row
    zone = replace(
        trips[0],
        targets=sorted(targets.values(), key=lambda row: -row["weight"]),
        resources=list({row["id"]: row for trip in trips for row in trip.resources}.values()),
        errands=[goal for goal in finder.errands if any(goal in trip.errands for trip in trips)],
    )
    zone.why = finder.reasons(zone)
    return zone


def unplaced(finder: Finder, zone: str) -> list[str]:
    """Нужные игроку виды зоны, про которые справочник не знает, на каком они островке."""
    titles = {section["title"]["ru"] for section in finder.catalog.table("islets").get("sections", ()) if section["id"] == zone}
    return [
        key
        for key, item in finder.catalog.items.items()
        if item["kind"] == "critter"
        and not item.get("islets")
        and item.get("zone") in {None, *titles}
        and all(rule["biomes"] == ["starsea"] for rule in item["spawn"])
        and finder.status(key)
    ]


def zone_view(app: App, finder: Finder, trips: list[Trip], limit: int | None = None) -> dict:
    whole = whole_zone(finder, trips)
    zone = whole.place.zone or ""
    targets = [row for row in whole.targets if row["state"] != "off"]
    return {
        "type": "zone",
        "id": zone,
        "ru": f"Зона «{ZONES[zone]}»",
        "zone": zone,
        "value": whole.value,
        "why": whole.why,
        "minutes": MINUTES["islet"],
        "blocked": no_anchor(app),
        "done": app.day().ctx.is_done(trip_id(zone, False)),
        "targets": [target_view(app.catalog, row) for row in targets[:limit]],
        "more": len(targets[limit:]) if limit else 0,
        "best": [
            {
                "id": trip.place.id,
                "ru": trip.place.ru,
                "kind": trip.place.kind,
                "value": trip.value,
                "kind_name": KIND_NAMES.get(trip.place.kind),
                "count": sum(row["state"] == "now" for row in trip.targets),
            }
            for trip in trips
        ],
        "rest": [
            {"id": place.id, "ru": place.ru, "kind": place.kind, "kind_name": KIND_NAMES.get(place.kind)}
            for place in islet_places(app.catalog).values()
            if place.zone == zone and not reachable(place, app.store)
        ],
        "unplaced": [app.catalog.brief(key) for key in unplaced(finder, zone)],
        "meet": encounters(app, zone),
    }


@router.get("/place")
def place_card(app: App, query: dict) -> dict:
    """Одно место целиком: все цели с условиями, находки, спутники."""
    key, day = query.get("id", ""), app.day()
    finder = Finder(day.ctx, day.stock, all_needs(app))
    if trips := zone_trips(finder, key):
        return zone_view(app, finder, trips) | {"known": [], "season": season_state(app, key)}
    place = home_place(app.catalog, app.store, day.ctx.clock) if key == HOME else islet_places(app.catalog).get(key)
    if place is None:
        raise UserError("Такого места нет в справочнике.")
    trip = finder.trip(place)
    looked, why = {row["id"] for row in trip.targets}, {row["id"]: row["why"] for row in trip.resources}
    return {
        "type": "place",
        **trip_view(app, trip),
        "planet": planet_of(app.store),
        "crew": crew(app, place.kind),
        "season": season_state(app, place.zone),
        "known": [app.catalog.brief(item) for item in place.creatures if item not in looked],
        "finds": [
            {
                "item": app.catalog.brief(item),
                "qty": day.ctx.counts.get(item),
                "why": why.get(item) or ("Падает при рубке" if item in TIMBER.values() else None),
            }
            for item in place.specialties
        ],
    }


@router.post("/zone")
def set_zone(app: App, body: dict) -> dict:
    zone = body.get("id")
    if zone not in ZONES:
        raise UserError("Такой зоны нет.")
    fields = {name: bool(body[name]) for name in ("open", "late") if name in body}
    with app.store.change(f"Зона «{ZONES[zone]}»") as change:
        change.merge("zone", zone, **fields)
    return {"change_id": change.id}


@router.post("/planet")
def set_planet(app: App, body: dict) -> dict:
    planet = body.get("planet")
    if planet not in PLANETS:
        raise UserError("Выберите Хэсю или Тафис.")
    with app.store.change(f"Галактика: {PLANETS[planet]}") as change:
        change.put("zone", HOME, {"planet": planet})
    return {"change_id": change.id}


def save_day(app: App, name: str, label: str, data: dict | None) -> dict:
    key = f"{app.clock().game_day.isoformat()}|{name}"
    with app.store.change(label) as change:
        if data is None:
            change.delete("day", key)
        else:
            change.put("day", key, data)
    return {"change_id": change.id}


@router.post("/weather")
def set_weather(app: App, body: dict) -> dict:
    sky = body.get("sky")
    if sky is not None and sky not in SKIES:
        raise UserError("Такой погоды нет.")
    return save_day(app, "weather", f"Погода: {SKIES[sky] if sky else 'неизвестна'}", {"sky": sky} if sky else None)


@router.post("/map")
def set_map(app: App, body: dict) -> dict:
    """Островки, которые игрок видит на звёздной карте сегодня."""
    if body.get("clear"):
        return save_day(app, "map", "Карта: заново", None)
    key, chosen = body.get("islet"), map_today(app.catalog, app.store, app.clock())
    if key not in islet_places(app.catalog):
        raise UserError("Такого островка нет в справочнике.")
    chosen = [other for other in chosen if other != key] + ([key] if body.get("on") else [])
    return save_day(app, "map", f"Карта: {app.catalog.name(key)}", {"islets": chosen} if chosen else None)


@router.post("/errand")
def set_errand(app: App, body: dict) -> dict:
    goal = body.get("goal")
    if goal not in ERRANDS:
        raise UserError("Такой вехи нет.")
    goals = [other for other in errands_today(app.store, app.clock()) if other != goal] + ([goal] if body.get("on") else [])
    return save_day(app, "errands", "Вехи на сегодня", {"goals": goals} if goals else None)


@router.post("/landed")
def landed(app: App, body: dict) -> dict:
    """Возвращение из любой поездки, даже если её не было в плане дня."""
    key, caught = str(body.get("place")), body.get("caught") or {}
    islet = str(body.get("islet") or key)
    if key != HOME and key not in ZONES and key not in islet_places(app.catalog):
        raise UserError("Такого места нет в справочнике.")
    card = app.day().card(trip_id(key, not app.clock().is_day))
    if card and not card.done and not card.blocked:  # якорь мог найтись и без записи, улов от этого не пропадает
        return {"change_id": app.complete(card.id, {"caught": caught, "islet": islet})}
    with app.store.change("Улов записан", "action") as change:
        if key != HOME:
            adjust(app, change, {ANCHOR: 1}, {})
        record_landing(app, change, islet)
        record_catch(app, change, caught)
    return {"change_id": change.id}


# Коллекции -----------------------------------------------------------------------------------------------

GROUPS = {
    "fish": "Рыбы",
    "bug": "Насекомые",
    "shore": "Прибрежные",
    "flower": "Цветы",
    "wild": "Деревья и кусты",
    "crop": "Урожай",
    "material": "Материалы",
    "dish": "Блюда",
    "furniture": "Мебель",
    "clothing": "Одежда",
}
CREATURES = ("fish", "bug", "shore")
GRADES = {
    "stunted": "Невзрачный урожай",
    "regular": "Обычный урожай",
    "strange": "Удивительный урожай",
    "plump": "Наливной урожай",
    "dreamcrown": "Сказочный урожай",
    "radiant": "Королевский урожай",
}
RARITIES = {1: "Среднее качество", 2: "Высокое качество", 3: "Редкое качество", 4: "Особое качество", 5: "Чудесное качество"}


def group_of(item: dict) -> str | None:
    """К какой вкладке коллекции относится запись. None: Универсопедия её не ведёт."""
    if item["kind"] == "critter":
        return item["cat"]
    if "dish" in item:
        return "dish"
    if item["kind"] in ("furniture", "clothing"):
        return item["kind"]
    if item["kind"] == "crop" or "crop" in item or ("cook_grade" in item and item.get("type") is None):
        return "crop"
    if item["kind"] != "forage":
        return None
    if item.get("type") == "Цветок":
        return "flower"
    if item.get("sub") == "wild":
        return "wild"
    return "material" if item.get("sub") in ("materials", "forageables") or item.get("type") == "Фрукт" else None


@lru_cache(maxsize=4)
def members(catalog: Catalog) -> dict[str, tuple[str, ...]]:
    groups: dict[str, list[str]] = {name: [] for name in GROUPS}
    for key, item in catalog.items.items():
        if group := group_of(item):
            groups[group].append(key)
    return {name: tuple(keys) for name, keys in groups.items()}


def shelf(catalog: Catalog, key: str, group: str) -> str:
    """Подзаголовок внутри группы: зал Биосферикума, сорт урожая или редкость."""
    item = catalog.items[key]
    if group in CREATURES:
        return (item.get("exhibit") or "Зал неизвестен").split(" · ")[-1]
    if group == "crop":
        return GRADES.get(item.get("crop", {}).get("grade", ""), "Чеснок")
    if group in ("wild", "material"):
        return item.get("type") or "Прочие находки"
    return RARITIES[catalog.brief(key).get("rarity") or 1]


def missing(store: Store, key: str) -> bool:
    """Вида нет ни в коллекции, ни у Морза, ни в сумке."""
    marks = store.data("collect", key)
    return not (marks.get("caught") or marks.get("donated") or store.data("stock", key).get("qty"))


def catchable(app: App, keys: Iterable[str]) -> dict[str, dict]:
    """Можно ли встретить существо сейчас на своей планете или в открытых зонах и где именно."""
    clock, store, catalog = app.clock(), app.store, app.catalog
    zones = open_zones(store)
    places = [home_place(catalog, store, clock)]
    places += [place for place in islet_places(catalog).values() if place.zone in zones and reachable(place, store)]
    wanted, found = set(keys), {}
    for place in places:
        for key in wanted.intersection(place.creatures):
            here = spot(catalog.items[key], place, clock.season)
            if key not in found or STATES.index(here.state) < STATES.index(found[key]["state"]):
                found[key] = {"state": here.state, "when": here.when, "where": []}
            if here.state == found[key]["state"]:
                found[key]["where"].append(place.ru)
    return found


@router.get("/now")
def catch_now(app: App, query: dict) -> dict:
    """Кто водится прямо сейчас: сначала те, кого ещё нет, среди них самые редкие. "maybe" зависит от погоды или сезона."""
    groups = {key: name for name in CREATURES for key in members(app.catalog)[name]}
    rows = []
    for key, found in catchable(app, groups).items():
        if found["state"] in ("now", "maybe"):
            shadow, needed = app.catalog.items[key].get("shadow"), missing(app.store, key)
            rows.append({**app.catalog.brief(key), **found, "group": groups[key], "shadow": shadow, "missing": needed})
    rows.sort(key=lambda row: (not row["missing"], row["state"] != "now", -row.get("rarity", 1), row["ru"]))
    return {"rows": rows, "zones": len(open_zones(app.store))}


def donate_visit(app: App) -> Card | None:
    return next((card for card in app.day().sections["travel"].cards if card.kind == "donate"), None)


@router.get("/collection")
def collection(app: App, query: dict) -> dict:
    group = query.get("group") or "fish"
    if group not in GROUPS:
        raise UserError("Такой коллекции нет.")
    marks = {key: record.data for key, record in app.store.all("collect").items()}
    counts, tabs, catalog = app.day().ctx.counts, members(app.catalog), app.catalog
    spots = catchable(app, tabs[group]) if group in CREATURES else {}
    rows = [
        {
            **catalog.brief(key),
            "caught": marks.get(key, {}).get("caught"),
            "donated": marks.get(key, {}).get("donated"),
            "qty": counts.get(key),
            "shelf": shelf(catalog, key, group),
            "spot": spots.get(key),
        }
        for key in tabs[group]
    ]
    creatures = [key for name in CREATURES for key in tabs[name]]
    card, donated = donate_visit(app), sum(bool(marks.get(key, {}).get("donated")) for key in creatures)
    return {
        "group": group,
        "rows": rows,
        "creature": group in CREATURES,
        "groups": [
            {
                "id": name,
                "ru": ru,
                "total": len(tabs[name]),
                "known": any(marks.get(key, {}).get("caught") is not None for key in tabs[name]),
                "caught": sum(bool(marks.get(key, {}).get("caught")) for key in tabs[name]),
            }
            for name, ru in GROUPS.items()
        ],
        "gallery": {
            "total": len(creatures),
            "donated": donated,
            "opens": 35,
            "known": any(marks.get(key, {}).get("donated") is not None for key in creatures),
        },
        "ready": [{"item": catalog.brief(key), "unsure": key in card.data["unsure"]} for key in card.spend] if card else [],
        "visit": {"id": card.id, "seen": card.stamp} if card else None,
    }


@router.post("/mark")
def mark(app: App, body: dict) -> dict:
    """Отметка одной плитки или всех показанных одним отменяемым изменением. Другие состояния не меняются."""
    keys, name, value = body.get("ids"), body.get("field"), body.get("value")
    if not isinstance(keys, list) or not keys or any(app.catalog.item(str(key)) is None for key in keys):
        raise UserError("Не выбрано ни одной записи.")
    if name not in ("caught", "donated") or value not in (True, False, None):
        raise UserError("Такой отметки нет.")
    if name == "donated" and any(app.catalog.items[key]["kind"] != "critter" for key in keys):
        raise UserError("Морз принимает только рыб, насекомых и прибрежных существ.")
    label = app.catalog.name(keys[0]) if len(keys) == 1 else f"Записей: {len(keys)}"
    with app.store.change(f"Коллекция: {label}") as change:
        for key in keys:
            change.merge("collect", key, **{name: value})
    return {"change_id": change.id}


@router.post("/bag")
def add_to_bag(app: App, body: dict) -> dict:
    """Плюс один в сумку. Отметку «поймано» это не ставит."""
    key = str(body.get("id"))
    if app.catalog.item(key) is None:
        raise UserError("Такого предмета нет в справочнике.")
    with app.store.change(f"В сумку: {app.catalog.name(key)}") as change:
        adjust(app, change, {}, {key: 1})
    return {"change_id": change.id}


def demo(app: App, change: Change) -> None:
    """Начатая коллекция: Хэся, две открытые зоны, часть видов поймана, часть отдана, часть не отмечена."""
    change.put("zone", HOME, {"planet": "hexia"})
    change.put("zone", "hexia-h83", {"open": True, "late": True, "landed": ["islet.lakeheart-islet", "islet.seaside-islet"]})
    change.put("zone", SNOW_ZONE, {"open": True, "landed": ["islet.beach-islet", "islet.snowmine-islet"]})
    change.put("stock", ANCHOR, {"qty": 4})
    tabs, salmon = members(app.catalog), app.catalog.by_name("Лосось")
    for group in CREATURES:
        for index, key in enumerate(tabs[group]):
            if index % 11 == 10 or key == salmon:
                continue
            in_bag = app.store.get("stock", key) is not None
            caught = in_bag or index % 5 in (0, 1, 2)
            change.put("collect", key, {"caught": caught, "donated": caught and not in_bag and index % 4 != 0})
    for group, step in (("flower", 4), ("wild", 2), ("crop", 3), ("material", 2), ("dish", 4)):
        for index, key in enumerate(tabs[group]):
            change.put("collect", key, {"caught": index % step == 0})
