"""Экраны, где предметы подписаны или лежат на карточках: Универсопедия, книга рецептов, соседи."""

from __future__ import annotations

import re
from dataclasses import dataclass

import cv2
import numpy as np

from .grid import CANVAS, Slot
from .names import Names
from .ocr import Line, Ocr

CREAM = np.array([244, 244, 228], np.float32)
FRAME = np.array([252, 247, 230], np.float32)
TITLE_TOP = 0.13  # ниже заголовка страницы


@dataclass(frozen=True)
class Tile:
    """Подпись под предметом в Универсопедии."""

    text: str
    score: float
    box: tuple[float, float, float, float]
    stars: int


@dataclass(frozen=True)
class Person:
    key: str
    score: float
    name_score: float
    text: str
    box: tuple[float, float, float, float]
    bond: int | None
    bond_score: float
    points: tuple[int, int] | None


def is_collection(rgb: np.ndarray) -> bool:
    """Страница Универсопедии: кремовый лист, а не тёмный мир и не панель рюкзака."""
    small = cv2.resize(rgb, (96, 54), interpolation=cv2.INTER_AREA).astype(np.float32)
    page = np.abs(small[10:46, 4:90] - CREAM).max(2) < 14
    # Верх страницы окрашен в цвет раздела, у остальных кремовых экранов он другой.
    band = small[1:4, 45:80].mean((0, 1))
    coloured = band[2] > 150 or band[1] > band[0] + 5
    return bool(page.mean() > 0.35 and coloured and np.abs(band - CREAM).max() >= 14)


def read_collection(rgb: np.ndarray, ocr: Ocr, names: Names, *, cropped: bool = False) -> list[Tile]:
    """Подписи собранных предметов. У ненайденных вместо имени серые знаки вопроса, они сюда не попадают."""
    top = 0 if cropped else round(CANVAS * TITLE_TOP)
    area = rgb[top:]
    light = cv2.cvtColor(area, cv2.COLOR_RGB2GRAY)
    mask = light < 148
    if not cropped:
        mask &= np.ptp(area, axis=2) < 60
    lines = ocr.lines(area, mask)
    if cropped:
        lines += ocr.lines(255 - area, light > 162)
    lines = sorted((line for line in lines if re.search(r"[^\W\d_]{2}", line.text)), key=lambda line: line.y)
    out: list[Tile] = []
    used: set[int] = set()
    for index, line in enumerate(lines):
        if index in used:
            continue
        parts = [line]
        for other in range(index + 1, len(lines)):
            below = lines[other]
            previous = parts[-1]
            if below.y - previous.y > 2 * previous.h + 8:
                break
            if other in used or below.y < previous.y + previous.h or abs(below.cx - line.cx) >= 14:
                continue
            if _join([*parts, below]) not in names and (_join(parts) in names or below.text in names):
                break
            parts.append(below)
            used.add(other)
        x0, x1 = min(p.x for p in parts), max(p.x + p.w for p in parts)
        y0, y1 = parts[0].y + top, parts[-1].y + parts[-1].h + top
        stars = 0 if cropped else _stars(rgb, line.cx, y0)
        out.append(Tile(_join(parts), min(p.score for p in parts), (x0, y0, x1 - x0, y1 - y0), stars))
    return out


def _join(parts: list[Line]) -> str:
    text = parts[0].text
    for part in parts[1:]:
        text += part.text if text.endswith("-") else " " + part.text
    return text


def _stars(rgb: np.ndarray, x: float, y: float) -> int:
    """Золотые ромбики над подписью: лучшая находка этого существа."""
    area = rgb[max(0, round(y - 46)) : round(y - 4), max(0, round(x - 60)) : round(x + 60)].astype(np.int16)
    if not area.size:
        return 0
    gold = (area[..., 0] > 200) & (area[..., 1] > 140) & (area[..., 2] < 110)
    count, _, stats, _ = cv2.connectedComponentsWithStats(gold.astype(np.uint8), connectivity=8)
    sizes = [row for row in stats[1:count] if 5 <= row[2] <= 24 and 5 <= row[3] <= 24 and row[4] >= 20]
    return len(sizes) if len(sizes) <= 3 else 0


