"""Снимок или запись экрана → список предметов. Сомнительное помечается, а не угадывается."""

from __future__ import annotations

import threading
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from ..catalog import Catalog
from ..icons import IconCache
from . import pages
from .artwork import CreatureArt
from .grid import Slot, canvas, find_slots
from .matcher import Match, Matcher, Reference
from .names import Names
from .ocr import Ocr
from .quantity import Count, read_counts

SCREENS = ("bag", "collection", "recipes", "neighbors")
#: Что бывает в рюкзаке и что приложение учитывает. Одежда в запасы не идёт.
STOCK_KINDS = ("critter", "crop", "forage", "furniture", "item")
#: Пороги подобраны на настоящих снимках и на искусственных страницах, см. tools/vision_bench.py.
SURE_MARGIN, WEAK_MARGIN = 0.45, 0.25
SURE_ERROR, CARD_ERROR = 17.0, 19.5
SURE_COUNT = 0.90
CORNER_NOISE = 36.0  # при большем отличии от иконки в этом месте есть цифра, даже если она не распозналась
SMALL_SLOT = 27.0  # радиус ячейки в точках исходного снимка, меньше которого цифры могут потеряться

UNKNOWN = (
    "Не удалось узнать экран. Снимите рюкзак, книгу рецептов или карточку соседа целиком. "
    "Для коллекции подойдёт снимок с названиями или цветными рисунками существ."
)
NO_CREATURES = "Скачайте картинки существ или добавьте их названия списком."
ART = "Рисунок сам по себе не подтверждает поимку. Проверьте каждую подсказку. Звёзды и отметка Морза сохранятся."
NO_ICONS = "Иконки ещё не скачаны, поэтому предметы на этом снимке узнать нельзя."
CLOTHES = "Это вкладка с одеждой. Одежду приложение в запасах не считает."
CUT = "Нижний ряд виден не целиком. Прокрутите список и добавьте ещё один снимок."
EDGE = "Часть ячеек обрезана краем снимка. Захватите их целиком."
SMALL = "Снимок маленький, мелкие цифры могли прочитаться неточно. Лучше снимать в полном размере."

type Progress = Callable[[str, float], None]


@dataclass
class Sighting:
    kind: str
    key: str | None
    qty: int | None
    fields: dict
    confidence: float
    box: tuple[int, int, int, int]
    frame: int
    candidates: list[dict] = field(default_factory=list)
    text: str = ""
    doubts: list[str] = field(default_factory=list)


@dataclass
class Frame:
    index: int
    width: int
    height: int
    screen: str = "unknown"
    note: str = ""


def names_needed(catalog: Catalog) -> list[str]:
    """Файлы иконок, без которых предметы на снимках не узнать."""
    icons = [
        item["icon"] for item in catalog.items.values() if item.get("icon") and (item["kind"] in STOCK_KINDS or "dish" in item)
    ]
    return list(dict.fromkeys(icons))


def _silent(_text: str, _share: float) -> None:
    return None


