"""Имя с экрана → предмет справочника. Прощает одну-две ошибки распознавания, но не угадывает."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

import numpy as np

from ..catalog import fold

#: Латинские буквы, которые распознавание путает с такими же на вид русскими.
TWINS = str.maketrans("ABCEHKMOPTXYaceopxykmuhtrn", "АВСЕНКМОРТХУасеорхукмиһтгп".replace("һ", "н"))
LETTERS = "абвгдежзийклмнопрстуфхцчшщъыьэюяabcdefghijklmnopqrstuvwxyz0123456789 "


def distance(left: str, right: str, limit: int) -> int:
    """Число исправлений между строками. Больше `limit` не считает точно."""
    if abs(len(left) - len(right)) > limit:
        return limit + 1
    row = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        before, row[0] = row[0], i
        for j, b in enumerate(right, 1):
            before, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, before + (a != b))
        if min(row) > limit:
            return limit + 1
    return row[-1]


def _counts(text: str) -> np.ndarray:
    return np.array([text.count(letter) for letter in LETTERS], np.int16)


class Names:
    """Имена набора предметов на двух языках. Один предмет может иметь несколько написаний."""

    def __init__(self, entries: Iterable[tuple[str, str]]):
        owners: dict[str, list[str]] = defaultdict(list)
        for key, name in entries:
            if (plain := fold(name)) and key not in owners[plain]:
                owners[plain].append(key)
        self.owners = dict(owners)
        self.names = list(self.owners)
        self._table = np.array([_counts(name) for name in self.names]).reshape(len(self.names), len(LETTERS))

    def __contains__(self, text: str) -> bool:
        return fold(text) in self.owners

    def find(self, text: str) -> tuple[str | None, float, list[dict]]:
        """(предмет или None, уверенность, похожие варианты). None: не похоже ни на что или похоже на разное."""
        found: dict[str, float] = {}
        for plain in {fold(text), fold(text.translate(TWINS))}:
            if len(plain) < 3 and plain not in self.owners:
                continue
            limit = 0 if len(plain) < 5 else 1 if len(plain) < 8 else 2 if len(plain) < 16 else 3
            close = np.abs(self._table - _counts(plain)).sum(1) <= 2 * (limit + 2)
            for index in np.nonzero(close)[0]:
                name = self.names[index]
                off = distance(plain, name, limit + 2)
                if off <= limit + 2:
                    score = 1 - off / max(4, len(name)) - (0.25 if off > limit else 0)
                    for key in self.owners[name]:
                        found[key] = max(found.get(key, 0.0), score)
        ranked = sorted(found.items(), key=lambda row: -row[1])
        options = [{"key": key, "score": round(score, 3)} for key, score in ranked[:5]]
        if not ranked:
            return None, 0.0, []
        best = ranked[0][1]
        rival = next((score for key, score in ranked[1:]), 0.0)
        exact = best == 1.0
        if best < 0.7 or (not exact and best - rival < 0.08) or (exact and rival == 1.0):
            return None, best / 2, options
        return ranked[0][0], best, options
