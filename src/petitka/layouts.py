"""Схемы посадки: где стоять каждой культуре, чтобы вырос нужный сорт.

Правила и шансы берутся из таблиц справочника (раздел farming). Соседями для наливного и удивительного сорта
считаются четыре стороны, для сказочного важен квадрат 2 на 2.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from math import ceil, prod

from .catalog import Catalog
from .words import count

GOALS = {
    "plump": "Наливной",
    "strange": "Удивительный",
    "dreamcrown": "Сказочный",
    "radiant": "Сияющий",
    "regular": "Обычный урожай",
}
MODES = {"collection": "Коллекция", "profit": "Прибыль", "recipes": "Для рецептов", "easy": "Меньше действий"}
PARENTS = ("plump", "strange")
CROWNS = ("dreamcrown", "radiant")
SOWN = ("grow", "mate", "new", "color")
MAX_SIDE = 16
PLOT_LIMIT, PLOT_START = 90, 35
YIELD, QUALITY, SPEED = "item.20080", "item.20081", "item.20082"
QUALITY_BONUS, YIELD_BONUS = 100, 60
# Вес сорта от соседей, таблица ухода (раздел care): такой же, три и больше таких, другой, другой у удобренной грядки.
SAME, CROWD, OTHER, FED = 5, 10, 5, 10
HELPFUL = 0.02  # прибавка к шансу раскраски, ради которой стоит сажать цветное кольцо
# Цветы нужного цвета, которые советует гайд Miracle Parade.
FLOWERS = {
    "Red": "forage.52022",
    "Yellow": "forage.52004",
    "Green or cyan": "forage.56204",
    "Cyan": "forage.50306",
    "Blue": "forage.50205",
    "Purple": "forage.56201",
}
CROP_COLORS = {
    "Red": "color:red",
    "Yellow": "color:yellow",
    "Green or cyan": "color:green",
    "Blue": "color:blue",
    "Purple": "color:purple",
}


def plants(n: int) -> str:
    return count(n, "растение", "растения", "растений")


def percent(part: float) -> str:
    """Проценты для игрока. Случайность не бывает полной, поэтому 100 не показываем."""
    value = min(99.0, part * 100)
    return f"{value:.1f}".replace(".", ",") if value < 10 and round(value, 1) != round(value) else str(round(value))


# Правила роста ------------------------------------------------------------------------------------


class Rules:
    """Таблицы фермерства, приведённые к виду «культура и очки → шанс»."""

    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        # После обновления справочника у новой культуры могут быть не все поля. Такую не показываем, пока её не дополнят.
        self.farm = {key: crop for key, crop in catalog.farm.items() if self._whole(crop)}
        self.levels = {row["level"]: row for row in catalog.table("farming", "levels")}
        self.grade_level = {"regular": 0, "stunted": 0, "plump": 1, "strange": 1, "dreamcrown": 6, "radiant": 12}
        self.items = {row["item"]: (key, row["grade"]) for key, crop in self.farm.items() for row in crop["grades"]}
        self.seed_level = {
            f"item.{row['itemId']}": level
            for level, entry in self.levels.items()
            for row in (entry.get("unlockedItems") or []) + (entry.get("reward") or [])
            if level <= 6 and row.get("itemId")
        }

    def _whole(self, crop: dict) -> bool:
        grades = {row["grade"] for row in crop["grades"] if row["item"] in self.catalog.items}
        return bool(crop["seed"] and crop["days"] and crop["stages"] and crop["harvests"]) and grades >= {
            "stunted",
            "regular",
            *PARENTS,
            *CROWNS,
        }

    def grade_item(self, crop: str, grade: str) -> str:
        return next(row["item"] for row in self.farm[crop]["grades"] if row["grade"] == grade)

    def sell(self, crop: str) -> int:
        return next(row["sell"] or 0 for row in self.farm[crop]["grades"] if row["grade"] == "regular")

    def _step(self, table: str, crop: str, points: int) -> dict:
        """Строка таблицы, до которой хватает очков. Если культуры в таблице ещё нет, берём строку для того же числа стадий."""
        name, stages = self.farm[crop]["en"], self.farm[crop]["stages"]
        peers = {info["en"] for info in self.farm.values() if info["stages"] == stages}
        rows = [
            (row, set(row["crops"]["en"].split(", "))) for row in self.catalog.table("farming", table) if row["points"] <= points
        ]
        own = [row for row, crops in rows if name in crops] or [row for row, crops in rows if crops & peers]
        return max(own, key=lambda row: row["points"])

    def odds(self, crop: str, watered: int, quality: bool = False, friend: bool = False) -> dict:
        """Шансы сортов в процентах: stunted, regular, rare (наливной или удивительный), top (сказочный)."""
        stages = self.farm[crop]["stages"]
        points = 1000 * watered + (QUALITY_BONUS if quality else 0) + (20 * watered if friend else 0)
        row = self._step("odds-one-stage" if stages == 1 else "odds-two-stage", crop, points)
        return {name: row.get(name) or 0 for name in ("stunted", "regular", "rare", "top")}

    def per_plant(self, crop: str, boosted: bool) -> float:
        """Сколько штук даёт политая грядка в среднем. Недостающие проценты таблицы считаем одной штукой."""
        row = self._step("yield", crop, 50 * self.farm[crop]["stages"] + (YIELD_BONUS if boosted else 0))
        return (100 + (row["two"] or 0) + 2 * (row["three"] or 0)) / 100

    def variants(self, crop: str) -> list[dict]:
        """Четыре сияющие раскраски культуры и цвет соседей, который помогает каждой."""
        name = self.farm[crop]["en"]
        rows = [row for row in self.catalog.table("farming", "radiant-colors") if row["crop"]["en"] == name]

        def boosted(aim: dict) -> float:
            """Соседи одного цвета усиливают сразу все раскраски этого цвета, а не только нужную."""
            color = aim["color"]["en"]
            return aim["boosted"] / sum(row["boosted"] if row["color"]["en"] == color else row["base"] for row in rows)

        return [
            {
                "item": row["variant"][0]["ref"],
                "color": row["color"]["en"],
                "color_ru": row["color"]["ru"].lower(),
                "base": row["base"] / sum(other["base"] for other in rows),
                "boosted": boosted(row),
            }
            for row in rows
        ]


# Геометрия --------------------------------------------------------------------------------------------


class Grid:
    """Поле как битовая маска: клетка (строка, столбец) это бит строка * ширина + столбец."""

    def __init__(self, rows: int, cols: int):
        self.rows, self.cols = rows, cols
        self.full = (1 << rows * cols) - 1
        self._left = sum(1 << row * cols for row in range(rows))
        self._right = self._left << cols - 1

    def bit(self, row: int, col: int) -> int:
        return 1 << row * self.cols + col if 0 <= row < self.rows and 0 <= col < self.cols else 0

    def sides(self, mask: int) -> tuple[int, int, int, int]:
        """Для каждой стороны: клетки, у которых сосед с этой стороны входит в маску."""
        return (mask << self.cols & self.full, mask >> self.cols, mask << 1 & ~self._left & self.full, mask >> 1 & ~self._right)

    def near(self, cell: int) -> list[int]:
        """Соседи клетки с четырёх сторон."""
        return self.cells(sum(self.sides(1 << cell)))

    def ring(self, mask: int) -> int:
        """Восемь клеток вокруг, без самой маски."""
        up, down, left, right = self.sides(mask)
        wide = mask | left | right
        return (up | down | wide | wide << self.cols & self.full | wide >> self.cols) & ~mask

    def touching(self, cells: int, mask: int) -> tuple[int, int]:
        """Сколько касаний у клеток с маской и у скольких клеток таких соседей три или больше."""
        a, b, c, d = (side & cells for side in self.sides(mask))
        return sum(side.bit_count() for side in (a, b, c, d)), (a & b & (c | d) | c & d & (a | b)).bit_count()

    def cells(self, mask: int) -> list[int]:
        return [index for index in range(self.rows * self.cols) if mask >> index & 1]

    def windows(self, free: int, amount: int) -> Iterator[int]:
        """Компактные заливки на amount клеток: прямоугольники разной ширины, последний ряд может быть неполным."""
        if free.bit_count() <= amount:
            yield free
            return
        whole = free == self.full
        for width in range(self.cols, 0, -1):
            for left in range(1 if whole else self.cols - width + 1):
                line = (1 << width) - 1 << left
                for top in range(1 if whole else self.rows):
                    if mask := self._pour(free, line, top, amount):
                        yield mask

    def _pour(self, free: int, line: int, top: int, amount: int) -> int:
        mask = 0
        for row in range(top, self.rows):
            part = free & line << row * self.cols
            missing = amount - mask.bit_count()
            if part.bit_count() >= missing:
                return mask | lowest(part, missing)
            mask |= part
        return 0


def lowest(mask: int, amount: int) -> int:
    """Первые amount клеток маски."""
    out = 0
    for _ in range(min(amount, mask.bit_count())):
        out |= mask & -mask
        mask &= mask - 1
    return out


def solid(grid: Grid, free: int, amount: int, same: int = 0, other: int = 0, busy: int = 0) -> int:
    """Сплошной блок одной культуры: у как можно большего числа грядок три одинаковых соседа.

    busy: клетки, где что-то растёт. При равном счёте выбирается блок, ради которого убирать придётся меньше.
    """

    def score(mask: int) -> tuple[int, int]:
        touches, crowded = grid.touching(mask, mask | same)
        return SAME * touches + CROWD * crowded - OTHER * grid.touching(mask, other & ~mask)[0], -(mask & busy).bit_count()

    return max(grid.windows(free, amount), key=score, default=0)


def checkered(grid: Grid, free: int, amount: int, same: int = 0, busy: int = 0) -> tuple[int, int]:
    """Шахматный порядок: клетки культуры и клетки её соседей."""
    dark = sum(grid.bit(row, col) for row in range(grid.rows) for col in range(grid.cols) if (row + col) % 2 == 0)

    def score(mask: int) -> tuple[int, int]:
        touches, crowded = grid.touching(mask, mask)
        return SAME * touches + CROWD * crowded, -(mask & busy).bit_count()

    area = max(grid.windows(free, amount), key=score, default=0)
    halves = [(area & dark, area & ~dark), (area & ~dark, area & dark)]
    # Одинаковый сосед с краю отнимает у растения не больше четверти шанса, целое растение дороже.
    return max(halves, key=lambda half: half[0].bit_count() - grid.touching(half[0], same & ~area)[0] / 4)


# Место для сказочного урожая ------------------------------------------------------------------------------

# Фигуры по правилам гайда Miracle Parade: P наливной, S удивительный, n новый росток. Рядом причина для игрока.
FIGURES = (
    (("nn", "PS", "nn"), "Пара стоит посередине и входит сразу в два квадрата, поэтому шанс есть у четырёх ростков вместо двух."),
    (("nn", "PS"), "Место есть только с одной стороны пары, поэтому шанс есть у двух ростков."),
    (("nP", "Sn"), "Пара стоит наискосок и входит только в один квадрат, поэтому шанс есть у двух ростков."),
    (("nSn", "nPn", "nSn"), "Запасной родитель встал по другую сторону пары, поэтому шанс есть у шести ростков вместо четырёх."),
    (
        (" nn ", "nPSn", "nSPn", " nn "),
        "Две пары стоят крестом: наливной и удивительный соседствуют со всех сторон, поэтому шанс есть у всех восьми ростков.",
    ),
    (("nnnn", "PSPS", "nnnn"), "Две пары стоят в один ряд, ростки по обе стороны от него, поэтому шанс есть у всех восьми."),
)


def _turned(figure: tuple[str, ...]) -> set[tuple[str, ...]]:
    """Все повороты фигуры, в том числе с переменой родителей местами."""
    out = set()
    for shape in (figure, tuple(row.translate(str.maketrans("PS", "SP")) for row in figure)):
        for _ in range(4):
            shape = tuple("".join(line) for line in zip(*shape[::-1], strict=True))
            out.add(shape)
    return out


TURNED = tuple((shape, why) for figure, why in FIGURES for shape in sorted(_turned(figure)))


@dataclass(frozen=True)
class Nest:
    """Родители сказочного урожая и новые ростки вокруг них: маски клеток."""

    plump: int
    strange: int
    new: int
    why: str

    @property
    def parents(self) -> int:
        return self.plump | self.strange


@dataclass(frozen=True)
class Ground:
    """Что сейчас на грядке. Все поля, кроме away, маски клеток."""

    free: int  # клетки, которые можно занять
    busy: int = 0  # из них с растениями, которые придётся выкопать
    young: int = 0  # ростки той же культуры, они сойдут за новые
    plump: int = 0  # спелые родители
    strange: int = 0
    away: tuple[int, int] = (0, 0)  # сколько наливных и удивительных ждёт на других грядках

    def digs(self, nest: Nest) -> int:
        """Что придётся выкопать ради этой фигуры."""
        return (nest.parents | nest.new & ~self.young) & self.busy

    def comes(self, nest: Nest) -> int:
        """Места родителей, на которые их ещё надо пересадить."""
        return nest.plump & ~self.plump | nest.strange & ~self.strange

    def without(self, nest: Nest) -> Ground:
        """Грядка после посадки. Пересаженные родители освобождают свои места."""
        used, freed, rest, away = nest.parents | nest.new, 0, [], []
        for standing, places, spare in zip((self.plump, self.strange), (nest.plump, nest.strange), self.away, strict=True):
            lack = (places & ~standing).bit_count() - (standing & used & ~places).bit_count()
            lifted = lowest(standing & ~used, lack)
            rest.append(standing & ~used & ~lifted)
            away.append(spare - lack + lifted.bit_count())
            freed |= lifted
        return replace(
            self,
            free=(self.free | freed) & ~used,
            young=self.young & ~used,
            plump=rest[0],
            strange=rest[1],
            away=(away[0], away[1]),
        )


def nests(grid: Grid, ground: Ground, sprouts: int, roomy: bool = False) -> tuple[list[Nest], Ground]:
    """Куда поставить пары, чтобы шанс был у самого большого числа ростков, а копать и пересаживать пришлось меньше.

    roomy оставляет вокруг место для растений нужного цвета. Вторым возвращает то, что осталось от грядки.
    """
    best: tuple[int, int] | None = None
    out: tuple[list[Nest], Ground] = [], ground
    for dense in (False, True):  # пары порознь или вплотную
        found, left, seeds, dug = [], ground, sprouts, 0
        while nest := max(_places(grid, left, seeds, roomy, dense), key=lambda option: option[0], default=(0, None))[1]:
            found.append(nest)
            seeds -= (nest.new & ~left.young).bit_count()
            dug += left.digs(nest).bit_count()
            left = left.without(nest)
        score = sum(nest.new.bit_count() for nest in found), -dug
        if best is None or score > best:
            best, out = score, (found, left)
    return out


def _places(grid: Grid, ground: Ground, seeds: int, roomy: bool, dense: bool) -> Iterator[tuple[tuple, Nest]]:
    have = ground.plump.bit_count() + ground.away[0], ground.strange.bit_count() + ground.away[1]
    for shape, why in TURNED:
        need = sum(row.count("P") for row in shape), sum(row.count("S") for row in shape)
        spare = have[0] - need[0], have[1] - need[1]
        # Запасного родителя берём, только если из-за него не распадётся другая пара.
        if min(spare) != min(have) - min(need) or min(spare) < 0 or min(need) > 1 and not dense:
            continue
        plump, strange, new = (
            sum(grid.bit(r, c) for r, row in enumerate(shape) for c, sign in enumerate(row) if sign == kind) for kind in "PSn"
        )
        for top in range(grid.rows - len(shape) + 1):
            for left in range(grid.cols - len(shape[0]) + 1):
                shift = top * grid.cols + left
                nest = Nest(plump << shift, strange << shift, new << shift, why)
                used, grown = nest.parents | nest.new, ground.plump | ground.strange
                if used & ~(ground.free | ground.young | grown) or nest.parents & ~(ground.free | grown):
                    continue
                kept = (nest.plump & ground.plump).bit_count(), (nest.strange & ground.strange).bit_count()
                # Родитель, который стоит не на своём месте фигуры, должен перейти на место в ней же.
                strays = (used & ground.plump).bit_count() - kept[0], (used & ground.strange).bit_count() - kept[1]
                if (
                    strays[0] > need[0] - kept[0]
                    or strays[1] > need[1] - kept[1]
                    or (nest.new & ~ground.young).bit_count() > seeds
                ):
                    continue
                chances = nest.new.bit_count() if dense else nest.new.bit_count() / min(need)
                room = (grid.ring(used) & ground.free).bit_count() if roomy else 0
                yield (chances, -ground.digs(nest).bit_count(), sum(kept), room, -shift), nest


# Выбор культур и схема целиком ----------------------------------------------------------------------------


@dataclass
class Farmer:
    """Что известно об игроке: семена и удобрения, цены, собранные сорта, нужды целей."""

    rules: Rules
    level: int | None = None
    counts: dict[str, int] = field(default_factory=dict)
    prices: dict[str, float] = field(default_factory=dict)
    collected: set[str] = field(default_factory=set)
    wanted: list[dict] = field(default_factory=list)  # [{"crop", "grade", "qty", "why"}]

    @property
    def catalog(self) -> Catalog:
        return self.rules.catalog

    def seeds(self, crop: str) -> int | None:
        return self.counts.get(self.rules.farm[crop]["seed"]["id"])

    def can_get(self, crop: str) -> bool:
        """Семена уже есть или их продаёт Гленн и уровень фермерства позволяет. До первого уровня считаем открытыми его семена."""
        info = self.rules.farm[crop]
        opened = self.level is None or self.rules.seed_level.get(info["seed"]["id"], 1) <= max(1, self.level)
        return bool(self.seeds(crop)) or bool(info["seed_price"]) and opened

    def price(self, crop: str) -> float:
        return self.prices.get(self.rules.grade_item(crop, "regular"), self.rules.sell(crop))

    def income(self, crop: str) -> float:
        """Выручка с одной грядки за день роста за вычетом семян."""
        info = self.rules.farm[crop]
        return self.price(crop) / info["days"] - (info["seed_price"] or 0) / info["days"] / info["harvests"]

    def missing(self, crop: str, grade: str) -> bool:
        return any(row["item"] not in self.collected for row in self.rules.farm[crop]["grades"] if row["grade"] == grade)


@dataclass(frozen=True)
class Request:
    goal: str
    rows: int
    cols: int
    mode: str = "collection"
    crop: str | None = None
    seeds: int | None = None
    variant: str | None = None
    blocked: frozenset[int] = frozenset()
    standing: dict[int, dict] = field(default_factory=dict)  # клетка → {"crop", "ripe", "grade", "keep", "lasts"}
    # Не трогать всё, что растёт. None: можно, только если пара готова, вокруг неё почти всегда надо что-то пересадить.
    # Редкое и то, что игрок решил оставить, не трогаем никогда.
    stay: bool | None = None
    away: dict[str, tuple[int, int]] = field(default_factory=dict)  # культура → наливные и удивительные на других грядках
    elsewhere: int = 0  # сколько растений на других грядках
    marked: bool = False  # грядка уже есть у игрока, и все шаги пройдут на ней по очереди


def rare(plant: dict) -> bool:
    return plant["grade"] in (*PARENTS, *CROWNS)


def lasts(plant: dict) -> bool:
    """Растение останется на грядке после ближайшего сбора."""
    return plant.get("lasts", not plant["ripe"])


def ready_parents(request: Request, crop: str) -> tuple[int, int]:
    """Сколько спелых наливных и удивительных этой культуры ждёт на этой и на других грядках."""
    grown = Counter(plant["grade"] for plant in request.standing.values() if plant["crop"] == crop and plant["ripe"])
    away = request.away.get(crop, (0, 0))
    return grown["plump"] + away[0], grown["strange"] + away[1]


def choose_crop(farmer: Farmer, request: Request) -> tuple[str, str]:
    """Культура для цели и причина выбора."""
    names, goal = farmer.rules.farm, request.goal
    if request.crop:
        return request.crop, "Культуру выбрали вы."
    if goal in CROWNS:
        grown = {crop: sum(map(bool, ready_parents(request, crop))) for crop in names}
        crop = max(names, key=lambda key: (grown[key], farmer.can_get(key)))
        if grown[crop]:
            return crop, "Готовая пара у вас уже есть." if grown[crop] == 2 else "Один родитель этой культуры уже вырос."
    crops = [crop for crop in names if farmer.can_get(crop)] or list(names)
    if request.mode == "recipes":
        # Почти весь урожай с любой схемы обычный, поэтому обычная нужда годится в причину для всякого сорта.
        rows = [row for row in farmer.wanted if row["crop"] in crops and row["grade"] in (goal, "regular")]
        if rows:
            row = max(rows, key=lambda row: (row["grade"] == goal, row["qty"]))
            return row["crop"], row["why"]
    if request.mode == "collection" and goal != "regular" and (left := [crop for crop in crops if farmer.missing(crop, goal)]):
        crop = max(left, key=lambda key: (farmer.seeds(key) or 0) > 0)
        return crop, "Этого сорта ещё нет в вашей коллекции." + (" Семена уже в сумке." if farmer.seeds(crop) else "")
    if request.mode == "easy":
        crop = max(crops, key=lambda key: (names[key]["harvests"], (farmer.seeds(key) or 0) > 0))
        if (times := names[crop]["harvests"]) > 1:
            return crop, f"Одна посадка даёт {count(times, 'сбор', 'сбора', 'сборов')}, пересаживать нужно реже."
    crop = max(crops, key=farmer.income)
    today = farmer.rules.grade_item(crop, "regular") in farmer.prices
    reason = f"Приносит больше всего монеток с грядки за день роста{', по сегодняшней цене рынка' if today else ''}."
    return crop, ("Для целей такой урожай сейчас не нужен. " if request.mode == "recipes" else "") + reason


def choose_mate(farmer: Farmer, request: Request, crop: str) -> str:
    """Вторая культура для шахматного порядка: созревает в один день с первой и полезна сама."""
    farm, needed = farmer.rules.farm, Counter()
    for row in farmer.wanted if request.mode == "recipes" else ():
        needed[row["crop"]] += row["qty"]
    others = [key for key in farm if key != crop and farmer.can_get(key)] or [key for key in farm if key != crop]
    return max(
        others,
        key=lambda key: (
            farm[key]["days"] == farm[crop]["days"],
            needed[key],
            request.mode == "collection" and farmer.missing(key, "strange"),
            (farmer.seeds(key) or 0) > 0,
            farmer.income(key),
        ),
    )


class Planner:
    """Собирает ответ генератора: один или несколько шагов со схемами, числами и объяснением."""

    def __init__(self, farmer: Farmer, request: Request):
        self.farmer, self.request, self.rules = farmer, request, farmer.rules
        self.farm, self.standing = farmer.rules.farm, request.standing
        self.grid = Grid(request.rows, request.cols)
        self.crop, self.crop_why = choose_crop(farmer, request)
        ready = ready_parents(request, self.crop) if request.goal in CROWNS else (1, 1)
        self.lacking = [grade for grade, amount in zip(PARENTS, ready, strict=True) if not amount]
        self.stay = request.stay if request.stay is not None else request.goal not in CROWNS or bool(self.lacking)
        self.open = self.grid.full & ~sum(1 << cell for cell in request.blocked)
        fixed = self._mask(lambda plant: self.stay or plant.get("keep") or rare(plant))
        self.free = self.open & ~fixed
        self.loose = self.free & self._mask(lambda plant: True)
        self.room = max(0, PLOT_LIMIT - request.elsewhere - fixed.bit_count())
        self.limit = min(self.room, request.seeds or PLOT_LIMIT)
        self.quality = request.mode != "easy" and (farmer.level is None or farmer.level >= 3 or bool(farmer.counts.get(QUALITY)))

    def plan(self) -> dict:
        goal, level = self.request.goal, self.farmer.level
        need, steps = self.rules.grade_level[goal], self._steps()
        return {
            "goal": goal,
            "goal_name": GOALS[goal],
            "mode": self.request.mode,
            "crop": self._crop(self.crop),
            "crop_why": self.crop_why,
            "level": level,
            "locked": None if level is None or level >= need else {"need": need, "have": level, "path": self._path(level, need)},
            "stay": self.stay,
            "steps": steps,
            "full": None if steps else self._full(),
            "variants": [
                {**row, "item": self.farmer.catalog.brief(row["item"]), "have": row["item"] in self.farmer.collected}
                for row in self.rules.variants(self.crop)
            ]
            if goal == "radiant"
            else [],
        }

    def _steps(self) -> list[dict]:
        goal, level = self.request.goal, self.farmer.level
        if goal in CROWNS and level != 0:
            return self._crown()
        if not self.free or not self.limit:
            return []
        if goal == "regular" or level == 0:
            return [self._ordinary(self.free, self.limit)]
        return [self._plump() if goal == "plump" else self._strange()]

    def _full(self) -> str:
        """Почему сажать некуда."""
        if not self.room:
            return f"На огороде уже {plants(PLOT_LIMIT)}, больше игра держать не даёт."
        if self._removable():
            return "Соберите урожай или разрешите занять клетки, выключив «Оставить всё, что растёт»."
        return "Все клетки заняты. Выберите другую грядку или новую."

    def _removable(self) -> bool:
        """Есть ли растения, которые мешают только из-за выбранной настройки."""
        return self.stay and any(not plant.get("keep") and not rare(plant) for plant in self.standing.values())

    def _crop(self, key: str) -> dict:
        return {"key": key, "item": self.farmer.catalog.brief(self.rules.grade_item(key, "regular"))}

    def _path(self, level: int, need: int) -> list[dict]:
        return [
            {"level": step, "goal": self.rules.levels[step]["goal"]["ru"], "perk": self.rules.levels[step]["perk"]["ru"]}
            for step in range(level + 1, need + 1)
        ]

    def _mask(self, test: Callable[[dict], bool]) -> int:
        return sum(1 << cell for cell, plant in self.standing.items() if test(plant))

    def _name(self, crop: str) -> str:
        return self.farm[crop]["ru"].lower()

    # Шаги ---------------------------------------------------------------------

    def _ordinary(self, free: int, limit: int) -> dict:
        """Обычный урожай: полосы культур. Для рецептов каждой культуры столько, сколько не хватает."""
        parts, why, needs = {self.crop: limit}, [], {}
        if self.request.mode == "recipes" and not self.request.crop:
            for row in self.farmer.wanted:
                if row["grade"] == "regular":
                    needs.setdefault(row["crop"], []).append(row)
        if needs:
            parts, left, short = {}, min(limit, free.bit_count()), []
            for crop, rows in needs.items():
                wanted = ceil(sum(row["qty"] for row in rows) / self.farm[crop]["harvests"])
                if amount := min(wanted, left):
                    parts[crop] = amount
                    why += [f"{self.farm[crop]['ru']}: {row['why'][0].lower()}{row['why'][1:]}" for row in rows]
                if amount < wanted:
                    short.append(self._name(crop))
                left -= amount
            if short:
                why.append(f"На всё места не хватило: {', '.join(short)}.")
        area = self.grid.cells(solid(self.grid, free, min(limit, sum(parts.values())), busy=self.loose))
        cells = self._blank()
        for crop, amount in parts.items():
            for cell in area[:amount]:
                cells[cell] = {"role": "grow", "crop": crop}
            area = area[amount:]
        why += [
            "Одинаковые культуры стоят рядом: так их быстрее сажать, поливать и собирать.",
            "При ежедневном поливе четыре одинаковых соседа не приводят вредителей, а без полива риск растёт.",
        ]
        boost = self.request.mode in ("profit", "recipes") and (self.farmer.level is None or self.farmer.level >= 2)
        title = f"Обычный урожай: {', '.join(self._name(crop) for crop in parts)}"
        return self._step("regular", title, cells, why, ["farm.watering", "farm.pests"], feed=YIELD if boost else None)

    def _amount(self) -> int:
        """В лёгком режиме хватит небольшой грядки, если игрок не назвал число сам."""
        return min(self.limit, 9) if self.request.mode == "easy" and not self.request.seeds else self.limit

    def _plump(self) -> dict:
        cells, why = self._block(self.free, self._amount())
        return self._step(
            "plump", f"Блок для наливного: {self._name(self.crop)}", cells, why, ["farm.plump", "farm.diagonal", "farm.odds"]
        )

    def _block(self, free: int, amount: int) -> tuple[list[dict | None], list[str]]:
        same = self._mask(lambda plant: plant["crop"] == self.crop)
        mask = solid(self.grid, free, amount, same, self._mask(lambda plant: plant["crop"] != self.crop), self.loose)
        cells = self._blank()
        for cell in self.grid.cells(mask):
            cells[cell] = {"role": "grow", "crop": self.crop}
        why = ["Наливной сорт любит соседей той же культуры, поэтому растения стоят как можно плотнее."]
        if crowded := self.grid.touching(mask, mask | same)[1]:
            why.append(
                f"Три и больше таких соседа будут у {crowded} из {mask.bit_count()}: у них лучший сорт чаще уходит в наливной."
            )
        return cells, [*why, "Соседи считаются с четырёх сторон, диагональ в расчёт не взята."]

    def _strange(self) -> dict:
        cells, why, mate = self._chess(self.free, self._amount())
        title = f"Шахматный порядок: {self._name(self.crop)} и {self._name(mate)}"
        return self._step("strange", title, cells, why, ["farm.strange", "farm.diagonal", "farm.odds"])

    def _chess(self, free: int, amount: int) -> tuple[list[dict | None], list[str], str]:
        mate, cells = choose_mate(self.farmer, self.request, self.crop), self._blank()
        same = self._mask(lambda plant: plant["crop"] == self.crop)
        main, side = checkered(self.grid, free, amount, same, self.loose)
        for mask, crop, role in ((main, self.crop, "grow"), (side, mate, "mate")):
            for cell in self.grid.cells(mask):
                cells[cell] = {"role": role, "crop": crop}
        total, sown = (main | side).bit_count(), self.grid.cells(main | side)
        crops = [spot and spot.get("crop") for spot in cells]
        twins = sum(crops[cell] in {crops[near] for near in self.grid.near(cell)} for cell in sown)
        why = [
            "Удивительный сорт любит соседей другой культуры, поэтому две культуры чередуются в шахматном порядке.",
            f"У {twins} из {total} рядом уже растёт такая же культура: у них лучший сорт иногда уходит в наливной."
            if twins
            else "Рядом нет одинаковых растений, и лучший сорт не уходит в наливной.",
        ]
        if varied := self.grid.touching(main | side, main | side)[1]:
            why.append(f"У {varied} из {total} три и больше разных соседа: на них реже заводятся вредители.")
        why.append(
            f"{self.farm[mate]['ru']} созревает в тот же день и тоже может вырасти удивительной культурой."
            if self.farm[mate]["days"] == self.farm[self.crop]["days"]
            else "Вторая культура созревает в другой день."
        )
        return cells, why, mate

    def _crown(self) -> list[dict]:
        """Сначала недостающие родители, затем грядка для сказочного урожая."""
        opened = self.farmer.level is None or self.farmer.level >= self.rules.grade_level["dreamcrown"]
        if not self.lacking:
            bed = self._crown_bed(False)
            free, limit = self.free & ~self.loose, min(self.limit, self._spare())  # ради обычного урожая ничего не выкапываем
            if opened or not free or not limit:
                return [bed]
            waiting = self._ordinary(free, limit)
            waiting["note"] = "Каждый сбор приближает 6 уровень, а готовая пара подождёт на грядке."
            return [waiting, bed]
        if not self.free or not self.limit:
            return []
        steps = self._pair() if len(self.lacking) == 2 else [self._plump() if self.lacking == ["plump"] else self._strange()]
        for step in steps:
            step["note"] = "Собирать наливной и удивительный не нужно: они должны остаться на грядке спелыми."
        return [*steps, self._crown_bed(True)]

    def _pair(self) -> list[dict]:
        """Блок и шахматы на одной грядке, если хватает места, иначе два шага."""
        rows, cols = self.request.rows, self.request.cols
        if min(rows, cols) < 3 or max(rows, cols) < 6 or self.limit < 18:
            return [self._plump(), self._strange() | {"later": self.request.marked}]
        along = cols >= rows
        half = sum(
            self.grid.bit(row, col)
            for row in range(rows)
            for col in range(cols)
            if (col if along else row) < (cols if along else rows) // 2
        )
        block, _ = self._block(self.free & half, self.limit // 2)
        chess, _, mate = self._chess(self.free & ~half, self.limit // 2)
        cells = [a if a and a["role"] == "grow" else b for a, b in zip(block, chess, strict=True)]
        why = [
            "Грядка разделена пополам, так оба родителя могут вырасти одновременно.",
            "Сплошной блок даёт наливной: ему нужны соседи той же культуры.",
            f"Шахматный порядок даёт удивительный: ему нужны соседи другой культуры, здесь это {self._name(mate)}.",
        ]
        title = f"Вырастить пару: {self._name(self.crop)}"
        return [self._step("pair", title, cells, why, ["farm.plump", "farm.strange", "farm.odds"])]

    def _crown_bed(self, later: bool) -> dict:
        """later: родителей ещё нет, грядка рисуется на будущее и считает место свободным от нынешних посадок."""
        goal, name, need = self.request.goal, self._name(self.crop), self.rules.grade_level["dreamcrown"]
        ground = Ground(self.open, away=(1, 1)) if later else self._ground()
        sprouts = min(self.request.seeds or PLOT_LIMIT, PLOT_LIMIT if later else self._spare())
        found, left = nests(self.grid, ground, sprouts, goal == "radiant")
        cells, used = self._blank(standing=not later), 0
        if not found:
            return self._step(goal, f"Сказочный сорт: {name}", cells, self._cramped(), ["farm.dreamcrown-layout"], later=later)
        for nest in found:
            used |= nest.parents | nest.new
        for cell in self.grid.cells((ground.plump | ground.strange) & ~(left.plump | left.strange | used)):
            cells[cell] = None  # этого родителя забирают отсюда на место по схеме
        for nest in found:
            for role, mask in (("plump", nest.plump), ("strange", nest.strange), ("new", nest.new)):
                for cell in self.grid.cells(mask):
                    cells[cell] = {"role": role, "crop": self.crop}
        why = [
            "Для сказочного сорта в квадрате 2 на 2 нужны спелые наливной и удивительный и два новых ростка той же культуры.",
            *dict.fromkeys(nest.why for nest in found),
            "Одна пара даёт один сказочный урожай: он займёт весь квадрат, а родители исчезнут.",
            "Не вырос с первого раза: соберите только новые ростки и попробуйте снова вокруг той же пары.",
        ]
        if not later and left.away != ground.away:
            why.insert(0, "Недостающий родитель ждёт на другой грядке, выкопайте его там.")
        fresh, came = sum(nest.new.bit_count() for nest in found), any(ground.comes(nest) for nest in found)
        if came and any(self.standing[cell].get("age") for cell in self.grid.cells(ground.young & used)):
            why.append("У ростков старше одного дня шанс появится со следующего сбора: пара нужна рядом с первого дня.")
        facts = ["farm.dreamcrown", "farm.dreamcrown-layout", "farm.dreamcrown-chance", "farm.parents"]
        if goal == "radiant":
            why += self._paint(cells, self.open if later else self.free, self._spare() - fresh)
            facts += ["farm.radiant", "farm.radiant-colors"]
        title = f"Грядка для {'сияющего' if goal == 'radiant' else 'сказочного'} сорта: {name}"
        step = self._step(goal, title, cells, why, facts, fresh=fresh, later=later)
        step["note"] = "Наливной и удивительный должны стоять на грядке всё время, пока растут новые."
        if self.farmer.level is not None and self.farmer.level < need:
            step["locked"] = f"Откроется на {need} уровне фермерства. Пара подождёт: спелое на грядке не портится."
        return step

    def _ground(self) -> Ground:
        plump, strange = (
            self._mask(lambda plant, grade=grade: plant["crop"] == self.crop and plant["ripe"] and plant["grade"] == grade)
            for grade in PARENTS
        )
        young = self._mask(lambda plant: self._grows(plant, self.crop) and not plant.get("keep"))
        # С другой грядки берём только того, кого здесь нет: чужую пару не разоряем.
        away = self.request.away.get(self.crop, (0, 0))
        lack = tuple(min(1, spare) if not here else 0 for spare, here in zip(away, (plump, strange), strict=True))
        return Ground(self.free, self.loose, young, plump, strange, lack)

    def _spare(self) -> int:
        """Сколько ещё растений можно держать, ничего не убирая."""
        return max(0, PLOT_LIMIT - self.request.elsewhere - len(self.standing))

    def _cramped(self) -> list[str]:
        why = "Здесь не хватает места. Нужен свободный квадрат 2 на 2, а лучше прямоугольник 2 на 3."
        if self._removable():
            return [why, "Выключите «Оставить всё, что растёт», и схема покажет, что пересадить."]
        return [why, "Выберите другую грядку или новую: спелых родителей можно выкопать целиком и пересадить."]

    def _paint(self, cells: list[dict | None], free: int, room: int) -> list[str]:
        """Растения нужного цвета вокруг грядки сдвигают раскраску сияющего урожая."""
        low, high = (
            self.rules.odds(self.crop, self.farm[self.crop]["stages"], quality=quality)["top"] / 1000 for quality in (False, True)
        )
        why = [
            "С 12 уровня сказочный иногда вырастает сияющим, это не меньше 10% сказочных: "
            f"на каждый росток примерно от {percent(low)} до {percent(high)}%."
        ]
        rows, name = self.rules.variants(self.crop), self.farmer.catalog.name
        if not rows:
            return [*why, "Какой цвет соседей помогает этой культуре, пока неизвестно."]
        aim = next((row for row in rows if row["item"] == self.request.variant), None) or next(
            (row for row in rows if row["item"] not in self.farmer.collected), rows[0]
        )
        if aim["boosted"] < aim["base"] + HELPFUL:
            return [
                *why,
                f"Для сорта «{name(aim['item'])}» цветные соседи не нужны: цвет «{aim['color_ru']}» усиливает сразу несколько "
                f"раскрасок, и шанс остаётся около {percent(aim['base'])}% среди сияющих.",
            ]
        core = sum(1 << cell for cell, spot in enumerate(cells) if spot and spot["role"] in (*PARENTS, "new"))
        spot = self._tint(aim["color"])
        ring = [cell for cell in self.grid.cells(self.grid.ring(core) & free) if cells[cell] is None]
        for cell in ring if "flower" in spot else ring[: max(0, room)]:
            cells[cell] = dict(spot)
        return [
            *why,
            f"Вокруг растения подходящего цвета ({aim['color_ru']}). Они сдвигают окраску к сорту «{name(aim['item'])}»: "
            f"по весам Miracle Parade примерно с {percent(aim['base'])}% до {percent(aim['boosted'])}% среди сияющих.",
            "Сколько таких растений достаточно, неизвестно. Считаются цветы, деревья, кусты и другие культуры рядом.",
        ]

    def _tint(self, color: str) -> dict:
        """Чем окружить грядку: культурой нужного цвета, а если такой нет, цветком. Двухцветные культуры в конце очереди."""

        def colors(crop: str) -> list[str]:
            tags = self.farmer.catalog.items[self.rules.grade_item(crop, "regular")].get("tags") or ()
            return [tag for tag in tags if tag.startswith("color:")]

        crops = [
            crop
            for crop, info in self.farm.items()
            if crop != self.crop and info["seed_price"] and self.farmer.can_get(crop) and CROP_COLORS.get(color) in colors(crop)
        ]
        if crops:
            return {"role": "color", "crop": max(crops, key=lambda crop: (-len(colors(crop)), self.farmer.income(crop)))}
        return {"role": "color", "flower": FLOWERS[color]}

    # Числа ----------------------------------------------------------------------

    def _blank(self, standing: bool = True) -> list[dict | None]:
        cells: list[dict | None] = [None] * (self.request.rows * self.request.cols)
        for cell in self.request.blocked:
            cells[cell] = {"role": "block"}
        for cell, plant in self.standing.items() if standing else ():
            cells[cell] = {"role": "stay", "crop": plant["crop"], "grade": plant["grade"]}
        return cells

    def _step(
        self,
        goal: str,
        title: str,
        cells: list[dict | None],
        why: list[str],
        facts: list[str],
        *,
        feed: str | None = None,
        fresh: int = 0,
        later: bool = False,
    ) -> dict:
        """fresh: у скольких ростков есть шанс на сказочный сорт."""
        if goal != "regular" and self.quality:
            feed = QUALITY
        sown = {cell: spot["crop"] for cell, spot in enumerate(cells) if spot and spot["role"] in SOWN and spot.get("crop")}
        here = {} if later else self.standing
        grown = {cell for cell, crop in sown.items() if cell in here and self._grows(here[cell], crop)}
        parents = [cell for cell, spot in enumerate(cells) if spot and spot["role"] in PARENTS]
        moves = [] if later else [cell for cell in parents if not self._stands(cell, cells[cell]["role"])]
        dig = [cell for cell in (*parents, *sown) if self.loose >> cell & 1 and cell in here and cell not in grown]
        planted, total = Counter(crop for cell, crop in sown.items() if cell not in grown), Counter(sown.values())
        main = [self.farm[crop] for crop in (total if goal == "regular" else [self.crop])]
        harvest = {crop: amount * self.farm[crop]["harvests"] for crop, amount in total.items()}
        after = self.request.elsewhere + len(here) - len(dig) + planted.total()
        chance = self._chances(goal, cells, fresh)
        if goal in PARENTS and not chance:
            why = ["Растению без соседей этим сортом не стать. Посадите рядом хотя бы два.", *why]
        return {
            "goal": goal,
            "title": title,
            "rows": self.request.rows,
            "cols": self.request.cols,
            "cells": cells,
            "why": [*self._chores(len(moves), len(dig)), *why],
            "facts": facts,
            "later": later,
            "legend": self._legend(cells),
            "seeds": self._seeds(planted),
            "plants": total.total(),
            "fertilizer": {
                **self.farmer.catalog.brief(feed),
                "have": self.farmer.counts.get(feed),
                "need": sum(cells[cell]["role"] != "color" for cell in sown),
            }
            if feed and sown
            else None,
            "waterings": max(info["stages"] for info in main),
            "days": max(info["days"] for info in main),
            "harvests": max(info["harvests"] for info in main),
            "harvest": None
            if fresh
            else [
                sum(harvest.values()),
                round(sum(amount * self.rules.per_plant(crop, feed == YIELD) for crop, amount in harvest.items())),
            ],
            "money": None if fresh else round(sum(amount * self.farmer.price(crop) for crop, amount in harvest.items())),
            "chance": chance,
            "note": None,
            "limit": f"На огороде станет {plants(after)}. На старте в игре {PLOT_START} мест, больше даёт Лука-древо."
            if planted and after > PLOT_START and not later
            else None,
            "locked": None,
        }

    @staticmethod
    def _grows(plant: dict, crop: str) -> bool:
        """Здесь уже растёт то, что просит схема, и новое семя не нужно."""
        return plant["crop"] == crop and lasts(plant) and not rare(plant)

    def _stands(self, cell: int, grade: str) -> bool:
        plant = self.standing.get(cell)
        return bool(plant and plant["ripe"] and plant["crop"] == self.crop and plant["grade"] == grade)

    @staticmethod
    def _chores(moves: int, dig: int) -> list[str]:
        """Что сделать на грядке до посадки."""
        out = []
        if dig:
            out.append(f"Освободите место: {plants(dig)}. Спелое соберите, растущее можно выкопать целиком и посадить рядом.")
        if moves:
            out.append("Выкопайте родителей лопатой целиком и пересадите на отмеченные места. Сорванный плод не подойдёт.")
        return out

    def _legend(self, cells: list[dict | None]) -> list[dict]:
        texts = {
            "plump": "спелый наливной, не собирать",
            "strange": "спелый удивительный, не собирать",
            "new": "новый росток",
            "grow": "сажаем",
            "mate": "сосед другой культуры",
            "color": "растение нужного цвета",
            "stay": "уже растёт",
        }
        counts = Counter(
            (cell["role"], cell.get("crop"), cell.get("flower"), cell.get("grade"))
            for cell in cells
            if cell and cell["role"] != "block"
        )
        rows = []
        for (role, crop, flower, grade), amount in counts.items():
            shown = role if role in PARENTS else grade or "regular"
            item = flower or self.rules.grade_item(crop, shown)
            rows.append(
                {
                    "role": role,
                    "item": self.farmer.catalog.brief(item),
                    "text": texts[role],
                    "count": amount,
                    "crop": crop,
                    "grade": grade,
                }
            )
        return sorted(rows, key=lambda row: list(texts).index(row["role"]))

    def _seeds(self, planted: Counter) -> list[dict]:
        rows = []
        for crop, amount in planted.most_common():
            info, have = self.farm[crop], self.farmer.seeds(crop)
            buy = max(0, amount - (have or 0))
            limit = info["seed_limit"]
            rows.append(
                {
                    "item": self.farmer.catalog.brief(info["seed"]["id"]),
                    "crop": crop,
                    "qty": amount,
                    "have": have,
                    "buy": buy,
                    "price": info["seed_price"],
                    "cost": buy * info["seed_price"] if info["seed_price"] else None,
                    "limit": limit,
                    "days": ceil(buy / limit) if limit else None,
                    "where": self.farmer.catalog.items[info["seed"]["id"]].get("how"),
                }
            )
        return rows

    def _chances(self, goal: str, cells: list[dict | None], fresh: int) -> list[dict]:
        """Шанс за один сбор: без удобрения и с «Суперкачеством» (в лёгком режиме: с поливом друга)."""
        stages = self.farm[self.crop]["stages"]
        plain = self.rules.odds(self.crop, stages)
        better = self.rules.odds(self.crop, stages, quality=self.quality, friend=not self.quality)
        if fresh:
            return [self._chance("dreamcrown", *([odds["top"] / 100] * fresh for odds in (plain, better)))]
        out = []
        for grade in {"plump": ("plump",), "strange": ("strange",), "pair": PARENTS}.get(goal, ()):
            parts = [
                [odds["rare"] / 100 * share for share in self._shares(cells, grade, fed)]
                for odds, fed in ((plain, False), (better, self.quality))
            ]
            if any(parts[0]):
                out.append(self._chance(grade, *parts))
        return out

    def _chance(self, grade: str, plain: list[float], better: list[float]) -> dict:
        """plain и better: шанс каждого растения. Те, у кого его нет, в счёт не идут."""
        parts = [[part for part in row if part] for row in (plain, better)]
        return {
            "grade": grade,
            "name": GOALS[grade],
            "plants": len(parts[0]),
            "each": [percent(sum(row) / len(row)) for row in parts],
            "equal": len(set(parts[0])) == 1,
            "any": [percent(1 - prod(1 - part for part in row)) for row in parts],
            "with": "с удобрением «Суперкачество»" if self.quality else "если каждый день поливает и друг",
        }

    def _shares(self, cells: list[dict | None], grade: str, fed: bool) -> list[float]:
        """Какая часть лучшего сорта достаётся наливному или удивительному у каждого растения нужной культуры.

        Делят её веса от соседей. У растения без соседей весов нет, и ни одним из этих сортов оно не станет.
        """
        planted = {cell: spot["crop"] for cell, spot in enumerate(cells) if spot and spot.get("crop")}
        out = []
        for cell, spot in enumerate(cells):
            if spot and spot["role"] in SOWN and spot.get("crop") == self.crop:
                near = [planted[other] for other in self.grid.near(cell) if other in planted]
                same = near.count(self.crop)
                weight = {
                    "plump": SAME * same + CROWD * (same > 2),
                    "strange": OTHER * (len(near) - same) + FED * (fed and len(near) > same),
                }
                out.append(weight[grade] / sum(weight.values()) if near else 0.0)
        return out
