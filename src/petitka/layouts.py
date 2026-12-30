"""Схемы посадки: где стоять каждой культуре, чтобы вырос нужный сорт.

Правила и шансы берутся из таблиц справочника (раздел farming). Соседями для наливного и удивительного сорта
считаются четыре стороны, для сказочного важен квадрат 2 на 2.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from math import ceil

from .catalog import Catalog

GOALS = {
    "plump": "Наливной",
    "strange": "Удивительный",
    "dreamcrown": "Сказочный",
    "radiant": "Сияющий",
    "regular": "Обычный урожай",
}
MODES = {"collection": "Коллекция", "profit": "Прибыль", "recipes": "Для рецептов", "easy": "Меньше действий"}
CROWNS = ("dreamcrown", "radiant")
MAX_SIDE = 16
PLOT_LIMIT = 90
YIELD, QUALITY, SPEED = "item.20080", "item.20081", "item.20082"
QUALITY_BONUS, YIELD_BONUS = 100, 60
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


def words(n: int, one: str, few: str, many: str) -> str:
    tail = n % 100
    form = many if 10 < tail < 20 else one if n % 10 == 1 else few if 1 < n % 10 < 5 else many
    return f"{n} {form}"


def plants(n: int) -> str:
    return words(n, "растение", "растения", "растений")


def percent(part: float) -> str:
    """Проценты для игрока. Случайность не бывает полной, поэтому 100 не показываем."""
    value = min(99.0, part * 100)
    return f"{value:.1f}".replace(".", ",") if value < 10 and round(value, 1) != round(value) else str(round(value))


# Правила роста ------------------------------------------------------------------------------------


class Rules:
    """Таблицы фермерства, приведённые к виду «культура и очки → шанс»."""

    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        self.levels = {row["level"]: row for row in catalog.table("farming", "levels")}
        self.grade_level = {"regular": 0, "stunted": 0, "plump": 1, "strange": 1, "dreamcrown": 6, "radiant": 12}
        self.items = {row["item"]: (key, row["grade"]) for key, crop in catalog.farm.items() for row in crop["grades"]}
        self.seed_level = {
            f"item.{row['itemId']}": level
            for level, entry in self.levels.items()
            for row in (entry.get("unlockedItems") or []) + (entry.get("reward") or [])
            if level <= 6 and row.get("itemId")
        }

    def grade_item(self, crop: str, grade: str) -> str:
        return next(row["item"] for row in self.catalog.farm[crop]["grades"] if row["grade"] == grade)

    def sell(self, crop: str, grade: str = "regular") -> int:
        return next(row["sell"] for row in self.catalog.farm[crop]["grades"] if row["grade"] == grade)

    def _step(self, table: str, crop: str, points: int) -> dict:
        name = self.catalog.farm[crop]["en"]
        rows = [
            row
            for row in self.catalog.table("farming", table)
            if name in row["crops"]["en"].split(", ") and row["points"] <= points
        ]
        return max(rows, key=lambda row: row["points"])

    def odds(self, crop: str, watered: int, quality: bool = False, friend: bool = False) -> dict:
        """Шансы сортов в процентах: stunted, regular, rare (наливной или удивительный), top (сказочный)."""
        stages = self.catalog.farm[crop]["stages"]
        points = 1000 * watered + (QUALITY_BONUS if quality else 0) + (20 * watered if friend else 0)
        row = self._step("odds-one-stage" if stages == 1 else "odds-two-stage", crop, points)
        return {name: row.get(name) or 0 for name in ("stunted", "regular", "rare", "top")}

    def per_plant(self, crop: str, boosted: bool) -> float:
        """Сколько штук даёт политая грядка в среднем. Недостающие проценты таблицы считаем одной штукой."""
        row = self._step("yield", crop, 50 * self.catalog.farm[crop]["stages"] + (YIELD_BONUS if boosted else 0))
        return (100 + (row["two"] or 0) + 2 * (row["three"] or 0)) / 100

    def variants(self, crop: str) -> list[dict]:
        """Четыре сияющие раскраски культуры и цвет соседей, который помогает каждой."""
        name = self.catalog.farm[crop]["en"]
        rows = [row for row in self.catalog.table("farming", "radiant-colors") if row["crop"]["en"] == name]
        total = sum(row["base"] for row in rows)
        return [
            {
                "item": row["variant"][0]["ref"],
                "color": row["color"]["en"],
                "color_ru": row["color"]["ru"].lower(),
                "base": row["base"] / total,
                "boosted": row["boosted"] / (total - row["base"] + row["boosted"]),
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

    def windows(self, free: int, count: int) -> Iterator[int]:
        """Компактные заливки на count клеток: прямоугольники разной ширины, последний ряд может быть неполным."""
        if free.bit_count() <= count:
            yield free
            return
        whole = free == self.full
        for width in range(self.cols, 0, -1):
            for left in range(1 if whole else self.cols - width + 1):
                line = (1 << width) - 1 << left
                for top in range(1 if whole else self.rows):
                    if mask := self._pour(free, line, top, count):
                        yield mask

    def _pour(self, free: int, line: int, top: int, count: int) -> int:
        mask = 0
        for row in range(top, self.rows):
            part = free & line << row * self.cols
            missing = count - mask.bit_count()
            if part.bit_count() >= missing:
                for _ in range(missing):
                    mask |= part & -part
                    part &= part - 1
                return mask
            mask |= part
        return 0


@dataclass(frozen=True)
class Pair:
    """Пара родителей сказочного урожая и клетки новых растений вокруг неё."""

    plump: tuple[int, ...]
    strange: tuple[int, ...]
    new: tuple[int, ...]


def solid(grid: Grid, free: int, count: int, same: int = 0, other: int = 0) -> int:
    """Сплошной блок одной культуры: у как можно большего числа грядок три одинаковых соседа."""

    def score(mask: int) -> int:
        touches, crowded = grid.touching(mask, mask | same)
        return 5 * touches + 10 * crowded - 5 * grid.touching(mask, other)[0]

    return max(grid.windows(free, count), key=score, default=0)


def checkered(grid: Grid, free: int, count: int, same: int = 0) -> tuple[int, int]:
    """Шахматный порядок: клетки культуры и клетки её соседей."""
    dark = sum(grid.bit(row, col) for row in range(grid.rows) for col in range(grid.cols) if (row + col) % 2 == 0)

    def score(mask: int) -> int:
        touches, crowded = grid.touching(mask, mask)
        return 5 * touches + 10 * crowded

    area = max(grid.windows(free, count), key=score, default=0)
    halves = [(area & dark, area & ~dark), (area & ~dark, area & dark)]
    return max(halves, key=lambda half: half[0].bit_count() - 4 * grid.touching(half[0], same)[0])


def crown_pairs(
    grid: Grid, free: int, plump: set[int], strange: set[int], young: int, count: int, roomy: bool = False
) -> list[Pair]:
    """Расставляет пары: сначала там, где работают оба квадрата, затем там, где родителей не надо пересаживать.

    roomy оставляет вокруг место для растений нужного цвета.
    """
    found: list[Pair] = []
    whole = free
    plump, strange = set(plump), set(strange)
    while len(found) < count:
        best = max(_pair_options(grid, free, plump, strange, young, roomy), key=lambda option: option[0], default=None)
        if best is None:
            break
        pair = best[1]
        found.append(pair)
        used = sum(1 << cell for cell in (*pair.plump, *pair.strange, *pair.new))
        free &= ~(used | grid.ring(used))
        young &= ~used
        plump -= set(pair.plump)
        strange -= set(pair.strange)
    if count == 2 and sum(len(pair.new) for pair in found) < 8 and not plump and not strange and (cross := _cross(grid, whole)):
        return [cross]
    return found


def _pair_options(
    grid: Grid, free: int, plump: set[int], strange: set[int], young: int, roomy: bool
) -> Iterator[tuple[tuple, Pair]]:
    for row in range(grid.rows):
        for col in range(grid.cols):
            for down, right in ((0, 1), (1, 0)):
                first, second = grid.bit(row, col), grid.bit(row + down, col + right)
                if not second:
                    continue
                new = []
                for step in (-1, 1):
                    side = grid.bit(row + step * right, col + step * down) | grid.bit(
                        row + down + step * right, col + right + step * down
                    )
                    if side.bit_count() == 2 and side & (free | young) == side:
                        new += grid.cells(side)
                if not new:
                    continue
                room = (grid.ring(first | second | sum(1 << cell for cell in new)) & free).bit_count() if roomy else 0
                for a, b in ((first, second), (second, first)):
                    p, s = a.bit_length() - 1, b.bit_length() - 1
                    if (a & free or p in plump) and (b & free or s in strange):
                        yield (len(new), (p in plump) + (s in strange), room, -row, -col), Pair((p,), (s,), tuple(new))


def _cross(grid: Grid, free: int) -> Pair | None:
    """Крест: две пары в центре квадрата 4 на 4 и восемь новых растений вокруг."""
    for row in range(grid.rows - 3):
        for col in range(grid.cols - 3):
            at = [[grid.bit(row + r, col + c) for c in range(4)] for r in range(4)]
            new = [at[0][1], at[0][2], at[1][0], at[1][3], at[2][0], at[2][3], at[3][1], at[3][2]]
            core = [at[1][1], at[2][2], at[1][2], at[2][1]]
            if all(cell & free for cell in new + core):
                index = [cell.bit_length() - 1 for cell in core]
                return Pair(tuple(index[:2]), tuple(index[2:]), tuple(cell.bit_length() - 1 for cell in new))
    return None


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
        return self.counts.get(self.catalog.farm[crop]["seed"]["id"])

    def can_get(self, crop: str) -> bool:
        """Семена уже есть или их продаёт Гленн и уровень фермерства позволяет."""
        info = self.catalog.farm[crop]
        opened = self.level is None or self.rules.seed_level.get(info["seed"]["id"], 1) <= self.level
        return bool(self.seeds(crop)) or bool(info["seed_price"]) and opened

    def price(self, crop: str) -> float:
        return self.prices.get(self.rules.grade_item(crop, "regular"), self.rules.sell(crop))

    def income(self, crop: str) -> float:
        """Выручка с одной грядки за день роста за вычетом семян."""
        info = self.catalog.farm[crop]
        return self.price(crop) / info["days"] - (info["seed_price"] or 0) / info["days"] / info["harvests"]

    def missing(self, crop: str, grade: str) -> bool:
        return any(row["item"] not in self.collected for row in self.catalog.farm[crop]["grades"] if row["grade"] == grade)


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
    standing: dict[int, dict] = field(default_factory=dict)  # клетка → {"crop", "ripe", "grade"}


def choose_crop(farmer: Farmer, request: Request) -> tuple[str, str]:
    """Культура для цели и причина выбора."""
    names, goal = farmer.catalog.farm, request.goal
    if request.crop:
        return request.crop, "Культуру выбрали вы."
    crops = [crop for crop in names if farmer.can_get(crop)] or list(names)
    if goal in CROWNS:
        for crop in crops:
            grades = {plant["grade"] for plant in request.standing.values() if plant["crop"] == crop and plant["ripe"]}
            if {"plump", "strange"} <= grades:
                return crop, "На грядке уже стоит готовая пара этой культуры."
    if request.mode == "recipes":
        rows = [row for row in farmer.wanted if row["crop"] in crops]
        rows.sort(key=lambda row: (row["grade"] != goal, -row["qty"]))
        if rows:
            return rows[0]["crop"], rows[0]["why"]
    if request.mode == "collection" and goal != "regular" and (left := [crop for crop in crops if farmer.missing(crop, goal)]):
        crop = max(left, key=lambda key: (farmer.seeds(key) or 0) > 0)
        return crop, "Этого сорта ещё нет в вашей коллекции." + (" Семена уже в сумке." if farmer.seeds(crop) else "")
    if request.mode == "easy":
        crop = max(crops, key=lambda key: (names[key]["harvests"], (farmer.seeds(key) or 0) > 0))
        return crop, f"Одна посадка даёт {words(names[crop]['harvests'], 'сбор', 'сбора', 'сборов')}, пересаживать нужно реже."
    crop = max(crops, key=farmer.income)
    today = farmer.rules.grade_item(crop, "regular") in farmer.prices
    reason = f"Приносит больше всего монеток с грядки за день роста{', по сегодняшней цене рынка' if today else ''}."
    return crop, ("Целям сейчас ничего не нужно с огорода. " if request.mode == "recipes" else "") + reason


def choose_mate(farmer: Farmer, request: Request, crop: str) -> str:
    """Вторая культура для шахматного порядка: созревает в один день с первой и полезна сама."""
    farm = farmer.catalog.farm
    needed = Counter({row["crop"]: row["qty"] for row in farmer.wanted}) if request.mode == "recipes" else Counter()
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
        self.farm = farmer.catalog.farm
        self.grid = Grid(request.rows, request.cols)
        self.crop, self.crop_why = choose_crop(farmer, request)
        self.free = self.grid.full & ~sum(1 << cell for cell in request.blocked | set(request.standing))
        self.limit = min(max(0, PLOT_LIMIT - len(request.standing)), request.seeds or PLOT_LIMIT)
        self.quality = request.mode != "easy" and (farmer.level is None or farmer.level >= 3)

    def plan(self) -> dict:
        goal, level = self.request.goal, self.farmer.level
        need = self.rules.grade_level[goal]
        locked = None if level is None or level >= need else {"need": need, "have": level, "path": self._path(level, need)}
        if self.free.bit_count() == 0 and not (goal in CROWNS and self._parents()):
            steps = []
        elif goal == "regular" or level == 0:
            steps = [self._ordinary()]
        elif goal == "plump":
            steps = [self._plump()]
        elif goal == "strange":
            steps = [self._strange()]
        else:
            steps = self._crown()
        return {
            "goal": goal,
            "goal_name": GOALS[goal],
            "mode": self.request.mode,
            "crop": self._crop(self.crop),
            "crop_why": self.crop_why,
            "level": level,
            "locked": locked,
            "steps": [step for step in steps if step],
            "variants": [
                {**row, "item": self.farmer.catalog.brief(row["item"]), "have": row["item"] in self.farmer.collected}
                for row in self.rules.variants(self.crop)
            ]
            if goal == "radiant"
            else [],
        }

    def _crop(self, key: str) -> dict:
        return {"key": key, "item": self.farmer.catalog.brief(self.rules.grade_item(key, "regular"))}

    def _path(self, level: int, need: int) -> list[dict]:
        return [
            {"level": step, "goal": self.rules.levels[step]["goal"]["ru"], "perk": self.rules.levels[step]["perk"]["ru"]}
            for step in range(level + 1, need + 1)
        ]

    def _mask(self, test) -> int:
        return sum(1 << cell for cell, plant in self.request.standing.items() if test(plant))

    def _parents(self) -> dict[str, set[int]]:
        return {
            grade: {
                cell
                for cell, plant in self.request.standing.items()
                if plant["crop"] == self.crop and plant["ripe"] and plant["grade"] == grade
            }
            for grade in ("plump", "strange")
        }

    # Шаги ---------------------------------------------------------------------

    def _ordinary(self) -> dict:
        """Обычный урожай: полосы культур. Для рецептов каждой культуры столько, сколько не хватает."""
        parts, reasons = [(self.crop, self.limit)], []
        needs = [row for row in self.farmer.wanted if row["grade"] in ("regular", "stunted")]
        if self.request.mode == "recipes" and needs and not self.request.crop:
            parts = []
            for row in needs:
                info = self.farm[row["crop"]]
                parts.append((row["crop"], ceil(row["qty"] / info["harvests"])))
                reasons.append(f"{info['ru']}: {row['why'][0].lower()}{row['why'][1:]}")
        total = min(self.limit, sum(count for _, count in parts))
        area = self.grid.cells(solid(self.grid, self.free, total))
        cells = self._blank()
        for crop, count in parts:
            for cell in area[:count]:
                cells[cell] = {"role": "grow", "crop": crop}
            area = area[count:]
        names = ", ".join(dict.fromkeys(self.farm[crop]["ru"].lower() for crop, _ in parts))
        boost = self.request.mode in ("profit", "recipes") and (self.farmer.level is None or self.farmer.level >= 2)
        why = [
            *reasons,
            "Одинаковые культуры стоят рядом: так их быстрее сажать, поливать и собирать.",
            "При ежедневном поливе четыре одинаковых соседа не приводят вредителей, а без полива риск растёт.",
        ]
        return self._step(f"Обычный урожай: {names}", cells, why, YIELD if boost else None, ["farm.watering", "farm.pests"])

    def _plump(self, free: int | None = None, limit: int | None = None) -> dict:
        free, limit = self.free if free is None else free, limit or self.limit
        if self.request.mode == "easy" and not self.request.seeds:
            limit = min(limit, 9)
        same = self._mask(lambda plant: plant["crop"] == self.crop)
        mask = solid(self.grid, free, limit, same, self._mask(lambda plant: plant["crop"] != self.crop))
        cells = self._blank()
        for cell in self.grid.cells(mask):
            cells[cell] = {"role": "grow", "crop": self.crop}
        _, crowded = self.grid.touching(mask, mask | same)
        why = [
            "Наливной сорт любит соседей той же культуры, поэтому блок сплошной, без просветов.",
            f"Три и больше таких соседа будут у {crowded} из {mask.bit_count()}: у них лучший сорт чаще уходит в наливной.",
            "Соседи считаются с четырёх сторон, диагональ в расчёт не взята.",
        ]
        return self._step(
            f"Блок для наливного: {self.farm[self.crop]['ru'].lower()}",
            cells,
            why,
            self._quality_item(),
            ["farm.plump", "farm.diagonal", "farm.odds"],
            target="plump",
        )

    def _strange(self, free: int | None = None, limit: int | None = None) -> dict:
        free, limit = self.free if free is None else free, limit or self.limit
        if self.request.mode == "easy" and not self.request.seeds:
            limit = min(limit, 9)
        mate = choose_mate(self.farmer, self.request, self.crop)
        same = self._mask(lambda plant: plant["crop"] == self.crop)
        main, side = checkered(self.grid, free, limit, same)
        cells = self._blank()
        for mask, crop, role in ((main, self.crop, "grow"), (side, mate, "mate")):
            for cell in self.grid.cells(mask):
                cells[cell] = {"role": role, "crop": crop}
        _, varied = self.grid.touching(main | side, main | side)
        why = [
            "Удивительный сорт любит соседей другой культуры, поэтому две культуры чередуются в шахматном порядке.",
            "Рядом нет одинаковых растений, и лучший сорт не уходит в наливной.",
            f"У {varied} из {(main | side).bit_count()} три и больше разных соседа: на них реже заводятся вредители.",
            f"{self.farm[mate]['ru']} созревает в тот же день и тоже может вырасти удивительной культурой."
            if self.farm[mate]["days"] == self.farm[self.crop]["days"]
            else "Вторая культура созревает в другой день.",
        ]
        return self._step(
            f"Шахматный порядок: {self.farm[self.crop]['ru'].lower()} и {self.farm[mate]['ru'].lower()}",
            cells,
            why,
            self._quality_item(),
            ["farm.strange", "farm.diagonal", "farm.odds"],
            target="strange",
        )

    def _crown(self) -> list[dict]:
        """Сначала недостающие родители, затем грядка для сказочного урожая."""
        ready = self._parents()
        lacking = [grade for grade in ("plump", "strange") if not ready[grade]]
        steps = []
        if len(lacking) == 2:
            steps = self._both()
        elif lacking:
            steps = [self._plump() if lacking[0] == "plump" else self._strange()]
        elif self.farmer.level is not None and self.farmer.level < self.rules.grade_level["dreamcrown"] and self.free:
            waiting = self._ordinary()
            waiting["note"] = "Каждый сбор приближает 6 уровень, а готовая пара подождёт на грядке."
            return [waiting, self._crown_bed(ready, False)]
        for step in steps:
            step["note"] = "Собирать наливной и удивительный не нужно: они должны остаться на грядке спелыми."
        return [*steps, self._crown_bed(ready, bool(lacking))]

    def _both(self) -> list[dict]:
        """Блок и шахматы на одной грядке, если хватает места, иначе два шага."""
        rows, cols = self.request.rows, self.request.cols
        if min(rows, cols) < 3 or max(rows, cols) < 6 or self.limit < 18:
            return [self._plump(), self._strange()]
        along = cols >= rows
        half = sum(
            self.grid.bit(row, col)
            for row in range(rows)
            for col in range(cols)
            if (col if along else row) < (cols if along else rows) // 2
        )
        block, chess = self._plump(self.free & half, self.limit // 2), self._strange(self.free & ~half, self.limit // 2)
        cells = [a if a and a["role"] != "stay" else b for a, b in zip(block["cells"], chess["cells"], strict=True)]
        why = [
            "Грядка разделена пополам: сплошной блок для наливного, шахматный порядок для удивительного.",
            "Так оба родителя вырастут одновременно.",
            *block["why"][1:2],
            chess["why"][1],
        ]
        step = self._step(
            f"Вырастить пару: {self.farm[self.crop]['ru'].lower()}",
            cells,
            why,
            self._quality_item(),
            ["farm.plump", "farm.strange", "farm.odds"],
        )
        step["chance"] = [*block["chance"], *chess["chance"]]
        return [step]

    def _crown_bed(self, ready: dict[str, set[int]], later: bool) -> dict:
        """later: родителей ещё нет, грядка рисуется на будущее и считает место свободным от нынешних посадок."""
        free = self.free if not later else self.grid.full & ~sum(1 << cell for cell in self.request.blocked)
        young = self._mask(lambda plant: plant["crop"] == self.crop and not plant["ripe"])
        wanted = max(1, min(len(ready["plump"]), len(ready["strange"]), (self.request.seeds or 99) // 4))
        pairs = crown_pairs(self.grid, free, ready["plump"], ready["strange"], young, wanted, self.request.goal == "radiant")
        crop, name = self.crop, self.farm[self.crop]["ru"].lower()
        if not pairs:
            return self._step(
                f"Сказочный сорт: {name}",
                self._blank(),
                ["Здесь не хватает места. Нужен свободный прямоугольник 2 на 3."],
                None,
                ["farm.dreamcrown-layout"],
                later=later,
            )
        cells = self._blank() if not later else self._blank(standing=False)
        for pair in pairs:
            for role, group in (("plump", pair.plump), ("strange", pair.strange), ("new", pair.new)):
                for cell in group:
                    if not (role == "new" and cell in self.request.standing and not later):
                        cells[cell] = {"role": role, "crop": crop}
        fresh = sum(len(pair.new) for pair in pairs)
        parents = [cell for pair in pairs for cell in (*pair.plump, *pair.strange)]
        moves = 0 if later else sum(cell not in self.request.standing for cell in parents)
        why = [
            "Для сказочного сорта в квадрате 2 на 2 нужны спелые наливной и удивительный и два новых ростка той же культуры.",
            "Пара стоит посередине и входит сразу в два квадрата, поэтому шанс есть у четырёх ростков вместо двух."
            if fresh >= 4 * len(pairs)
            else "Место есть только с одной стороны пары, поэтому шанс есть у двух ростков.",
            "Одна пара даёт один сказочный урожай: он займёт весь квадрат, а родители исчезнут.",
            "Не вырос с первого раза: соберите только новые ростки и попробуйте снова вокруг той же пары.",
        ]
        if moves:
            why.insert(
                0, "Выкопайте родителей лопатой целиком и пересадите на отмеченные места. Собранный урожай родителем не станет."
            )
        facts = ["farm.dreamcrown", "farm.dreamcrown-layout", "farm.dreamcrown-chance", "farm.parents"]
        if self.request.goal == "radiant":
            why += self._paint(cells, free)
            facts += ["farm.radiant", "farm.radiant-colors"]
        step = self._step(
            f"Грядка для {'сияющего' if self.request.goal == 'radiant' else 'сказочного'} сорта: {name}",
            cells,
            why,
            self._quality_item(),
            facts,
            target="dreamcrown",
            fresh=fresh,
            later=later,
        )
        step["note"] = "Наливной и удивительный должны стоять на грядке всё время, пока растут новые."
        need = self.rules.grade_level["dreamcrown"]
        if self.farmer.level is not None and self.farmer.level < need:
            step["locked"] = f"Откроется на {need} уровне фермерства. Пара подождёт: спелое на грядке не портится."
        return step

    def _paint(self, cells: list[dict | None], free: int) -> list[str]:
        """Растения нужного цвета вокруг грядки сдвигают раскраску сияющего урожая."""
        rows, catalog = self.rules.variants(self.crop), self.farmer.catalog
        aim = next((row for row in rows if row["item"] == self.request.variant), None) or next(
            (row for row in rows if row["item"] not in self.farmer.collected), rows[0]
        )
        core = sum(1 << cell for cell, spot in enumerate(cells) if spot and spot["role"] in ("plump", "strange", "new"))
        tint = CROP_COLORS.get(aim["color"])
        crops = [
            key
            for key in self.farm
            if key != self.crop
            and self.farm[key]["seed_price"]
            and self.farmer.can_get(key)
            and tint in (catalog.items[self.rules.grade_item(key, "regular")].get("tags") or ())
        ]
        spot = (
            {"role": "color", "crop": max(crops, key=self.farmer.income)}
            if crops
            else {"role": "color", "flower": FLOWERS[aim["color"]]}
        )
        for cell in self.grid.cells(self.grid.ring(core) & free):
            if cells[cell] is None:
                cells[cell] = dict(spot)
        low, high = (
            self.rules.odds(self.crop, self.farm[self.crop]["stages"], quality=quality)["top"] / 1000 for quality in (False, True)
        )
        return [
            "С 12 уровня сказочный иногда вырастает сияющим, это не меньше 10% сказочных: "
            f"на каждый росток примерно от {percent(low)} до {percent(high)}%.",
            f"Вокруг растения подходящего цвета ({aim['color_ru']}). Они сдвигают окраску к сорту «{catalog.name(aim['item'])}»: "
            f"по весам Miracle Parade примерно с {percent(aim['base'])}% до {percent(aim['boosted'])}% среди сияющих.",
            "Сколько таких растений достаточно, неизвестно. Считаются цветы, деревья, кусты и другие культуры рядом.",
        ]

    # Числа ----------------------------------------------------------------------

    def _quality_item(self) -> str | None:
        return QUALITY if self.quality else None

    def _blank(self, standing: bool = True) -> list[dict | None]:
        cells: list[dict | None] = [None] * (self.request.rows * self.request.cols)
        for cell in self.request.blocked:
            cells[cell] = {"role": "block"}
        for cell, plant in self.request.standing.items() if standing else ():
            cells[cell] = {"role": "stay", "crop": plant["crop"], "grade": plant["grade"]}
        return cells

    def _step(
        self,
        title: str,
        cells: list[dict | None],
        why: list[str],
        feed: str | None,
        facts: list[str],
        *,
        target: str | None = None,
        fresh: int = 0,
        later: bool = False,
    ) -> dict:
        planted = Counter(
            cell["crop"] for cell in cells if cell and cell["role"] in ("grow", "mate", "new", "color") and cell.get("crop")
        )
        aimed = fresh or sum(1 for cell in cells if cell and cell["role"] == "grow" and cell["crop"] == self.crop)
        stages = max((self.farm[crop]["stages"] for crop in planted), default=0)
        low = sum(count * self.farm[crop]["harvests"] for crop, count in planted.items())
        high = sum(
            count * self.farm[crop]["harvests"] * self.rules.per_plant(crop, feed == YIELD) for crop, count in planted.items()
        )
        money = sum(count * self.farm[crop]["harvests"] * self.farmer.price(crop) for crop, count in planted.items())
        return {
            "title": title,
            "rows": self.request.rows,
            "cols": self.request.cols,
            "cells": cells,
            "why": why,
            "facts": facts,
            "later": later,
            "legend": self._legend(cells),
            "seeds": self._seeds(planted),
            "plants": planted.total(),
            "fertilizer": {**self.farmer.catalog.brief(feed), "have": self.farmer.counts.get(feed)} if feed else None,
            "waterings": stages,
            "days": max((self.farm[crop]["days"] for crop in planted), default=0),
            "harvests": max((self.farm[crop]["harvests"] for crop in planted), default=0),
            "harvest": None if fresh else [low, round(high)],
            "money": None if fresh else round(money),
            "chance": self._chance(target, aimed) if target and aimed else [],
            "note": None,
            "locked": None,
        }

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
        for (role, crop, flower, grade), count in counts.items():
            shown = role if role in ("plump", "strange") else grade or "regular"
            item = flower or self.rules.grade_item(crop, shown)
            rows.append(
                {
                    "role": role,
                    "item": self.farmer.catalog.brief(item),
                    "text": texts[role],
                    "count": count,
                    "crop": crop,
                    "grade": grade,
                }
            )
        return sorted(rows, key=lambda row: list(texts).index(row["role"]))

    def _seeds(self, planted: Counter) -> list[dict]:
        rows = []
        for crop, count in planted.most_common():
            info, have = self.farm[crop], self.farmer.seeds(crop)
            buy = max(0, count - (have or 0))
            limit = info["seed_limit"]
            rows.append(
                {
                    "item": self.farmer.catalog.brief(info["seed"]["id"]),
                    "crop": crop,
                    "qty": count,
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

    def _chance(self, target: str, plants: int) -> list[dict]:
        """Шанс за один сбор: без удобрения и с «Суперкачеством» (в лёгком режиме: с поливом друга)."""
        stages, key = self.farm[self.crop]["stages"], "top" if target == "dreamcrown" else "rare"
        plain = self.rules.odds(self.crop, stages)[key] / 100
        better = self.rules.odds(self.crop, stages, quality=self.quality, friend=not self.quality)[key] / 100
        return [
            {
                "grade": target,
                "name": GOALS[target],
                "plants": plants,
                "each": [percent(plain), percent(better)],
                "any": [percent(1 - (1 - plain) ** plants), percent(1 - (1 - better) ** plants)],
                "with": "с удобрением «Суперкачество»" if self.quality else "если каждый день поливает и друг",
            }
        ]
