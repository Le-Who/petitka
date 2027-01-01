"""Сетка рюкзака: где на снимке круглые ячейки, при любом разрешении и масштабе интерфейса.

Снимок бывает и окном целиком, и вырезанным куском, поэтому по его высоте размер ячейки не узнать. Сначала он
измеряется по самим кругам, затем снимок приводится к холсту, где радиус ячейки 44, а шаг 103 точки. Сетка слегка
повёрнута и изогнута вслед за краем панели, поэтому её форма тоже берётся с найденных ячеек, а не из таблицы.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import cv2
import numpy as np

type Tone = tuple[int, int, int]

CANVAS = 1080
PAPER = np.array([229, 224, 202], np.float32)
RADIUS, PITCH = 44.0, 103.3
LEAN = 0.024 * PITCH  # насколько каждый следующий столбец ниже предыдущего
#: Во сколько раз ячейка крупнее, чем в окне 1080 при обычном интерфейсе, если растянуть снимок до этой высоты.
#: Вырезка только увеличивает это число: наибольшее значение соответствует одной ячейке во весь снимок.
ZOOMS = np.geomspace(0.84, 12, 43)
#: Крупнее в окне игры целиком ячейки не бывают. И само окно всегда заметно шире своей высоты.
WINDOW_ZOOM, WINDOW_SHAPE = 1.4, 1.2
SMALLEST = 12.0  # радиус ячейки в точках снимка, меньше которого предмет уже не разобрать
SEED, WEAK = 0.42, 0.03
FLAT = 0.1  # насколько ниже лучшего бывает отклик вокруг центра; при такой ширине ошибка центра наименьшая
#: Выше этой высоты (в радиусах ячейки) в окне игры заголовок рюкзака, а не ячейки.
HEADER = 2.1
#: Ниже последних трёх радиусов окна список уходит под кнопки сортировки.
FOOTER = 3.0
PANEL = 960  # правее этой границы холста помещается вся панель рюкзака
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


@dataclass(frozen=True)
class Bag:
    """Рюкзак на холсте, где радиус ячейки равен RADIUS. `scale`: во сколько раз холст крупнее снимка.
    `window`: на снимке окно игры целиком, а не вырезанный кусок."""

    rgb: np.ndarray
    scale: float
    paper: np.ndarray
    slots: list[Slot]
    window: bool


def canvas(rgb: np.ndarray) -> tuple[np.ndarray, float]:
    """Приводит кадр к высоте 1080. Второе значение: во сколько раз увеличен."""
    scale = CANVAS / rgb.shape[0]
    return _resized(rgb, scale), scale


def _resized(image: np.ndarray, scale: float) -> np.ndarray:
    if abs(scale - 1) < 1e-3:
        return image
    how = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=how)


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


def _guess(cells: dict[tuple[int, int], Slot], row: int, col: int) -> tuple[float, float]:
    """Где должна быть ячейка, если продолжить повёрнутую и изогнутую сетку уже найденных."""
    down, right = (np.array(list(cells)) - (row, col)).T.astype(float)
    shape = np.stack([np.ones(len(cells)), right, down, down**2], axis=1)
    # Пока ячеек мало, поворот и изгиб по ним не определить, и решение остаётся около ровной сетки.
    doubt = np.diag([0.0, 0.1, 0.1, 0.3])
    off = [[c.x - dc * PITCH, c.y - dr * PITCH - dc * LEAN] for c, dr, dc in zip(cells.values(), down, right, strict=True)]
    x, y = np.linalg.solve(shape.T @ shape + doubt, shape.T @ np.array(off))[0]
    return float(x), float(y)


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


def _measure(rgb: np.ndarray) -> tuple[dict[tuple[int, int], tuple[float, float]], float, float] | None:
    """Находит круги, каким бы ни был их размер. Возвращает центры на холсте, масштаб холста и увеличение из ZOOMS."""
    height, width = rgb.shape[:2]
    # Круг должен быть не слишком мелким и помещаться в снимок по ширине.
    zooms = [step for step in ZOOMS if RADIUS * step * height / CANVAS >= SMALLEST and step * height <= 12 * width]
    if not zooms:
        return None
    radius = RADIUS / 4
    base = CANVAS / 4 / ZOOMS[0] / height
    toned = _toned(_resized(rgb, base).astype(np.float32))
    best, total, zoom, left = {}, 0.0, 1.0, 0
    for step in zooms:
        small = cv2.resize(toned, None, fx=ZOOMS[0] / step, fy=ZOOMS[0] / step, interpolation=cv2.INTER_AREA)
        start = max(0, small.shape[1] - PANEL // 4)
        cells = _component(_peaks(_response(small[:, start:], radius), radius, SEED), PITCH / 4)
        if (score := sum(c[2] for c in cells.values())) > total:
            best, total, zoom, left = cells, score, float(step), start
    # Одинокий круг во весь снимок бывает на любой картинке.
    if not best or (len(best) == 1 and zoom > WINDOW_ZOOM):
        return None
    gaps = [np.hypot(best[r, c + 1][0] - x[0], best[r, c + 1][1] - x[1]) for (r, c), x in best.items() if (r, c + 1) in best]
    gaps += [abs(best[r + 1, c][1] - x[1]) for (r, c), x in best.items() if (r + 1, c) in best]
    grow = PITCH / float(np.mean(gaps)) if gaps else 4.0
    centers = {key: ((left + x) * grow, y * grow) for key, (x, y, _) in best.items()}
    return centers, base * ZOOMS[0] / zoom * grow, zoom


def find_slots(rgb: np.ndarray) -> Bag | None:
    """Занятые ячейки рюкзака на снимке любого размера. None: рюкзака на снимке нет."""
    if (measured := _measure(rgb)) is None:
        return None
    centers, scale, zoom = measured
    window = zoom < WINDOW_ZOOM and rgb.shape[1] > WINDOW_SHAPE * rgb.shape[0]
    big = _resized(rgb, scale)
    left = max(0, big.shape[1] - PANEL)
    area = big[:, left:].astype(np.float32)
    paper = paper_colour(area[:, max(0, area.shape[1] - PANEL * 2 // 3) :])
    if paper is None:
        return None
    full = _response(_toned(area), RADIUS)
    cells = {key: _settle(full, x - left, y, 7) for key, (x, y) in centers.items()}
    slots = {key: slot for key, cell in cells.items() if (slot := _slot(area, paper, *cell[:2], window))}
    if not slots:
        return None
    contrast = np.clip(np.abs(area - paper).max(2) - 1, 0, 27) / 27
    _grow(slots, area, paper, (full, _response(contrast, RADIUS)), window)
    return Bag(big, scale, paper, [replace(slot, x=left + slot.x) for _, slot in sorted(slots.items())], window)


def _settle(response: np.ndarray, x: float, y: float, reach: int) -> tuple[float, float, float]:
    """Уточняет центр по лучшему отклику рядом. Вокруг центра отклик почти одинаков, поэтому берётся середина пятна."""
    height, width = response.shape
    if not (0 <= x < width and 0 <= y < height):
        return x, y, 0.0
    x0, y0 = max(0, round(x) - reach), max(0, round(y) - reach)
    window = response[y0 : min(height, round(y) + reach + 1), x0 : min(width, round(x) + reach + 1)]
    top = float(window.max())
    ys, xs = np.nonzero(window >= top - FLAT)
    return x0 + float(xs.mean()), y0 + float(ys.mean()), top


def _grow(slots: dict[tuple[int, int], Slot], area: np.ndarray, paper: np.ndarray, maps: tuple, window: bool) -> None:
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
            x, y = _guess(slots, row, col)
            found = _settle(maps[0], x, y, 6)
            if found[2] < 0.2:
                found = _settle(maps[1], x, y, 5)
            if found[2] > WEAK and (slot := _slot(area, paper, *found[:2], window)):
                slots[row, col] = slot
                tried -= {(row + dr, col + dc) for dr, dc in AROUND}


def _slot(area: np.ndarray, paper: np.ndarray, x: float, y: float, window: bool) -> Slot | None:
    """Редкость, бледность и обрезанность ячейки. None: ячейка пустая или это не ячейка."""
    height, width = area.shape[:2]
    radius = RADIUS
    edge = min(x, y, width - x, height - y)
    if edge < radius * 0.5 or (window and y < HEADER * radius):
        return None
    cut = edge < radius * 0.95 or (window and y > height - FOOTER * radius)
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
    return Slot(x, y, radius, GRADES[grade], 1.0 if fade > 0.8 else round(fade, 2), cut)
