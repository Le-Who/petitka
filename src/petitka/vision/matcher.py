"""Узнавание предмета по иконке.

Иконка накладывается на круг того же цвета, что и в ячейке, и сравнивается с ней точка за точкой. Грубый проход
по всем иконкам отбирает похожие, точный проход двигает и масштабирует каждую. Уверенность даёт не сходство само
по себе, а отрыв от следующей похожей иконки именно в тех точках, где они отличаются.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .grid import Slot, Tone

COARSE, FINE = 24, 48
SHARE = 0.915  # сторона иконки относительно диаметра круга
CARD_TILT, CARD_SIDE, CARD_ART = 9.0, 0.76, 0.60
SHORTLIST, FINALISTS = 14, 5
#: Пакетики семян отличаются только рисунком в центре. Если отличие не больше EMBLEM точек, сам рисунок должен совпасть
#: с точностью EMBLEM_FIT, иначе это может быть предмет, которого нет в справочнике.
EMBLEM, EMBLEM_FIT, EMBLEM_MARGIN = 150, 0.40, 0.40


@dataclass(frozen=True)
class Reference:
    key: str
    path: Path
    card: bool = False


@dataclass(frozen=True)
class Match:
    """`error`: среднее отличие от иконки, 0..255. `margin`: насколько хуже подходит вторая похожая, 0..1.
    `residue`: отличие от лучшей иконки в каждой точке квадрата, описанного вокруг ячейки."""

    ranked: list[tuple[int, float]]
    error: float
    margin: float
    residue: np.ndarray

    def stray(self, left: float, right: float) -> float:
        """Среднее отличие в полосе, где игра печатает количество. Границы в радиусах от центра ячейки."""
        y0, y1, x0, x1 = (round((edge + 1) * FINE / 2) for edge in (0.435, 0.735, left, right))
        return float(self.residue[y0:y1, x0:max(x1, x0 + 1)].mean())


def _load(ref: Reference) -> np.ndarray | None:
    """Иконка RGBA в квадрате FINE×FINE, как она лежит в круге. Цвет уже умножен на прозрачность."""
    raw = cv2.imdecode(np.frombuffer(ref.path.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)
    if raw is None:
        return None
    if raw.ndim == 2:
        raw = cv2.cvtColor(raw, cv2.COLOR_GRAY2BGRA)
    icon = cv2.cvtColor(raw, cv2.COLOR_BGRA2RGBA if raw.shape[2] == 4 else cv2.COLOR_BGR2RGBA)
    side = round(FINE * (CARD_ART if ref.card else SHARE))
    icon = cv2.resize(cv2.cvtColor(icon, cv2.COLOR_RGBA2mRGBA), (side, side), interpolation=cv2.INTER_AREA)
    gap = (FINE - side) // 2
    whole = cv2.copyMakeBorder(icon, gap, FINE - side - gap, gap, FINE - side - gap, cv2.BORDER_CONSTANT, value=(0, 0, 0, 0))
    if not ref.card:
        return whole
    art = _tilt(whole).astype(np.float32)
    return (art + _card() * (1 - art[..., 3:] / 255)).round().astype(np.uint8)


def _quiet_load(ref: Reference) -> np.ndarray | None:
    try:
        return _load(ref)
    except (OSError, cv2.error):
        return None


def _tilt(picture: np.ndarray) -> np.ndarray:
    turn = cv2.getRotationMatrix2D(((FINE - 1) / 2, (FINE - 1) / 2), -CARD_TILT, 1.0)
    return cv2.warpAffine(picture, turn, (FINE, FINE), flags=cv2.INTER_LINEAR)


@lru_cache(maxsize=1)
def _card() -> np.ndarray:
    """Белая карточка со скруглёнными углами, на которой игра рисует карту идей."""
    size = FINE * 4
    side, bend = round(size * CARD_SIDE), round(size * CARD_SIDE / 8)
    start = (size - side) // 2
    mask = np.zeros((size, size), np.uint8)
    cv2.rectangle(mask, (start + bend, start), (start + side - bend, start + side), 255, -1)
    cv2.rectangle(mask, (start, start + bend), (start + side, start + side - bend), 255, -1)
    for x in (start + bend, start + side - bend):
        for y in (start + bend, start + side - bend):
            cv2.circle(mask, (x, y), bend, 255, -1)
    inner = cv2.erode(mask, np.ones((9, 9), np.uint8))
    colours = ((243, 92), (239, 82), (226, 66))
    card = np.dstack([np.where(inner > 0, light, dark) * (mask > 0) for light, dark in colours] + [mask])
    return _tilt(cv2.resize(card.astype(np.float32), (FINE, FINE), interpolation=cv2.INTER_AREA))


def _disc(size: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    line = (np.arange(size) - (size - 1) / 2) / (size / 2)
    xx, yy = np.meshgrid(line, line)
    return xx, yy, np.hypot(xx, yy)


def _weights(size: int) -> np.ndarray:
    """Что сравнивать: круг без угла с количеством. Углы с «Новое», звёздами и весами весят меньше."""
    xx, yy, far = _disc(size)
    weight = (far < 0.95).astype(np.float32)
    weight[(xx > 0.25) & (yy > 0.36)] = 0
    weight[(yy < -0.42) & (xx > -0.1)] *= 0.35
    weight[(yy < -0.5) & (xx < -0.1)] *= 0.5
    weight[(yy > 0.35) & (xx < -0.35)] *= 0.5
    return weight


class Matcher:
    def __init__(self, references: list[Reference]):
        with ThreadPoolExecutor(4) as pool:
            loaded = list(pool.map(_quiet_load, references))
        #: Недокачанный или битый файл просто не участвует: такой предмет не будет узнан.
        self.refs = [ref for ref, icon in zip(references, loaded, strict=True) if icon is not None]
        fine = [icon for icon in loaded if icon is not None]
        self.fine = np.array(fine, np.uint8).reshape(len(fine), FINE, FINE, 4)
        small = [cv2.resize(row, (COARSE, COARSE), interpolation=cv2.INTER_AREA) for row in self.fine]
        self.small = np.array(small, np.uint8).reshape(len(fine), COARSE, COARSE, 4)
        self._coarse_weight = np.repeat(_weights(COARSE).ravel(), 3)
        self._fine_weight = _weights(FINE)
        self._planes: dict[Tone, tuple[np.ndarray, np.ndarray]] = {}

    def _plane(self, tone: Tone) -> tuple[np.ndarray, np.ndarray]:
        """Все иконки на круге нужного цвета, в виде матрицы для быстрого сравнения."""
        if tone not in self._planes:
            if len(self._planes) >= 6:
                self._planes.pop(next(iter(self._planes)))
            part = self.small.astype(np.float32)
            flat = (part[..., :3] + (1 - part[..., 3:] / 255) * np.array(tone, np.float32)).reshape(len(part), -1)
            self._planes[tone] = flat, (flat * flat) @ self._coarse_weight
        return self._planes[tone]

    def _patches(self, rgb: np.ndarray, slot: Slot, paper: np.ndarray, places: list[tuple[float, float, float]]) -> np.ndarray:
        """Ячейка в стандартном размере при разных (масштаб, сдвиг x, сдвиг y). Бледная возвращается к обычной яркости."""
        out = np.empty((len(places), FINE, FINE, 3), np.float32)
        for row, (scale, dx, dy) in enumerate(places):
            radius = slot.r * scale
            step = 2 * radius / FINE
            move = np.array([[step, 0, slot.x + dx * slot.r - radius + step / 2],
                             [0, step, slot.y + dy * slot.r - radius + step / 2]], np.float32)
            out[row] = cv2.warpAffine(rgb, move, (FINE, FINE), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                      borderMode=cv2.BORDER_REPLICATE)
        return np.clip((out - paper) / slot.fade + paper, 0, 255) if slot.fade < 1 else out

    def match(self, rgb: np.ndarray, slot: Slot, paper: np.ndarray,
              allow: Callable[[Reference], bool] | None = None) -> Match | None:
        if not self.refs:
            return None
        places = [(1.0, dx, dy) for dx in (-0.06, 0.0, 0.06) for dy in (-0.06, 0.0, 0.06)]
        patches = self._patches(rgb, slot, paper, places)
        chosen = self._shortlist(patches, slot.tone, allow)
        if not chosen:
            return None
        icons = self.fine[chosen].astype(np.float32)
        views = icons[..., :3] + (1 - icons[..., 3:] / 255) * np.array(slot.tone, np.float32)
        errors = self._errors(views, patches)
        order = np.argsort(errors.min(1))
        best = {int(i): (float(errors[i].min()), int(errors[i].argmin())) for i in order}
        front = [int(i) for i in order[:FINALISTS]]
        _, mx, my = places[best[front[0]][1]]
        nudge = (-0.03, 0.0, 0.03)
        near = [(scale, mx + dx, my + dy) for scale in (0.96, 1.0, 1.04) for dx in nudge for dy in nudge]
        closer = self._patches(rgb, slot, paper, near)
        for i, row in zip(front, self._errors(views[front], closer), strict=True):
            best[i] = min(best[i], (float(row.min()), len(places) + int(row.argmin())))
        ranked = sorted(best, key=lambda i: best[i][0])
        first = ranked[0]
        patch = np.concatenate([patches, closer])[best[first][1]]
        rival = next((i for i in ranked[1:] if self._look(chosen[i]) != self._look(chosen[first])), None)
        margin = self._margin(patch, views[first], views[rival]) if rival is not None else 1.0
        return Match([(chosen[i], best[i][0]) for i in ranked], best[first][0], margin,
                     np.abs(patch - views[first]).max(2))

    def _look(self, index: int) -> tuple[Path, bool]:
        return self.refs[index].path, self.refs[index].card

    def _shortlist(self, patches: np.ndarray, tone: Tone, allow: Callable[[Reference], bool] | None) -> list[int]:
        flat, squares = self._plane(tone)
        probes = np.stack([cv2.resize(patch, (COARSE, COARSE), interpolation=cv2.INTER_AREA).ravel() for patch in patches])
        score = (squares[:, None] - 2 * (flat @ (probes * self._coarse_weight).T)
                 + ((probes * probes) @ self._coarse_weight)[None]).min(1)
        if allow is not None:
            score[[not allow(ref) for ref in self.refs]] = np.inf
        return [int(i) for i in np.argsort(score)[:SHORTLIST] if np.isfinite(score[i])]

    def _errors(self, views: np.ndarray, patches: np.ndarray) -> np.ndarray:
        """Среднее отличие каждой иконки от каждого варианта ячейки. Помехи ограничены, чтобы курсор не решал всё."""
        weight = self._fine_weight.ravel() / self._fine_weight.sum()
        # Каналы вперёд: так сумма по цвету считается сложением больших массивов, это в несколько раз быстрее.
        layers = np.ascontiguousarray(patches.transpose(3, 0, 1, 2)).reshape(3, len(patches), -1)
        out = np.empty((len(views), len(patches)), np.float32)
        for row, view in enumerate(views):
            off = sum(np.abs(layers[band] - view[..., band].ravel()) for band in range(3))
            out[row] = np.minimum(off, 144, out=off) @ weight / 3
        return out

    def _margin(self, patch: np.ndarray, first: np.ndarray, second: np.ndarray) -> float:
        """Доля отличающихся точек, которые голосуют за первую иконку, приведённая к 0..1."""
        gap = np.abs(first - second).mean(2) * self._fine_weight
        differ = gap > 14
        if differ.sum() < 9:
            return 0.0
        near = np.abs(patch - first).mean(2)[differ]
        far = np.abs(patch - second).mean(2)[differ]
        pull = gap[differ]
        vote = float(np.clip(((far - near) * pull).sum() / (pull ** 2).sum(), 0, 1))
        alien = differ.sum() < EMBLEM and (near * pull).sum() > EMBLEM_FIT * (pull ** 2).sum()
        return min(vote, EMBLEM_MARGIN) if alien else vote
