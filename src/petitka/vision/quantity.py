"""Количество в правом нижнем углу ячейки.

Игра печатает его тёмно-коричневым со светлой каймой, всегда на одной высоте и по центру одной и той же точки.
Поэтому сначала находятся сами цифры, и только они, без куска иконки, уходят на распознавание. Если цифр нет,
предмет один: единицу игра не пишет.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import cv2
import numpy as np

from .grid import Slot
from .ocr import Ocr

ZOOM = 176  # точек на радиус ячейки после увеличения
LEFT, TOP, RIGHT, BOTTOM = 0.0, 0.28, 1.35, 0.92
#: Середина числа по горизонтали и допуск: у одной цифры и у нескольких. Измерено на снимках 1080p.
PLACES = {1: (0.655, 0.05), 2: (0.615, 0.07), 3: (0.60, 0.09), 4: (0.60, 0.10)}
MIDDLE, GAP = 0.572, 0.17
NUMBER = re.compile(r"^(\d{1,4})$")
SHORT = re.compile(r"^(\d{1,3})[.,](\d)[kкт]$", re.IGNORECASE)


@dataclass(frozen=True)
class Count:
    qty: int | None
    confidence: float
    text: str = ""
    left: float = 0.0  # левый край числа в радиусах от центра ячейки


def parse(text: str) -> int | None:
    """Число с плашки: 12, 999, x3, 1.2k. Всё остальное не число."""
    text = text.replace(" ", "").lstrip("xх×XХ")
    if found := NUMBER.match(text):
        return int(found[1])
    if found := SHORT.match(text):
        return int(found[1]) * 1000 + int(found[2]) * 100
    return None


def _glyphs(patch: np.ndarray) -> tuple[np.ndarray, list[tuple[int, int, int, int]], float]:
    """Маска цифр, их рамки на увеличенном углу ячейки и насколько точно они стоят там, где их печатает игра, 0..1."""
    light = patch.astype(np.float32).mean(2)
    best: tuple[float, np.ndarray, list, float] = (-9.0, np.zeros(light.shape, bool), [], 0.0)
    for level in (105, 125, 145):
        dark = (light < level).astype(np.uint8)
        total, marks, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=4)
        found = []
        for index in range(1, total):
            x, y, w, h, size = stats[index]
            middle = TOP + (y + h / 2) / ZOOM
            if 0.22 < h / ZOOM < 0.36 and 0.05 < w / ZOOM < 0.30 and abs(middle - MIDDLE) < 0.07 and size > 0.2 * w * h:
                around = marks == index
                box = slice(max(0, y - 14), y + h + 14), slice(max(0, x - 14), x + w + 14)
                near = cv2.dilate(around[box].astype(np.uint8), np.ones((25, 25), np.uint8)) > 0
                rim = near & ~(cv2.dilate(around[box].astype(np.uint8), np.ones((9, 9), np.uint8)) > 0)
                found.append((index, x, y, w, h, float(np.median(light[box][rim])) if rim.any() else 0.0))
        found.sort(key=lambda row: row[1])
        # Соседние цифры стоят вплотную: цепочка рвётся там, где промежуток больше обычного.
        chains: list[list] = []
        for row in found:
            if chains and row[1] - chains[-1][-1][1] - chains[-1][-1][3] <= GAP * ZOOM:
                chains[-1].append(row)
            else:
                chains.append([row])
        for group in chains:
            if len(group) > 4:
                continue
            x0, x1 = group[0][1], group[-1][1] + group[-1][3]
            center, reach = PLACES[len(group)]
            shift = abs(LEFT + (x0 + x1) / 2 / ZOOM - center)
            bottoms = [row[2] + row[4] for row in group]
            clear = all(row[5] > level + 12 for row in group) and max(bottoms) - min(bottoms) < 0.08 * ZOOM
            if shift > 0.3:
                continue
            placed = 1 - max(0.0, shift - reach / 2) * 6 if clear and shift < reach else 0.0
            score = 10 * placed + len(group) - 8 * shift
            if score > best[0]:
                best = (score, np.isin(marks, [row[0] for row in group]), [row[1:5] for row in group], placed)
    return best[1], best[2], best[3]


def _view(glyph: np.ndarray, stretch: float, margin: int) -> np.ndarray:
    """Число на белом поле, как строка текста."""
    wide = cv2.resize(glyph, None, fx=stretch, fy=1.0, interpolation=cv2.INTER_LINEAR)
    return cv2.cvtColor(cv2.copyMakeBorder(wide, 14, 14, margin, margin, cv2.BORDER_CONSTANT, value=255), cv2.COLOR_GRAY2RGB)


def read_counts(rgb: np.ndarray, slots: list[Slot], paper: np.ndarray, ocr: Ocr) -> list[Count]:
    """Количество в каждой ячейке. `qty=None`: цифры есть, но прочитать их надёжно нельзя."""
    out: list[Count | None] = [None] * len(slots)
    clean, again, owners = [], [], []
    size = round((RIGHT - LEFT) * ZOOM), round((BOTTOM - TOP) * ZOOM)
    for index, slot in enumerate(slots):
        step = slot.r / ZOOM
        move = np.array([[step, 0, slot.x + LEFT * slot.r], [0, step, slot.y + TOP * slot.r]], np.float32)
        patch = cv2.warpAffine(rgb, move, size, flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        if slot.fade < 1:
            patch = np.clip((patch.astype(np.float32) - paper) / max(slot.fade, 0.15) + paper, 0, 255)
        mask, boxes, placed = _glyphs(patch)
        if not boxes:
            # У бледной ячейки цифра почти сливается с бумагой, поэтому её отсутствие ничего не доказывает.
            out[index] = Count(1, 0.96) if slot.fade == 1 else Count(None, 0.0)
            continue
        if not placed:
            out[index] = Count(None, 0.0)
            continue
        x0, x1 = min(b[0] for b in boxes), max(b[0] + b[2] for b in boxes)
        y0, y1 = min(b[1] for b in boxes), max(b[1] + b[3] for b in boxes)
        near = cv2.dilate(mask[y0:y1, x0:x1].astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
        glyph = np.where(near, patch.astype(np.float32).mean(2)[y0:y1, x0:x1], 255)
        glyph = np.clip((glyph - 60) * 255 / 130, 0, 255).astype(np.uint8)
        clean.append(_view(glyph, 1.0, 26))
        again.append(_view(glyph, 1.25, 60))
        owners.append((index, len(boxes), placed, LEFT + x0 / ZOOM))
    # Каждое число читается дважды в разном виде: на мелком снимке 58 и 59 модель иногда путает, но не дважды одинаково.
    readings = ocr.texts(clean + again)
    for (index, digits, placed, left), (text, score), (other, second) in zip(
        owners, readings[: len(clean)], readings[len(clean) :], strict=True
    ):
        qty = parse(text)
        good = qty is not None and qty > 0 and len(re.sub(r"\D", "", text)) == digits and parse(other) == qty
        score = min(score, second)
        faded = 1.0 if slots[index].fade == 1 else 0.8
        sure = float(score * faded * placed)
        out[index] = Count(qty, sure, text, float(left)) if good and score >= 0.5 else Count(None, 0.0, text)
    return out  # type: ignore[return-value]