def recipe_cards(rgb: np.ndarray) -> list[Slot]:
    """Карточки блюд в книге рецептов: светлый круг, в котором лежит иконка."""
    area = rgb[:, : min(rgb.shape[1], 1100)].astype(np.float32)
    frame = (np.abs(area - FRAME).max(2) < 14).astype(np.uint8)
    shapes, tree = cv2.findContours(frame, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if tree is None:
        return []
    holes = [cv2.boundingRect(shape) for shape, row in zip(shapes, tree[0], strict=True) if row[3] >= 0]
    holes = [box for box in holes if 110 < box[2] < 260 and 1.1 < box[3] / box[2] < 1.32]
    if len(holes) < 2:
        return []
    width = float(np.median([box[2] for box in holes]))
    holes = [box for box in holes if abs(box[2] - width) < 0.06 * width]
    # Метка «Новое» разрывает рамку, поэтому недостающие карточки достраиваются по шагу сетки.
    pitch_x, pitch_y = 1.2 * width, 1.41 * width
    x0, y0 = min(box[0] for box in holes) + width / 2, holes[0][1]
    out = []
    for row in range(-4, 5):
        for col in range(-2, 5):
            x, y = x0 + col * pitch_x, y0 + row * pitch_y
            near = next((b for b in holes if abs(b[0] + b[2] / 2 - x) < 0.12 * width and abs(b[1] - y) < 0.12 * width), None)
            if near:
                x, y = near[0] + near[2] / 2, near[1]
            y += 0.528 * width
            tone = _pale_disc(rgb, x, y, 0.33 * width)
            if tone:
                out.append(Slot(x, y, 0.345 * width, tone))
    return out


def _pale_disc(rgb: np.ndarray, x: float, y: float, radius: float) -> tuple[int, int, int] | None:
    """Цвет светлого круга на карточке. None: карточки тут нет или она обрезана краем списка."""
    height, width = rgb.shape[:2]
    if not (radius * 1.3 < x < width - radius and 0.1 * height < y < height * 0.9 - radius * 0.6):
        return None
    angles = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    ring = rgb[(y + radius * np.sin(angles)).astype(int), (x + radius * np.cos(angles)).astype(int)].astype(np.float32)
    tone = np.median(ring, axis=0)
    even = (np.abs(ring - tone).max(1) < 16).mean()
    if even < 0.6 or tone.min() < 170:
        return None
    return int(tone[0]) // 4 * 4 + 2, int(tone[1]) // 4 * 4 + 2, int(tone[2]) // 4 * 4 + 2


def read_person(rgb: np.ndarray, names: Names, ocr: Ocr) -> Person | None:
    """Карточка соседа в Звёздной бухте: имя справа вверху и уровень доверия на картинке под ним."""
    height, width = rgb.shape[:2]
    left = max(0, width - 660)
    corner = rgb[60:120, left:width].astype(np.int16)
    if corner.mean() > 110:  # здесь всегда ночное небо
        return None
    area = rgb[90:540, left:width]
    lines = ocr.lines(area, area.min(2) > 205, (18, 56))
    for line in sorted(lines, key=lambda row: row.y):
        key, score, _ = names.find(line.text)
        if key is None or line.y > 160:
            continue
        # Уровень напечатан на баннере на фиксированном месте относительно имени.
        y, x = round(90 + line.cy + 185), left
        digit = rgb[y : y + 72, x + 15 : x + 80]
        [(text, sure)] = ocr.texts([digit])
        bond = int(text) if re.fullmatch(r"[1-8]", text) and sure > 0.8 else None
        points = next((m for row in lines if (m := re.fullmatch(r"(\d{1,3})/(\d{1,3})", row.text.replace(" ", "")))), None)
        return Person(
            key,
            score * line.score,
            score,
            line.text,
            (left + line.x, 90 + line.y, line.w, line.h),
            bond,
            sure,
            (int(points[1]), int(points[2])) if points else None,
        )
    return None
