"""Расчёты для цветов: цепочки скрещивания и раскладка клумбы. Без данных игрока и без интерфейса.

Правила взяты из mechanics.json (раздел flowers). Спорное и неизвестное считается по строгому варианту: пара должна
стоять бок о бок, новый цветок растёт только на голой земле вплотную к паре.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cached_property
from itertools import product

from .catalog import Catalog

BARE, PATH, BLOCK = "", "path", "block"
GROUND = (BARE, PATH, BLOCK)
LONGEST_GROUP = 10  # в схемах игроков группы 2 на 10, дальше оставлен проход
# Сколько сборов насчитали игроки, прежде чем редкий цвет пропал (flowers.reversion-count).
WEAR = {"middle": 7, "final": 5}

# Цвет зависит от версии островка: обычный, богатый, редкий (flowers.islet-colors).
ISLET_COLOURS = {
    "stock": ("forage.50211", "forage.50213", "forage.52058"),
    "moss-rose": ("forage.52037", "forage.52040", "forage.52043"),
    "bellflower": ("forage.50215", "forage.50217", "forage.52061"),
    "canna": ("forage.52028", "forage.52031", "forage.52034"),
    "winter-adonis": ("forage.52070", "forage.52067", "forage.52064"),
    "agapanthus": ("forage.52046", "forage.52049", "forage.52052"),
    "dwarf-dahlia": ("forage.50207", "forage.50209", "forage.52055"),
}
ISLET_GRADES = ("обычный", "богатый", "редкий")

# Этих пар нет в таблице petitplanet.wiki (сверено 30.12.2026), их называет только Miracle Parade.
SINGLE_SOURCE = {
    ("forage.56242", "forage.56241", "forage.56241"),
    ("forage.56243", "forage.52043", "forage.56241"),
    ("forage.56247", "forage.52070", "forage.56246"),
    ("forage.56212", "forage.56210", "forage.56209"),
    ("forage.56237", "forage.56235", "forage.56235"),
    ("forage.56238", "forage.56236", "forage.56237"),
    ("forage.56216", "forage.56215", "forage.56215"),
}

Pair = tuple[str, str]


@dataclass(frozen=True)
class Offer:
    price: int
    currency: str
    limit: int
    level: int


@dataclass(frozen=True)
class Step:
    """Одно скрещивание: два родителя и сколько кустов каждого нужно."""

    result: str
    pair: Pair
    needs: dict[str, int]
    generation: int


@dataclass
class Route:
    """Одна цепочка до желаемого цвета. Шаги идут по порядку: родители раньше детей."""

    target: str
    steps: list[Step]
    needs: dict[str, int]

    @property
    def generations(self) -> int:
        return max((step.generation for step in self.steps), default=0)


class Garden:
    """Цвета, пары и источники семян из справочника."""

    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        self.pairs: dict[str, list[Pair]] = {}
        for row in catalog.flower_pairs:
            result, pair = row["result"], (row["a"], row["b"])
            # Обновлённый справочник может назвать цвет, которого в нём нет, или копию родителя вместо нового цвета.
            if catalog.flowers.keys() >= {result, *pair} and result not in pair:
                self.pairs.setdefault(result, []).append(pair)
        self.results: dict[frozenset[str], str] = {
            frozenset(pair): result for result, pairs in self.pairs.items() for pair in pairs
        }

    @cached_property
    def children(self) -> dict[str, list[str]]:
        """Цвет → что из него выводят."""
        out: dict[str, list[str]] = {}
        for result, pairs in self.pairs.items():
            for parent in {parent for pair in pairs for parent in pair}:
                out.setdefault(parent, []).append(result)
        return out

    @cached_property
    def offers(self) -> dict[str, Offer]:
        """Цвет → где купить семена. Нет записи: ни один известный магазин их не продаёт."""
        colours = {flower["seed"]["en"]: key for key, flower in self.catalog.flowers.items() if flower["seed"]}
        out = {}
        for section in self.catalog.table("shops").get("sections", ()):
            for row in section["rows"]:
                name = (row.get("item") or [{}])[0].get("name", {}).get("en")
                if name in colours and row.get("price"):
                    out.setdefault(colours[name], Offer(row["price"], row["currency"]["ru"], row["limit"], row["level"]))
        return out

    @cached_property
    def islets(self) -> dict[str, list[str]]:
        """Цвет → островки, где он растёт."""
        out: dict[str, list[str]] = {}
        for islet in self.catalog.islets.values():
            for found in islet.get("specialties") or ():
                if found in self.catalog.flowers:
                    out.setdefault(found, []).append(islet["ru"])
        return out

    def kin_islets(self, colour: str) -> list[str]:
        """Островки, где растут другие цвета того же вида: этот ищут там же, в другой версии островка."""
        flowers = self.catalog.flowers
        kin = [names for other, names in self.islets.items() if flowers[other]["species"] == flowers[colour]["species"]]
        return list(dict.fromkeys(name for names in kin for name in names))

    def grade(self, colour: str) -> str | None:
        """Версия островка, на которой чаще встречается этот цвет."""
        row = ISLET_COLOURS.get(self.catalog.flowers[colour]["species"], ())
        return ISLET_GRADES[row.index(colour)] if colour in row else None

    def source(self, colour: str) -> str:
        """Откуда взять цвет: breed, shop, islet или unknown."""
        if colour in self.pairs:
            return "breed"
        if colour in self.offers:
            return "shop"
        return "islet" if colour in self.islets or self.grade(colour) else "unknown"

    def wear(self, colour: str) -> int | None:
        """После скольких сборов игроки теряли этот цвет. Основные цвета не пропадают."""
        if self.catalog.flowers[colour]["tier"] == 1:
            return None
        return WEAR["middle" if colour in self.children else "final"]

    def reserve(self, colour: str) -> int:
        """Сколько кустов советуем не срезать: пара, из которой цвет можно развести заново."""
        return 0 if self.catalog.flowers[colour]["tier"] == 1 else 2

    # Цепочки ---------------------------------------------------------------------------

    def routes(self, target: str, plants: dict[str, int], group: int = LONGEST_GROUP) -> list[Route]:
        """Все известные цепочки, самая короткая и простая первой. group: сколько кустов сажать в одну группу."""
        found = [self._route(target, choice, group) for choice in self._choices(target, 1, plants, ())]
        return sorted(found, key=self._effort)

    def _choices(self, colour: str, need: int, plants: dict[str, int], above: tuple[str, ...]) -> list[dict[str, Pair]]:
        """Варианты «цвет → пара» для всего, что придётся вывести. above: цвета, ради которых нужен этот."""
        if colour in above:
            return []  # цвет выводится сам из себя: такой пары не бывает, это ошибка справочника
        if colour not in self.pairs or (above and plants.get(colour, 0) >= need):
            return [{}]
        out = []
        for pair in self.pairs[colour]:
            branches = [self._choices(parent, amount, plants, (*above, colour)) for parent, amount in Counter(pair).items()]
            for parts in product(*branches):
                merged = {colour: pair}
                for part in parts:
                    merged |= part
                out.append(merged)
        return out

    def _route(self, target: str, choice: dict[str, Pair], group: int) -> Route:
        depth: dict[str, int] = {}

        def visit(colour: str) -> int:
            if colour not in choice:
                return 0
            if colour not in depth:
                depth[colour] = 1 + max(visit(parent) for parent in choice[colour])
            return depth[colour]

        visit(target)
        steps, needs = [], {}
        for result in sorted(depth, key=lambda colour: (depth[colour], colour)):
            pair = choice[result]
            wanted = self.amounts([pair], group)
            steps.append(Step(result, pair, wanted, depth[result]))
            for parent, amount in wanted.items():
                needs[parent] = max(needs.get(parent, 0), amount)
        return Route(target, steps, needs)

    def amounts(self, pairs: list[Pair], group: int = LONGEST_GROUP) -> dict[str, int]:
        """Сколько кустов посадить, если у каждой пары своя группа.

        Основные цвета сажаем целой группой, редкие родители берём по минимуму: их ещё надо вывести.
        """
        total: Counter[str] = Counter()
        for pair in pairs:
            for parent, least in Counter(pair).items():
                basic = self.catalog.flowers[parent]["tier"] == 1
                total[parent] += max(least, group // len(set(pair))) if basic else least
        return dict(total)

    def _effort(self, route: Route) -> tuple:
        sources = [self.source(colour) for colour in route.needs]
        dug = [colour for colour in route.needs if self.source(colour) == "islet"]
        rare = sum(ISLET_GRADES.index(self.grade(colour) or "обычный") for colour in dug)
        single = sum((step.result, *step.pair) in SINGLE_SOURCE for step in route.steps)
        return sources.count("unknown"), route.generations, len(route.steps), rare, single, [step.pair for step in route.steps]


# Клумба ---------------------------------------------------------------------------------


@dataclass
class Bed:
    """Участок: клетки по строкам. Значение клетки: BARE, PATH, BLOCK или id цвета."""

    rows: int
    cols: int
    cells: list[str]

    def near(self, cell: int) -> list[int]:
        """Соседние клетки по сторонам, без диагоналей."""
        row, col = divmod(cell, self.cols)
        out = []
        if row:
            out.append(cell - self.cols)
        if row < self.rows - 1:
            out.append(cell + self.cols)
        if col:
            out.append(cell - 1)
        if col < self.cols - 1:
            out.append(cell + 1)
        return out

    def on_edge(self, cell: int) -> bool:
        row, col = divmod(cell, self.cols)
        return row in (0, self.rows - 1) or col in (0, self.cols - 1)

    def plants(self) -> list[int]:
        return [cell for cell, value in enumerate(self.cells) if value not in GROUND]

    def walkable(self) -> set[int]:
        """Клетки, куда можно дойти от края по земле и дорожкам. За краем участка считаем проход."""
        free = {cell for cell, value in enumerate(self.cells) if value in (BARE, PATH)}
        queue = [cell for cell in free if self.on_edge(cell)]
        seen = set(queue)
        while queue:
            for neighbour in self.near(queue.pop()):
                if neighbour in free and neighbour not in seen:
                    seen.add(neighbour)
                    queue.append(neighbour)
        return seen


@dataclass
class Survey:
    """Что даёт раскладка."""

    counts: Counter = field(default_factory=Counter)
    pairs: int = 0  # пары бок о бок, которые дают новый цвет
    active: int = 0  # из них рядом есть голая земля
    sprouts: dict[int, list[str]] = field(default_factory=dict)  # голая клетка → какие новые цвета там возможны
    working: dict[int, set[str]] = field(default_factory=dict)  # куст → какие цвета даёт его пара, если рядом есть земля
    results: list[str] = field(default_factory=list)
    lonely: list[int] = field(default_factory=list)  # куст без подходящего соседа
    unreachable: list[int] = field(default_factory=list)  # куст, к которому не подойти


def survey(bed: Bed, garden: Garden) -> Survey:
    out, paired, walk = Survey(), set(), bed.walkable()
    for cell in bed.plants():
        colour = bed.cells[cell]
        out.counts[colour] += 1
        if not bed.on_edge(cell) and not walk.intersection(bed.near(cell)):
            out.unreachable.append(cell)
        for other in bed.near(cell):
            result = garden.results.get(frozenset((colour, bed.cells[other])))
            if result is None:
                continue
            paired.add(cell)
            if other < cell:
                continue
            out.pairs += 1
            free = [near for near in {*bed.near(cell), *bed.near(other)} if bed.cells[near] == BARE]
            if free:
                out.active += 1
                for bush in (cell, other):
                    out.working.setdefault(bush, set()).add(result)
            for near in free:
                if result not in out.sprouts.setdefault(near, []):
                    out.sprouts[near].append(result)
    out.lonely = [cell for cell in bed.plants() if cell not in paired]
    out.results = list(dict.fromkeys(result for found in out.sprouts.values() for result in found))
    return out


def arrange(bed: Bed, pairs: list[Pair], garden: Garden, limits: dict[str, int] | None = None) -> Bed:
    """Сажает пары группами в два ряда с пустым рядом между ними. Дорожки и препятствия не трогает.

    limits: сколько кустов каждого цвета есть; None: занять весь участок. Перебирает направление и сдвиг групп
    и берёт раскладку, где больше пар с местом для нового цветка.
    """
    ground = [value if value in (PATH, BLOCK) else BARE for value in bed.cells]
    best, best_score = Bed(bed.rows, bed.cols, ground), (0, 0, 0, 0)
    for sideways, shift, lead in product((False, True), (1, 0, 2), (0, 1)):
        draft = Bed(bed.rows, bed.cols, list(ground))
        groups = _plant(draft, pairs, sideways, shift, lead)
        _prune(draft, pairs)
        if limits is not None:
            _thin(draft, groups, limits)
        view = survey(draft, garden)
        fair = min((_planted(view.counts, pair) for pair in pairs), default=0)
        score = (
            sum(garden.results[frozenset(pair)] in view.results for pair in pairs),
            min(view.active, len(view.sprouts)),
            min(fair, 2),
            len(view.sprouts),
        )
        if score > best_score:
            best, best_score = draft, score
    return best


def _planted(counts: Counter, pair: Pair) -> int:
    return min(counts[colour] // least for colour, least in Counter(pair).items())


def _groups(length: int, width: int, shift: int, lead: int, wanted: int) -> Iterator[list[tuple[int, int]]]:
    """Группы участка: клетки (вдоль, поперёк). Между группами пустая линия."""
    strips = [range(max(start, 0), min(start + 2, width)) for start in range(shift - 3, width, 3) if start + 2 > 0]
    room = length - lead
    parts = max(-(-wanted // max(1, len(strips))), -(-(room + 1) // (LONGEST_GROUP + 1)))
    parts = max(1, min(parts, (room + 1) // 3))  # группе нужны хотя бы две клетки в длину и пустая за ними
    size = (room - parts + 1) // parts
    for strip in strips:
        for part in range(parts):
            start = lead + part * (size + 1)
            stop = length if part == parts - 1 else start + size
            yield [(along, across) for along in range(start, stop) for across in strip]


def _plant(bed: Bed, pairs: list[Pair], sideways: bool, shift: int, lead: int) -> dict[Pair, list[int]]:
    """Занимает группами весь участок. Возвращает клетки каждой пары по порядку."""
    length, width = (bed.rows, bed.cols) if sideways else (bed.cols, bed.rows)
    taken: dict[Pair, list[int]] = {}
    for number, group in enumerate(_groups(length, width, shift, lead, len(pairs))):
        pair = pairs[number % len(pairs)]
        for along, across in group:
            cell = along * bed.cols + across if sideways else across * bed.cols + along
            if bed.cells[cell] == BARE:
                bed.cells[cell] = pair[(along + across) % 2]
                taken.setdefault(pair, []).append(cell)
    return taken


def _prune(bed: Bed, pairs: list[Pair]) -> None:
    """Убирает кусты без пары, те, к которым не подойти с лейкой, и те, возле чьей пары новому цветку негде вырасти."""
    known = {frozenset(pair) for pair in pairs}
    while True:
        walk, extra, crowded = bed.walkable(), [], None
        for cell in bed.plants():
            mates = [other for other in bed.near(cell) if frozenset((bed.cells[cell], bed.cells[other])) in known]
            if not mates or not (bed.on_edge(cell) or walk.intersection(bed.near(cell))):
                extra.append(cell)
            elif crowded is None and all(bed.cells[near] != BARE for bush in (cell, *mates) for near in bed.near(bush)):
                crowded = cell
        if not extra and crowded is None:
            return
        # Тесные кусты убираем по одному: место первого может освободить землю для остальных.
        for cell in extra or [crowded]:
            bed.cells[cell] = BARE


def _thin(bed: Bed, groups: dict[Pair, list[int]], limits: dict[str, int]) -> None:
    """Оставляет столько кустов, сколько есть. Пары берут их по очереди, чтобы первая не забрала всё у остальных."""
    left, kept = Counter(limits), set()
    waiting = {
        pair: iter(
            [(cell, other) for cell in cells for other in bed.near(cell) if {bed.cells[cell], bed.cells[other]} == set(pair)]
        )
        for pair, cells in groups.items()
    }
    while waiting:
        for pair, couples in list(waiting.items()):
            couple = next((two for two in couples if kept.isdisjoint(two)), None)
            if couple is None or any(left[colour] < least for colour, least in Counter(pair).items()):
                del waiting[pair]
                continue
            kept.update(couple)
            left.subtract(pair)
    for cell in (cell for cells in groups.values() for cell in cells if cell not in kept):
        if left[bed.cells[cell]] > 0 and not kept.isdisjoint(bed.near(cell)):  # лишний куст рядом с парой добавит попыток
            kept.add(cell)
            left[bed.cells[cell]] -= 1
    for cell in bed.plants():
        if cell not in kept:
            bed.cells[cell] = BARE
