"""Сетка рюкзака: где на снимке круглые ячейки, при любом разрешении и масштабе интерфейса.

Все расчёты идут на холсте высотой 1080. На нём радиус ячейки около 44, шаг около 103 точек, а сама сетка
слегка повёрнута и изогнута вслед за краем панели, поэтому ячейки ищутся по соседям, а не по готовой таблице.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import cv2
import numpy as np

type Tone = tuple[int, int, int]

CANVAS = 1080
PAPER = np.array([229, 224, 202], np.float32)
RADIUS, PITCH = 44.0, 103.3
SCALES = (0.84, 0.88, 0.93, 1.0, 1.07, 1.13, 1.19, 1.26, 1.33)
SEED, WEAK = 0.42, 0.03
#: Выше этой высоты (в радиусах ячейки) заголовок рюкзака, а не ячейки.
HEADER = 2.1
#: Ниже последних трёх радиусов список уходит под кнопки сортировки.
FOOTER = 3.0
AROUND = ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1))
#: Цвет круга за иконкой. Он же редкость предмета, поэтому помогает различать похожие иконки.
GRADES: dict[str, Tone] = {"gold": (208, 164, 63), "purple": (157, 133, 161), "cyan": (136, 180, 185), "gray": (203, 202, 196)}


@dataclass(frozen=True)
class Slot:
    x: float
    y: float
    r: float
    tone: Tone
    fade: float = 1.0
    cut: bool = False


def canvas(rgb: np.ndarray) -> tuple[np.ndarray, float]:
    """Приводит кадр к высоте 1080. Второе значение: во сколько раз увеличен."""
    scale = CANVAS / rgb.shape[0]
    if abs(scale - 1) < 1e-3:
        return rgb, 1.0
    how = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    return cv2.resize(rgb, (round(rgb.shape[1] * scale), CANVAS), interpolation=how), scale


def paper_colour(area: np.ndarray) -> np.ndarray | None:
    """Точный цвет бумаги на этом снимке. None: бумажной панели нет."""
    near = np.abs(area - PAPER).max(2) < 15
    return np.median(area[near], axis=0) if near.mean() > 0.2 else None


def _ring(radius: float, inner: float, outer: float) -> np.ndarray:
    size = int(np.ceil(radius * outer)) * 2 + 1
    yy, xx = np.mgrid[:size, :size] - size // 2
    far = np.hypot(xx, yy)
    mask = ((far >= radius * inner) & (far <= radius * outer)).astype(np.float32)
    return mask / mask.sum()


def _response(contrast: np.ndarray, radius: float) -> np.ndarray:
    """Насколько точка похожа на центр круга: внутри у края не бумага, сразу снаружи бумага."""
    inside = cv2.filter2D(contrast, -1, _ring(radius, 0.80, 0.94), borderType=cv2.BORDER_REPLICATE)
    outside = cv2.filter2D(contrast, -1, _ring(radius, 1.06, 1.17), borderType=cv2.BORDER_REPLICATE)
    return inside - outside


def _peaks(response: np.ndarray, radius: float, floor: float) -> list[tuple[float, float, float]]:
    size = int(radius * 1.2) | 1
    top = cv2.dilate(response, np.ones((size, size), np.uint8))
    ys, xs = np.nonzero((response >= top - 1e-6) & (response > floor))
    return [(float(x), float(y), float(response[y, x])) for y, x in zip(ys, xs, strict=True)]


def _step(a: tuple, b: tuple, pitch: float) -> tuple[int, int] | None:
    """Соседство двух центров: (столбцы, строки), если между ними ровно один шаг сетки."""
    dx, dy = (b[0] - a[0]) / pitch, (b[1] - a[1]) / pitch
    if abs(abs(dx) - 1) < 0.1 and abs(dy) < 0.14:
        return (1 if dx > 0 else -1), 0
    if abs(abs(dy) - 1) < 0.1 and abs(dx) < 0.2:
        return 0, (1 if dy > 0 else -1)
    return None


def _component(peaks: list[tuple[float, float, float]], pitch: float) -> dict[tuple[int, int], tuple[float, float, float]]:
    """Самая большая группа центров, связанных шагом сетки. Ключ: (строка, столбец)."""
    left, best = set(range(len(peaks))), {}
    while left:
        start = left.pop()
        cells, queue = {(0, 0): peaks[start]}, [(start, 0, 0)]
        while queue:
            index, row, col = queue.pop()
            for other in list(left):
                step = _step(peaks[index], peaks[other], pitch)
                if step and (row + step[1], col + step[0]) not in cells:
                    left.discard(other)
                    cells[row + step[1], col + step[0]] = peaks[other]
                    queue.append((other, row + step[1], col + step[0]))
        if sum(c[2] for c in cells.values()) > sum(c[2] for c in best.values()):
            best = cells
    return best


def _guess(cells: dict[tuple[int, int], Slot], row: int, col: int, pitch: float) -> tuple[float, float]:
    """Где должна быть ячейка, если судить по уже найденным соседям."""
    near = [(cells[row + dr, col + dc], dr, dc) for dr, dc in AROUND if (row + dr, col + dc) in cells]
    lean = 0.024 * pitch
    return (
        float(np.mean([c.x - dc * pitch for c, _, dc in near])),
        float(np.mean([c.y - dr * pitch - dc * lean for c, dr, dc in near])),
    )


def _toned(area: np.ndarray) -> np.ndarray:
    """Близость каждой точки к одному из цветов круга, от 0 до 1."""
    planes = []
    for grade, tone in GRADES.items():
        off = cv2.absdiff(area, np.full_like(area, tone))
        far = cv2.max(cv2.max(off[..., 0], off[..., 1]), off[..., 2])
        if grade == "gray":  # Серый отличается от бумаги и кнопок только тем, что он не тёплый.
            far = cv2.max(far, 1.4 * np.abs(area[..., 0] - area[..., 2] - (tone[0] - tone[2])))
        planes.append(np.clip(1.5 - far / 16, 0, 1))
    return np.max(planes, axis=0)


def find_slots(rgb: np.ndarray) -> tuple[list[Slot], np.ndarray | None]:
    """Занятые ячейки рюкзака на холсте 1080 и цвет бумаги. Пустой список: рюкзака на снимке нет."""
    left = max(0, rgb.shape[1] - 960)
    area = rgb[:, left:].astype(np.float32)
    paper = paper_colour(area[:, area.shape[1] // 3 :])
    if paper is None:
        return [], None
    toned = _toned(area)
    small = cv2.resize(toned, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    best, unit = {}, 1.0
    for scale in SCALES:
        cells = _component(_peaks(_response(small, RADIUS * scale / 4), RADIUS * scale / 4, SEED), PITCH * scale / 4)
        if sum(c[2] for c in cells.values()) > sum(c[2] for c in best.values()):
            best, unit = cells, scale
    if not best:
        return [], paper
    gaps = [np.hypot(best[r, c + 1][0] - x[0], best[r, c + 1][1] - x[1]) for (r, c), x in best.items() if (r, c + 1) in best]
    gaps += [abs(best[r + 1, c][1] - x[1]) for (r, c), x in best.items() if (r + 1, c) in best]
    pitch = 4 * float(np.mean(gaps)) if gaps else PITCH * unit
    radius = RADIUS * pitch / PITCH
    full = _response(toned, radius)
    cells = {key: _settle(full, 4 * x, 4 * y, 7) for key, (x, y, _) in best.items()}
    slots = {key: slot for key, cell in cells.items() if (slot := _slot(area, paper, *cell[:2], radius))}
    if not slots:
        return [], paper
    contrast = np.clip(np.abs(area - paper).max(2) - 1, 0, 27) / 27
    _grow(slots, area, paper, (full, _response(contrast, radius)), pitch)
    return [replace(slot, x=left + slot.x) for _, slot in sorted(slots.items())], paper


def _settle(response: np.ndarray, x: float, y: float, reach: int) -> tuple[float, float, float]:
    """Уточняет центр по лучшему отклику рядом."""
    height, width = response.shape
    if not (0 <= x < width and 0 <= y < height):
        return x, y, 0.0
    x0, y0 = max(0, round(x) - reach), max(0, round(y) - reach)
    window = response[y0 : min(height, round(y) + reach + 1), x0 : min(width, round(x) + reach + 1)]
    dy, dx = np.unravel_index(int(window.argmax()), window.shape)
    return float(x0 + dx), float(y0 + dy), float(window[dy, dx])


def _grow(slots: dict[tuple[int, int], Slot], area: np.ndarray, paper: np.ndarray, maps: tuple, pitch: float) -> None:
    """Добирает соседние ячейки, которые сами по себе видны плохо: выбранные, бледные, закрытые курсором."""
    tried: set[tuple[int, int]] = set()
    while True:
        cols = [col for _, col in slots]
        near = {(r + dr, c + dc) for r, c in slots for dr, dc in AROUND} - set(slots) - tried
        near = {key for key in near if max(*cols, key[1]) - min(*cols, key[1]) <= 3}
        if not near:
            return
        for row, col in near:
            tried.add((row, col))
            x, y = _guess(slots, row, col, pitch)
            radius = next(iter(slots.values())).r
            found = _settle(maps[0], x, y, 6)
            if found[2] < 0.2:
                found = _settle(maps[1], x, y, 5)
            if found[2] > WEAK and (slot := _slot(area, paper, *found[:2], radius)):
                slots[row, col] = slot
                tried -= {(row + dr, col + dc) for dr, dc in AROUND}


def _slot(area: np.ndarray, paper: np.ndarray, x: float, y: float, radius: float) -> Slot | None:
    """Редкость, бледность и обрезанность ячейки. None: ячейка пустая или это не ячейка."""
    height, width = area.shape[:2]
    if y < HEADER * radius or y > height - radius * 0.5:
        return None
    angles = np.tile(np.linspace(0, 2 * np.pi, 48, endpoint=False), 3)
    far = np.repeat([0.80, 0.87, 0.93], 48) * radius
    xs = np.clip(x + far * np.cos(angles), 0, width - 1).astype(int)
    ys = np.clip(y + far * np.sin(angles), 0, height - 1).astype(int)
    ring = area[ys, xs]
    best = (-1.0, 0.0, "", 0.0)
    for grade, tone in GRADES.items():
        way = np.array(tone, np.float32) - paper
        share = (ring - paper) @ way / (way @ way)
        off = np.abs(ring - paper - share[:, None] * way).max(1)
        for fade in (1.0, float(np.median(share[(off < 9) & (share > 0.1)])) if ((off < 9) & (share > 0.1)).any() else 1.0):
            if fade < 0.12:
                continue
            near = np.abs(ring - paper - fade * way).max(1) < 4 + 10 * min(1.0, fade)
            hit = float(near.mean())
            rest = float(np.abs(ring - paper - fade * way).max(1)[near].mean()) if hit else 0.0
            best = max(best, (hit - 0.03 * rest, hit, grade, min(1.0, fade)))
    _, hit, grade, fade = best
    if hit < 0.3:
        return None
    if fade < 0.8:
        inner = area[
            round(y - radius * 0.55) : round(y + radius * 0.55), max(0, round(x - radius * 0.55)) : round(x + radius * 0.55)
        ]
        if (np.abs(inner - np.median(ring, 0)).max(2) > 7).mean() < 0.2:
            return None
    return Slot(x, y, radius, GRADES[grade], 1.0 if fade > 0.8 else round(fade, 2), y > height - FOOTER * radius)
