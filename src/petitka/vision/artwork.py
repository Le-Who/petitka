"""Подсказки по рисункам существ, когда рядом нет читаемой подписи."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .matcher import Matcher

SIDE = 28
MAX_BOXES = 144  # На пёстром фоне бывает несколько тысяч ложных контуров.
type Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class Drawing:
    box: Box
    key: str | None
    options: list[dict]


def _fit(image: np.ndarray, box: Box) -> np.ndarray:
    """Привести рисунок без полей к общей шкале, сохранив пропорции."""
    x, y, w, h = box
    scale = (SIDE - 2) / max(w, h)
    dx, dy = ((SIDE - 1 - (2 * a + b - 1) * scale) / 2 for a, b in ((x, w), (y, h)))
    matrix = np.array([[scale, 0, dx], [0, scale, dy]], np.float32)
    return cv2.warpAffine(image, matrix, (SIDE, SIDE), borderMode=cv2.BORDER_REPLICATE)


def _boxes(rgb: np.ndarray) -> list[Box]:
    # Вложенные контуры тоже важны: вокруг рисунка нередко есть карточка или цветной круг.
    edges = cv2.Canny(cv2.GaussianBlur(rgb, (3, 3), 0), 40, 100)
    joined = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(joined, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    groups = {}
    for shape in contours:
        x, y, w, h = cv2.boundingRect(shape)
        if min(w, h) < 14 or max(w, h) < 26 or max(w, h) > 4 * min(w, h):
            continue
        # У внешнего и внутреннего контура почти совпадают границы.
        groups.setdefault((x // 4, y // 4, w // 4, h // 4), (x, y, w, h))
    return sorted(groups.values(), key=lambda box: box[2] * box[3], reverse=True)[:MAX_BOXES]


def _overlap(first: Box, second: Box) -> bool:
    x, y, w, h = first
    a, b, u, v = second
    width = max(0, min(x + w, a + u) - max(x, a))
    height = max(0, min(y + h, b + v) - max(y, b))
    return width * height > 0.6 * min(w * h, u * v)


class CreatureArt:
    """Сравнение с полупрозрачными иконками из уже загруженного справочника."""

    def __init__(self, matcher: Matcher):
        self.keys = []
        samples = []
        for ref, rgba in zip(matcher.refs, matcher.fine, strict=True):
            if not ref.key.startswith("critter."):
                continue
            box = cv2.boundingRect((rgba[..., 3] > 100).astype(np.uint8))
            if min(box[2:]) < 4:
                continue
            self.keys.append(ref.key)
            samples.append(_fit(rgba, box))
        # В Matcher цвет уже умножен на прозрачность.
        atlas = np.asarray(samples, np.float32).reshape(-1, SIDE, SIDE, 4)
        self.ink = atlas[..., :3]
        self.alpha = atlas[..., 3:] / 255
        small = atlas.reshape(-1, SIDE // 4, 4, SIDE // 4, 4, 4).mean(axis=(2, 4))
        self.small_ink, self.small_alpha = small[..., :3], small[..., 3:] / 255

    def find(self, rgb: np.ndarray) -> list[Drawing]:
        if not self.keys:
            return []
        found = []
        for box in _boxes(rgb):
            if drawing := self._match(rgb, box):
                found.append(drawing)
        chosen = []
        for drawing in sorted(found, key=lambda row: -row.options[0]["score"]):
            if not any(_overlap(drawing.box, row.box) for row in chosen):
                chosen.append(drawing)
        return chosen

    def _match(self, rgb: np.ndarray, box: Box) -> Drawing | None:
        patch = _fit(rgb, box).astype(np.float32)
        _, _, w, h = box
        x, y = (np.abs(np.arange(SIDE) - (SIDE - 1) / 2) - (SIDE - 2) * d / (2 * max(w, h)) for d in (w, h))
        edge = np.maximum(y[:, None], x[None, :])
        paper = np.median(patch[np.abs(edge) < 1], axis=0)
        target = patch - paper
        target[edge > 0] = 0  # фон за краем карточки может отличаться
        occupied = np.abs(target).max(2) > 32
        # Пустые ячейки, серые силуэты неоткрытых существ и обрывки подписей.
        if occupied.mean() < 0.08 or np.ptp(patch[occupied], axis=1).mean() < 10:
            return None
        # Отбор на маленьких копиях экономит сотни сравнений для каждой вырезки.
        tiny = cv2.resize(target, (SIDE // 4, SIDE // 4), interpolation=cv2.INTER_AREA)
        small = self.small_ink - self.small_alpha * paper
        front = np.argsort(np.abs(small - tiny).sum((1, 2, 3)))[:12]
        models = self.ink[front] - self.alpha[front] * paper
        scale = np.abs(models).sum((1, 2, 3)) + np.abs(target).sum()
        errors = np.abs(models - target).sum((1, 2, 3)) / np.maximum(scale, 1)
        order = np.argsort(errors)[:4]
        first = float(errors[order[0]])
        if first > 0.28:
            return None
        options = [{"key": self.keys[front[i]], "score": round(float(1 - errors[i]), 3)} for i in order if errors[i] < 0.42]
        ambiguous = len(order) > 1 and errors[order[1]] - first < 0.04
        return Drawing(box, None if ambiguous else options[0]["key"], options)