class Reader:
    """Модели и иконки загружаются при первом снимке и освобождаются в `close()`."""

    def __init__(self, catalog: Catalog, icons: IconCache):
        self.catalog, self.icons = catalog, icons
        self.ocr = Ocr()
        self._matcher: Matcher | None = None
        self._art: CreatureArt | None = None
        self._loaded: frozenset[str] = frozenset()
        self._things: Names | None = None
        self._people: Names | None = None
        self._lock = threading.Lock()

    def ready(self) -> dict:
        """Готовность к чтению: модель текста и доля скачанных иконок."""
        needed = names_needed(self.catalog)
        missing = len(self.icons.missing(needed))
        return {
            "ocr": self.ocr.available,
            "icons": len(needed) - missing,
            "icons_total": len(needed),
            "ready": self.ocr.available and missing < 0.02 * max(1, len(needed)),
        }

    def close(self) -> None:
        with self._lock:
            self.ocr.close()
            self._matcher = self._things = self._people = self._art = None
            self._loaded = frozenset()

    def read(
        self, images: list[Image.Image], hint: str | None = None, progress: Progress = _silent
    ) -> tuple[list[Frame], list[Sighting]]:
        """Читает пачку снимков. Один предмет на нескольких снимках даёт одну запись."""

        def frames() -> Iterable[tuple[np.ndarray, float]]:
            for index, image in enumerate(images):
                upright = ImageOps.exif_transpose(image) or image
                yield np.asarray(upright.convert("RGB")), index / max(1, len(images))

        return self._run(frames(), hint, progress)

    def read_video(
        self, path: Path | str, hint: str | None = None, progress: Progress = _silent
    ) -> tuple[list[Frame], list[Sighting]]:
        """Читает запись экрана: берёт кадры, на которых картинка остановилась или заметно сменилась."""
        return self._run(video_frames(Path(path)), hint, progress)

    def _run(self, source: Iterable[tuple[np.ndarray, float]], hint: str | None, progress: Progress) -> tuple:
        if not self.ocr.available:
            raise RuntimeError("Не найдена модель для чтения текста. Переустановите приложение.")
        frames, found = [], []
        with self._lock:
            progress("Готовлю иконки", 0.0)
            self._prepare()
            for index, (rgb, share) in enumerate(source):
                progress(f"Читаю кадр {index + 1}", share)
                frame, seen = self._frame(index, rgb, hint)
                frames.append(frame)
                found.extend(seen)
        progress("Готово", 1.0)
        return frames, merge(found)

    # Подготовка ------------------------------------------------------------

    def _prepare(self) -> None:
        if self._things is None:
            items = self.catalog.items.values()
            # Одинаковые имена бывают у одежды и её упаковки: в коллекцию идёт сама вещь.
            clothes = {item["ru"] for item in items if item["kind"] == "clothing"}
            listed = [
                item
                for item in items
                if (item["kind"] not in ("recipe", "currency", "item") or "dish" in item)
                and not (item["kind"] == "forage" and item["ru"] in clothes)
            ]
            self._things = Names((item["id"], item[lang]) for item in listed for lang in ("ru", "en"))
            people = self.catalog.neighbors.values()
            self._people = Names((person["id"], person[lang]) for person in people for lang in ("ru", "en"))
        folder = self.icons.folder
        present = frozenset(entry.name for entry in folder.iterdir()) if folder.is_dir() else frozenset()
        if self._matcher is None or present != self._loaded:
            self._matcher = Matcher(self._references(present))
            self._art = CreatureArt(self._matcher)
            self._loaded = present

    def _references(self, present: frozenset[str]) -> list[Reference]:
        out = []
        for key, item in self.catalog.items.items():
            path = self.icons.path(item["icon"]) if item.get("icon") else None
            if path is None or path.name not in present or item["kind"] in ("clothing", "currency"):
                continue
            out.append(Reference(key, path, card=item["kind"] == "recipe" and "dish" not in item))
        return out

    # Один кадр ----------------------------------------------------------------

    def _frame(self, index: int, rgb: np.ndarray, hint: str | None) -> tuple[Frame, list[Sighting]]:
        frame = Frame(index, rgb.shape[1], rgb.shape[0])
        small = min(rgb.shape[:2]) < 240
        unresolved = []
        if small and (seen := self._read_bag(frame, rgb)) is not None:  # вырезанный ряд ячеек бывает и ниже
            frame.screen = "bag"
            return frame, seen
        if not small:
            big, scale = canvas(rgb)
            for screen in sorted(SCREENS, key=lambda name: name != hint):
                seen = self._read_bag(frame, rgb) if screen == "bag" else getattr(self, f"_read_{screen}")(frame, big, scale)
                if seen is not None:
                    frame.screen = screen
                    if screen != "collection":
                        return frame, seen
                    if any(row.key for row in seen):
                        return frame, self._with_artwork(frame, big, scale, seen)
                    unresolved = seen
                    break
        scale = min(1.0, 2560 / max(rgb.shape[:2]))
        if scale < 1:
            size = max(1, round(frame.width * scale)), max(1, round(frame.height * scale))
            rgb = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA)
        labels = self._read_collection(frame, rgb, scale, cropped=True)
        if labels:
            frame.note = "По названиям отмечается только поимка. Звёзды и отметка «Отдано Морзу» не изменятся."
        if seen := self._with_artwork(frame, rgb, scale, labels or unresolved):
            frame.screen = "collection"
            return frame, seen
        if not frame.note:
            frame.note = "Снимок слишком маленький, на нём ничего не разобрать." if small else UNKNOWN
        if not self._art.keys:
            frame.note += " " + NO_CREATURES
        return frame, []

    def _with_artwork(self, frame: Frame, rgb: np.ndarray, scale: float, labels: list[Sighting]) -> list[Sighting]:
        """Добавить только неподписанные рисунки. Подпись надёжнее догадки по рисунку."""
        out = list(labels)
        for drawing in self._art.find(rgb):
            box = _back(drawing.box, scale)
            x, y, w, h = box
            if any(
                row.key
                and (
                    row.key == drawing.key
                    or (abs(row.box[0] + row.box[2] / 2 - x - w / 2) < max(w, h) / 2 and y < row.box[1] < y + h + max(w, h))
                )
                for row in labels
            ):
                continue
            out.append(
                Sighting(
                    "collect",
                    drawing.key,
                    None,
                    {"caught": True},
                    drawing.options[0]["score"],
                    box,
                    frame.index,
                    drawing.options,
                    doubts=["art"],
                )
            )
        if len(out) > len(labels):
            frame.note = ART
        return out

    def _read_bag(self, frame: Frame, picture: np.ndarray) -> list[Sighting] | None:
        bag = find_slots(picture)
        if bag is None:
            return None
        rgb, scale, slots, paper = bag.rgb, bag.scale, bag.slots, bag.paper
        if self._clothes_tab(rgb):
            frame.note = CLOTHES
            return []
        if not self._matcher or not self._matcher.refs:
            frame.note = NO_ICONS
            return []
        whole = [slot for slot in slots if not slot.cut]
        small = whole and whole[0].r / scale < SMALL_SLOT
        partial = CUT if bag.window else EDGE
        frame.note = " ".join(note for note, on in ((SMALL, small), (partial, len(whole) < len(slots))) if on)
        counts = read_counts(rgb, whole, paper, self.ocr)
        out = []
        for slot, count in zip(whole, counts, strict=True):
            match = self._matcher.match(rgb, slot, paper)
            if match:
                out.append(self._stock(frame, slot, scale, match, count))
        return out

    def _clothes_tab(self, rgb: np.ndarray) -> bool:
        width = rgb.shape[1]
        if width <= 300:  # на узкой вырезке заголовка нет
            return False
        title = rgb[:66, max(0, width - 620) : width - 300]
        lines = self.ocr.lines(title, title.max(2) < 120, (13, 40))
        return any(word in line.text.casefold() for line in lines for word in ("одежд", "clothing"))

    def _stock(self, frame: Frame, slot: Slot, scale: float, match: Match, count: Count) -> Sighting:
        key, sure, doubts = self._judge(match, slot.fade < 1)
        qty, trust = count.qty, count.confidence
        silent = count.qty == 1 and not count.text
        # Единицу игра не пишет. Если угол не похож на пустой угол этой иконки, цифру просто не удалось увидеть.
        if silent and key and match.stray(0.54, 0.80) > CORNER_NOISE and not self._matcher.refs[match.ranked[0][0]].card:
            qty, trust = None, 0.0
        elif silent and (key is None or slot.r / scale < SMALL_SLOT):
            trust = min(trust, 0.5)
        elif not silent and qty and match.stray(count.left - 0.20, count.left - 0.07) > CORNER_NOISE:
            trust = min(trust, 0.5)  # слева от прочитанных цифр есть ещё одна
        if qty is None or trust < SURE_COUNT:
            doubts.append("qty")
        box = (slot.x - slot.r, slot.y - slot.r, 2 * slot.r, 2 * slot.r)
        level = sure if qty is None else min(sure, max(trust, 0.4))
        level = round(level if qty is not None else level * 0.5, 3)
        return Sighting("stock", key, qty, {}, level, _back(box, scale), frame.index, self._candidates(match), count.text, doubts)

    def _judge(self, match: Match, faded: bool) -> tuple[str | None, float, list[str]]:
        """Предмет, уверенность и сомнения по иконке."""
        refs = self._matcher.refs
        first = refs[match.ranked[0][0]]
        limit = CARD_ERROR if first.card else SURE_ERROR
        twins = [refs[i].key for i, _ in match.ranked if refs[i].path == first.path and refs[i].card == first.card]
        if match.margin < WEAK_MARGIN or match.error > limit + 2:
            return None, round(0.4 * match.margin, 3), ["icon"]
        if match.margin < SURE_MARGIN + 0.05 * faded or match.error > limit:
            return first.key, 0.6, ["icon"]
        if len(twins) > 1:
            return first.key, 0.6, ["name"]
        sure = 0.92 + 0.08 * min(1.0, (match.margin - SURE_MARGIN) / 0.35)
        return first.key, sure - 0.1 * faded, []

    def _candidates(self, match: Match) -> list[dict]:
        rows = [{"key": self._matcher.refs[i].key, "score": round(max(0.0, 1 - error / 48), 3)} for i, error in match.ranked]
        return rows[:5]

    def _read_collection(self, frame: Frame, rgb: np.ndarray, scale: float, *, cropped: bool = False) -> list[Sighting] | None:
        if not cropped and not pages.is_collection(rgb):
            return None
        out = []
        for tile in pages.read_collection(rgb, self.ocr, self._things, cropped=cropped):
            key, score, options = self._things.find(tile.text)
            if not options or (cropped and (not key or not key.startswith("critter.") or score < 0.85)):
                continue
            fields = {"caught": True}
            if tile.stars and key and key.startswith("critter."):
                fields["stars"] = tile.stars
            # Имя целиком совпало со справочником: это надёжнее оценки самого распознавания.
            level = max(0.9, tile.score) if score == 1.0 else score * max(tile.score, 0.5)
            doubts = [] if key and score == 1.0 else ["name"]
            if cropped and not doubts:
                doubts.append("collection")
            out.append(
                Sighting(
                    "collect", key, None, fields, round(level, 3), _back(tile.box, scale), frame.index, options, tile.text, doubts
                )
            )
        if not out and not cropped:
            frame.note = "Не разобрал подписи и рисунки. Подойдёт более крупный снимок или список названий."
        return out

    def _read_recipes(self, frame: Frame, rgb: np.ndarray, scale: float) -> list[Sighting] | None:
        cards = pages.recipe_cards(rgb)
        if not cards:
            return None
        if not self._matcher or not self._matcher.refs:
            frame.note = NO_ICONS
            return []
        out = []
        blank = np.zeros(3, np.float32)
        for slot in cards:
            match = self._matcher.match(rgb, slot, blank, lambda ref: "dish" in self.catalog.items[ref.key])
            if match is None:
                continue
            key, sure, doubts = self._judge(match, False)
            box = (slot.x - slot.r, slot.y - slot.r, 2 * slot.r, 2 * slot.r)
            out.append(
                Sighting(
                    "recipe",
                    key,
                    None,
                    {"known": True},
                    round(sure, 3),
                    _back(box, scale),
                    frame.index,
                    self._candidates(match),
                    "",
                    doubts,
                )
            )
        return out

    def _read_neighbors(self, frame: Frame, rgb: np.ndarray, scale: float) -> list[Sighting] | None:
        person = pages.read_person(rgb, self._people, self.ocr)
        if person is None:
            return None
        fields = {} if person.bond is None else {"bond": person.bond}
        if person.points:
            fields["points"] = list(person.points)
        doubts = [code for code, on in (("name", person.name_score < 1), ("qty", person.bond is None)) if on]
        level = round(person.score * (person.bond_score if fields else 0.5), 3)
        options = [{"key": person.key, "score": round(person.score, 3)}]
        return [
            Sighting(
                "neighbor", person.key, None, fields, level, _back(person.box, scale), frame.index, options, person.text, doubts
            )
        ]


