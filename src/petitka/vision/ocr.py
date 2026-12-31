"""Чтение кириллицы, латиницы и цифр без интернета.

Строки на экранах игры лежат на ровном фоне, поэтому их находит простая маска по цвету букв, а нейросеть только читает.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

MODEL = Path(__file__).parent / "models" / "eslav_PP-OCRv5_rec_mobile.onnx"
THREADS = min(4, os.cpu_count() or 1)
HEIGHT = 48
MAX_CAPTIONS = 96  # ограничиваем число вырезок для нейросети на кадрах с пёстрым фоном


@dataclass(frozen=True)
class Line:
    text: str
    score: float
    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


class Ocr:
    """Модели загружаются при первом обращении."""

    def __init__(self, model: Path = MODEL):
        self.model = model
        self._session = None
        self._chars: list[str] = []

    @property
    def available(self) -> bool:
        return self.model.is_file()

    def _recognizer(self):
        if self._session is None:
            import onnxruntime as ort

            if not self.available:
                raise RuntimeError("Не найдена модель для чтения текста. Переустановите приложение.")
            options = ort.SessionOptions()
            options.intra_op_num_threads, options.inter_op_num_threads = THREADS, 1
            options.enable_cpu_mem_arena = False
            options.log_severity_level = 3
            options.add_session_config_entry("session.intra_op.allow_spinning", "0")
            self._session = ort.InferenceSession(str(self.model), options, providers=["CPUExecutionProvider"])
            meta = self._session.get_modelmeta().custom_metadata_map["character"]
            self._chars = ["", *meta.splitlines(), " "]
        return self._session

    def _probabilities(self, crops: Sequence[np.ndarray]) -> list[np.ndarray]:
        """Для каждой вырезки: вероятности символов по шагам. Похожие по ширине идут одной пачкой."""
        session = self._recognizer()
        name = session.get_inputs()[0].name
        out: list[np.ndarray | None] = [None] * len(crops)
        widths = [max(16, round(c.shape[1] * HEIGHT / c.shape[0])) for c in crops]
        order = sorted(range(len(crops)), key=widths.__getitem__)
        for start in range(0, len(order), 8):
            group = order[start : start + 8]
            wide = max(64, -(-max(widths[i] for i in group) // 32) * 32)
            batch = np.zeros((len(group), 3, HEIGHT, wide), np.float32)
            for row, i in enumerate(group):
                scaled = cv2.resize(crops[i], (widths[i], HEIGHT), interpolation=cv2.INTER_CUBIC)
                batch[row, :, :, : widths[i]] = (scaled[..., ::-1].astype(np.float32) / 127.5 - 1).transpose(2, 0, 1)
            result = session.run(None, {name: batch})[0]
            for row, i in enumerate(group):
                steps = max(1, round(result.shape[1] * widths[i] / wide))
                out[i] = result[row, : min(result.shape[1], steps + 1)]
        return out  # type: ignore[return-value]

    @staticmethod
    def _decode(steps: np.ndarray, chars: Sequence[str]) -> tuple[str, float]:
        best, text, scores, last = steps.argmax(1), [], [], 0
        for step, index in enumerate(best):
            if index and index != last:
                text.append(chars[index])
                scores.append(float(steps[step, index]))
            last = index
        return "".join(text), float(np.min(scores)) if scores else 0.0

    def texts(self, crops: Sequence[np.ndarray]) -> list[tuple[str, float]]:
        """Текст каждой вырезки и вероятность её самого слабого символа."""
        return [self._decode(steps, self._chars) for steps in self._probabilities(crops)] if len(crops) else []

    def lines(self, rgb: np.ndarray, mask: np.ndarray, height: tuple[int, int] | None = None) -> list[Line]:
        """Для подписей без известного масштаба расстояние между словами зависит от высоты букв."""
        boxes = _rows(mask, height) if height else _captions(mask)
        edge = max(2, height[0] // 4) if height else 3
        crops = [rgb[max(0, y - edge) : y + h + edge, max(0, x - edge) : x + w + edge] for x, y, w, h in boxes]
        return [
            Line(text.strip(), score, *map(float, box))
            for (text, score), box in zip(self.texts(crops), boxes, strict=True)
            if text.strip()
        ]

    def close(self) -> None:
        self._session = None


def _rows(mask: np.ndarray, height: tuple[int, int]) -> list[tuple[int, int, int, int]]:
    """Склеивает буквы в строки и возвращает рамки (x, y, ширина, высота)."""
    low, high = height
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    letters = np.zeros(mask.shape, np.uint8)
    for x, y, w, h, size in stats[1:count]:
        if h <= high and w <= high * 2.5 and size >= 4:
            letters[y : y + h, x : x + w] = 1
    joined = cv2.morphologyEx(letters, cv2.MORPH_CLOSE, np.ones((1, int(low * 1.1)), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(joined, connectivity=4)
    return [(int(x), int(y), int(w), int(h)) for x, y, w, h, _ in stats[1:count] if low <= h <= high and w >= low * 0.5]


def _captions(mask: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Соседние буквы и слова соединяются, когда зазор между ними не больше высоты буквы."""
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    letters = np.zeros(mask.shape, np.uint8)
    _, _, widths, heights, areas = stats[1:].T
    glyphs = stats[1:][(heights >= 4) & (heights <= 90) & (widths < 7 * heights) & (areas >= 4)]
    for x, y, w, h, _ in glyphs:
        gap = max(4, round(h * 0.55))
        letters[y : y + h, max(0, x - gap) : x + w + gap] = 1
    _, _, stats, _ = cv2.connectedComponentsWithStats(letters, connectivity=4)
    boxes = []
    for x, y, w, h, _ in stats[1:]:
        if 8 <= h <= 96 and 2.4 * h <= w <= 26 * h and mask[y : y + h, x : x + w].mean() < 0.5:
            boxes.append((int(x), int(y), int(w), int(h)))
        if len(boxes) == MAX_CAPTIONS:
            break
    return boxes