def _back(box: tuple[float, float, float, float], scale: float) -> tuple[int, int, int, int]:
    """Рамка в точках исходного снимка."""
    x, y, w, h = (round(value / scale) for value in box)
    return max(0, x), max(0, y), w, h


# Объединение кадров -------------------------------------------------------------


def merge(found: list[Sighting]) -> list[Sighting]:
    """Один предмет, снятый несколько раз, становится одной записью. Две стопки на одном кадре складываются."""
    groups: dict[tuple[str, str], dict[int, list[Sighting]]] = defaultdict(lambda: defaultdict(list))
    unknown: dict[tuple, dict[int, list[Sighting]]] = defaultdict(lambda: defaultdict(list))
    for sighting in found:
        if sighting.key:
            groups[sighting.kind, sighting.key][sighting.frame].append(sighting)
        else:
            likely = sighting.candidates[0]["key"] if sighting.candidates else sighting.text
            unknown[sighting.kind, likely][sighting.frame].append(sighting)
    out = [_combine([_stack(rows) for rows in frames.values()], frames) for frames in groups.values()]
    for name, frames in unknown.items():
        rows = max(frames.values(), key=len)
        # На другом кадре этот же предмет узнан уверенно, отдельная загадка не нужна.
        if name not in groups or not set(groups[name]) - set(frames):
            out.extend(rows)
    return sorted(out, key=lambda s: (s.frame, s.box[1] // 20, s.box[0]))


def _stack(rows: list[Sighting]) -> Sighting:
    """Стопки одного предмета на одном кадре: общее количество."""
    if len(rows) == 1 or rows[0].kind != "stock":
        return max(rows, key=lambda s: s.confidence)
    best = max(rows, key=lambda s: s.confidence)
    known = [row.qty for row in rows]
    total = None if None in known else sum(known)
    doubts = list(dict.fromkeys(code for row in rows for code in row.doubts))
    if total is None and "qty" not in doubts:
        doubts.append("qty")
    return replace(best, qty=total, confidence=min(row.confidence for row in rows), doubts=doubts)


def _combine(totals: list[Sighting], frames: dict[int, list[Sighting]]) -> Sighting:
    """Один предмет с разных кадров: самое уверенное количество, а при расхождении ещё и сомнение."""
    parts = {index: Counter(row.qty for row in rows) for index, rows in frames.items()}
    # Кадр, где видны все стопки другого кадра и ещё одна, не спорит с ним, а дополняет.
    full = [t for t in totals if not any(parts[t.frame] < other for other in parts.values())]
    best = max(full, key=lambda s: (s.qty is not None, s.confidence, s.qty or 0))
    merged = {key: value for total in sorted(totals, key=lambda s: s.confidence) for key, value in total.fields.items()}
    if len({total.qty for total in full if total.qty is not None}) > 1:
        doubts = [*best.doubts, *(["qty"] if "qty" not in best.doubts else [])]
        return replace(best, fields=merged, confidence=round(best.confidence * 0.6, 3), doubts=doubts)
    return replace(best, fields=merged)


# Видео ---------------------------------------------------------------------------


def _changed(now: np.ndarray, then: np.ndarray) -> float:
    """Насколько сменилась картинка в том месте панели, где она сменилась сильнее всего, 0..255."""
    return float(cv2.resize(np.abs(now - then).mean(2), (6, 9), interpolation=cv2.INTER_AREA).max())


def video_frames(path: Path, rate: float = 3.0, limit: int = 80) -> Iterable[tuple[np.ndarray, float]]:
    """Кадры записи без повторов. Кадр берётся, когда прокрутка остановилась, либо раз в секунду движения.

    Смотрим только на правую часть экрана: там рюкзак, а слева от него живёт мир игры.
    """
    if not path.is_file():
        raise RuntimeError("Файл с записью не найден.")
    video = cv2.VideoCapture(str(path))
    try:
        if not video.isOpened():
            raise RuntimeError("Не получилось открыть запись. Подходят файлы mp4, mkv, webm и mov.")
        step = max(1, round((video.get(cv2.CAP_PROP_FPS) or 30) / rate))
        total = max(1.0, video.get(cv2.CAP_PROP_FRAME_COUNT))
        number = taken = waiting = 0
        last = before = None
        while taken < limit and video.grab():
            number += 1
            if (number - 1) % step:
                continue
            ok, bgr = video.retrieve()
            if not ok:
                continue
            tiny = cv2.resize(bgr, (160, 90), interpolation=cv2.INTER_AREA)[:, 100:].astype(np.float32)
            fresh = last is None or _changed(tiny, last) > 10
            still = before is not None and _changed(tiny, before) < 6
            before = tiny
            waiting = waiting + 1 if fresh else 0
            if fresh and (still or waiting > rate or last is None):
                last, waiting = tiny, 0
                taken += 1
                yield cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), min(0.99, number / total)
    finally:
        video.release()
