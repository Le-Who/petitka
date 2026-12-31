"""Импорт: снимки, запись экрана и списки превращаются в черновик, черновик после проверки в данные игрока.

Количество на снимке это наблюдение на момент снимка, а не прибавка. Поэтому один и тот же снимок можно
добавить сколько угодно раз, а перекрывающиеся снимки не складываются.
"""

from __future__ import annotations

import csv
import hashlib
import io
import itertools
import json
import logging
import re
import shutil
import tempfile
import threading
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher
from functools import lru_cache, partial
from pathlib import Path
from typing import Any
from weakref import WeakKeyDictionary

from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError

from ..app import App
from ..catalog import Catalog, fold
from ..store import SOURCES, Change, Record, Store, utc_now
from ..web import Download, Router, UserError
from ..words import count
from . import import_review as review

router = Router("imports")
log = logging.getLogger("petitka")

SURE = 0.8
MAX_QTY = 99_999
MAX_PICTURES = 200
MAX_LINES = 3000
MAX_TEXT = 1024 * 1024
SAME_MOMENT = timedelta(minutes=3)  # снимки одной прокрутки: разные числа на них это вопрос, а не расход
STALE_HOURS = 72
LABEL = "Импорт: "
KINDS = ("stock", "collect", "neighbor", "recipe")
DEFAULTS: dict[str, dict] = {"stock": {}, "collect": {"caught": True}, "neighbor": {"home": True}, "recipe": {"known": True}}
TYPED_DOUBTS = {"name", "twins"}  # имя из списка: похоже, но не точно; так называются два предмета
KEY_DOUBTS = {"unsure", "collection", *review.GUESSES}
QTY_DOUBTS = {"qty", "differs", "cut", "unsure", "memory_qty"}
REVIEW_ONLY = {"memory", "memory_qty", "art"}
# Эти поля в игре только растут: поимку, рецепт и доверие нельзя потерять. Меньшее значение похоже на ошибку чтения.
FIELDS = {"stock": (), "collect": ("caught", "donated", "stars"), "neighbor": ("home", "bond", "memo"), "recipe": ("known",)}
GROWING = ("caught", "donated", "stars", "known", "bond")
VIDEO_MARKS = ((4, b"ftyp"), (0, b"\x1aE\xdf\xa3"), (8, b"AVI "))  # mp4 и mov; mkv и webm; avi


def moment(text: str) -> datetime:
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def past(text: str | None) -> str:
    """Время снимка в UTC с точностью до секунды. Будущее время и мусор заменяет текущим."""
    now = datetime.now(UTC)
    try:
        taken = min(moment(text), now) if text else now
    except ValueError:
        taken = now
    return taken.astimezone(UTC).isoformat(timespec="seconds")


# Черновик --------------------------------------------------------------------------------------------


@dataclass
class Picture:
    id: str
    name: str
    file: str
    at: str
    source: str  # screenshot или video
    print: str
    status: str = "waiting"  # waiting, read, failed
    error: str | None = None
    found: int = 0
    note: str = ""  # подсказка распознавателя: что не так со снимком
    sample: dict = field(default_factory=dict)  # исходные наблюдения до объединения с соседними снимками


@dataclass
class Row:
    id: str
    kind: str
    key: str | None
    at: str
    source: str
    confidence: float
    qty: int | None = None
    fields: dict = field(default_factory=dict)
    doubts: list[str] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)
    options: list[int] = field(default_factory=list)  # какие числа предложить одним нажатием
    text: str = ""
    pictures: list[str] = field(default_factory=list)
    look: list[int] = field(default_factory=list)  # крошечная копия вырезки, чтобы узнать ту же ячейку на другом снимке
    checked_at: str | None = None  # когда игрок сам подтвердил строку
    dropped: bool = False
    forced: bool = False
    mark: str = ""  # точный отпечаток вырезки
    edits: list[str] = field(default_factory=list)  # что игрок исправил сам

    @property
    def data(self) -> dict | None:
        """Что запишется в хранилище. None: записывать ещё нечего."""
        if self.key is None:
            return None
        if self.kind == "stock":
            return None if self.qty is None else {"qty": self.qty}
        return {name: value for name, value in self.fields.items() if value is not None} or None

    @property
    def caption(self) -> bool:
        return self.kind == "collect" and self.doubts == ["collection"] and self.data == {"caught": True}


@dataclass
class Draft:
    id: str
    pictures: list[Picture] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)


class Desk:
    """Черновик одной планеты: снимки и строки лежат в папке до сохранения или удаления."""

    def __init__(self, folder: Path, job: str):
        self.folder, self.job = folder, job
        self.lock = threading.RLock()
        self.reading = False
        self.draft = self._load()

    def _load(self) -> Draft:
        path = self.folder / "draft.json"
        if path.is_file():
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
                return Draft(saved["id"], [Picture(**row) for row in saved["pictures"]], [Row(**row) for row in saved["rows"]])
            except (ValueError, KeyError, TypeError):
                log.exception("import draft is unreadable, starting a new one")
        self._wipe()
        return Draft(uuid.uuid4().hex[:8])

    def _wipe(self) -> None:
        for path in self.folder.glob("*"):
            if path.is_file():
                try:
                    path.unlink(missing_ok=True)
                except PermissionError:
                    log.info("%s is still being read, it goes away when reading stops", path.name)

    def save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        temporary = self.folder / "draft.tmp"
        temporary.write_text(json.dumps(asdict(self.draft), ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.folder / "draft.json")

    def clear(self) -> None:
        self.draft = Draft(uuid.uuid4().hex[:8])
        self._wipe()

    def crop_path(self, row_id: str) -> Path:
        return self.folder / f"crop-{row_id}.jpg"

    def row(self, row_id: Any) -> Row:
        found = next((row for row in self.draft.rows if row.id == row_id), None)
        if found is None:
            raise UserError("Этой строки уже нет в черновике.")
        return found

    def next_picture(self) -> Picture | None:
        """Следующий снимок в очереди. Когда очередь пуста, чтение считается законченным."""
        with self.lock:
            found = next((picture for picture in self.draft.pictures if picture.status == "waiting"), None)
            self.reading = found is not None
            return found


class DemoDesk(Desk):
    """Черновик примера. Как и сам пример, исчезает вместе с приложением."""

    def __init__(self, shelf: Path) -> None:
        shelf.mkdir(parents=True, exist_ok=True)
        self.home = tempfile.TemporaryDirectory(dir=shelf, ignore_cleanup_errors=True)
        super().__init__(Path(self.home.name), "import-demo")


_desks: WeakKeyDictionary[Store, Desk] = WeakKeyDictionary()
_desks_lock = threading.Lock()


def desk_of(app: App) -> Desk:
    """У примера планеты свой черновик, он не смешивается с черновиком игрока."""
    with _desks_lock:
        if app.store not in _desks:
            _desks[app.store] = DemoDesk(app.example) if app.is_demo else Desk(app.folder / "inbox", "import")
        return _desks[app.store]


def pending(app: App) -> int:
    """Сколько строк ждёт решения игрока. Число для метки в меню."""
    draft = desk_of(app).draft
    return sum(not row.dropped for row in draft.rows)


# Добавление снимков --------------------------------------------------------------------------------------


def print_of(image: Image.Image) -> str:
    return hashlib.sha1(f"{image.size}".encode() + image.convert("RGB").tobytes()).hexdigest()


def first_seen(app: App, mark: str, at: str) -> str:
    """Уже импортированный снимок остаётся наблюдением того времени, когда его добавили впервые."""
    known = app.store.get("import", mark)
    return min(known.data["at"], at, key=moment) if known else at


def add_picture(app: App, name: str, at: str, source: str, mark: str, keep: Callable[[Path], None], suffix: str) -> str:
    """Кладёт файл в папку черновика и ставит в очередь. keep сохраняет содержимое по указанному пути."""
    desk = desk_of(app)
    with desk.lock:
        if any(picture.print == mark for picture in desk.draft.pictures):
            return "same"
        if len(desk.draft.pictures) >= MAX_PICTURES:
            raise UserError(f"В черновике уже {MAX_PICTURES} снимков. Сохраните их, потом добавьте остальные.")
        desk.folder.mkdir(parents=True, exist_ok=True)
        key = uuid.uuid4().hex[:10]
        keep(desk.folder / (key + suffix))
        desk.draft.pictures.append(Picture(key, name[:80], key + suffix, at, source, mark))
        desk.save()
    app.events.publish("import")
    start_reading(app, desk)
    return "added"


def receive(app: App, image: Image.Image, meta: dict) -> None:
    """Снимок по горячей клавише. Время снимка точное, поэтому прежние импорты той же картинки его не меняют."""
    picture = image.convert("RGB")
    add_picture(
        app,
        "Снимок игры",
        past(meta.get("at")),
        "screenshot",
        print_of(picture),
        lambda path: picture.save(path, "PNG", compress_level=1),
        ".png",
    )


def is_video(path: Path) -> bool:
    with path.open("rb") as file:
        head = file.read(16)
    return any(head[start : start + len(mark)] == mark for start, mark in VIDEO_MARKS)


def video_suffix(name: str) -> str:
    suffix = Path(name).suffix.casefold()
    return suffix if suffix in (".mp4", ".mkv", ".webm", ".mov", ".avi") else ".mp4"


def file_print(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha1").hexdigest()


@router.upload("/file")
def take_file(app: App, path: Path, query: dict) -> dict:
    """Любой файл игрока: снимок, запись экрана или список. Вид определяется по содержимому."""
    if query.get("draft") and query["draft"] != desk_of(app).draft.id:
        raise UserError("Черновик сменился. Остановил загрузку серии.")
    name = query.get("name") or "Снимок"
    if name.casefold().endswith((".csv", ".txt")):
        if path.stat().st_size > MAX_TEXT:
            raise UserError(f"«{name}» слишком большой для списка предметов.")
        return take_text(app, decode(path.read_bytes()), "import")
    at, copy = past(query.get("at")), partial(shutil.copyfile, path)
    if is_video(path):
        mark = file_print(path)
        return {"status": add_picture(app, name, first_seen(app, mark, at), "video", mark, copy, video_suffix(name))}
    try:
        with Image.open(path) as image:
            if getattr(image, "n_frames", 1) > 1 and image.format == "GIF":
                mark = file_print(path)
                return {"status": add_picture(app, name, first_seen(app, mark, at), "video", mark, copy, ".gif")}
            mark = print_of(image)
    except UnidentifiedImageError:
        raise UserError(f"«{name}» не похоже на картинку, запись экрана или список.") from None
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise UserError(f"«{name}» не открывается. Возможно, файл повреждён или слишком большой.") from None
    return {"status": add_picture(app, name, first_seen(app, mark, at), "screenshot", mark, copy, ".png")}


# Чтение ---------------------------------------------------------------------------------------------------

REST = 120.0  # через столько секунд без снимков распознаватель отпускает модель и картинки, около 65 МБ

_readers: WeakKeyDictionary[App, tuple[Catalog, Any]] = WeakKeyDictionary()
_reader_lock = threading.RLock()
_resting: WeakKeyDictionary[App, threading.Timer] = WeakKeyDictionary()


def make_reader(app: App) -> Any:
    from ..vision import Reader  # нейросеть грузится долго, поэтому только перед первым чтением

    return Reader(app.catalog, app.icons)


def reader_of(app: App) -> Any:
    """Один распознаватель на приложение. После обновления справочника создаётся заново."""
    with _reader_lock:
        catalog, reader = _readers.get(app, (None, None))
        if catalog is not app.catalog:
            if reader:
                reader.close()
            reader = make_reader(app)
            _readers[app] = (app.catalog, reader)
        return reader


def rest_reader(app: App, after: float | None) -> None:
    """Назначает распознавателю отдых. None: снимки снова пошли, отдых отменяется."""
    if waiting := _resting.pop(app, None):
        waiting.cancel()
    if after is not None:
        _resting[app] = timer = threading.Timer(after, lambda: reader_of(app).close())
        timer.daemon = True
        timer.start()


def start_reading(app: App, desk: Desk) -> None:
    with desk.lock:
        if desk.reading or desk.next_picture() is None:
            return
    # Прошлая задача уже отдала очередь, но её поток может ещё дописывать своё состояние.
    while app.jobs.state.get(desk.job, {}).get("running"):
        time.sleep(0.002)
    # При переключении на пример во время чтения подсказки остаются у исходной планеты.
    app.jobs.start(desk.job, "Чтение снимков", partial(read_queue, app, desk, app.store))


def read_queue(app: App, desk: Desk, store: Store, progress: Callable[[str, float], None]) -> dict:
    done = 0
    rest_reader(app, None)
    try:
        while picture := desk.next_picture():
            waiting = sum(row.status == "waiting" for row in desk.draft.pictures)
            total = done + waiting
            title = f"Снимок {done + 1} из {total}" if total > 1 else "Читаю снимок"

            def step(text: str, part: float, title: str = title, done: int = done, total: int = total) -> None:
                progress(f"{title}. {text}" if text else title, (done + part) / total)

            step("", 0.0)
            read_picture(app, desk, store, picture, step)
            done += 1
            app.events.publish("import")
    except BaseException:
        desk.reading = False
        raise
    finally:
        rest_reader(app, REST)
    return {"pictures": done}


def read_picture(app: App, desk: Desk, store: Store, picture: Picture, step: Callable[[str, float], None]) -> None:
    draft, path = desk.draft, desk.folder / picture.file
    error, note, rows, sample = None, "", [], {}
    try:
        with _reader_lock:
            if picture.source == "video":
                frames, sightings = reader_of(app).read_video(path, None, step)
                images = video_images(path, {sighting.frame for sighting in sightings if sighting.doubts})
            else:
                with Image.open(path) as file:
                    image = ImageOps.exif_transpose(file).convert("RGB")
                frames, sightings = reader_of(app).read([image], None, step)
                images = {0: image}
        note = common_note(frames)
        rows = [row_from(app.catalog, picture, sighting, images.get(sighting.frame)) for sighting in sightings]
        marks = Counter(row.mark for row, _crop in rows)
        for (row, _crop), sighting in zip(rows, sightings, strict=True):
            if marks[row.mark] > 1:
                row.mark = ""  # одна вырезка соответствует разным строкам, учиться по ней нельзя
            review.suggest(store, app.catalog, row)
            if picture.source == "screenshot":
                box = [round(100 * n / d, 3) for n, d in zip(sighting.box, image.size * 2, strict=True)] if sighting.box else []
                sample[row.id] = {"kind": row.kind, "key": row.key, "data": row.data, "box": box}
    except UserError as reason:
        error = str(reason)
    except Exception:
        log.exception("reading %s", picture.name)
        error = "Запись не читается. Подходят mp4, mkv, webm и mov." if picture.source == "video" else "Этот снимок не читается."
    with desk.lock:
        if desk.draft is not draft:  # черновик удалили, пока шло чтение
            path.unlink(missing_ok=True)
            return
        if error:
            rows, sample = [], {}
        picture.status, picture.error, picture.found, picture.note = "failed" if error else "read", error, len(rows), note
        picture.sample = sample
        for row, crop in rows:
            if crop:
                crop.save(desk.crop_path(row.id), "JPEG", quality=88)
            combine(draft, row)
        desk.save()


def video_images(path: Path, numbers: set[int]) -> dict[int, Image.Image]:
    """Кадры записи, из которых нужны вырезки для проверки."""
    from ..vision.reader import video_frames

    if not numbers:
        return {}
    frames = itertools.islice(video_frames(path), max(numbers) + 1)
    return {number: Image.fromarray(rgb) for number, (rgb, _share) in enumerate(frames) if number in numbers}


def common_note(frames: list) -> str:
    """Подсказка, верная для большинства кадров: в записи отдельные кадры всегда мелькают."""
    notes = Counter(getattr(frame, "note", "") for frame in frames)
    note, times = notes.most_common(1)[0] if notes else ("", 0)
    return note if times * 2 > len(frames) else ""


def cut_out(image: Image.Image, box: tuple[int, int, int, int]) -> Image.Image | None:
    """Вырезка с небольшими полями, чтобы было видно край ячейки. None: рамка вне снимка."""
    x, y, w, h = box
    pad = max(4, round(0.08 * max(w, h)))
    left, top, right, bottom = max(0, x - pad), max(0, y - pad), min(image.width, x + w + pad), min(image.height, y + h + pad)
    if left >= right or top >= bottom:
        return None
    crop = image.crop((left, top, right, bottom)).convert("RGB")
    crop.thumbnail((320, 320))
    return crop


def row_from(catalog: Catalog, picture: Picture, sighting: Any, image: Image.Image | None) -> tuple[Row, Image.Image | None]:
    crop = cut_out(image, sighting.box) if image and sighting.box else None
    row = Row(
        uuid.uuid4().hex[:10],
        sighting.kind,
        valid_key(catalog, sighting.kind, sighting.key),
        picture.at,
        picture.source,
        round(float(sighting.confidence), 3),
        sighting.qty,
        doubts=list(sighting.doubts),
        text=sighting.text,
        fields={name: value for name, value in sighting.fields.items() if name in FIELDS[sighting.kind]},
        candidates=[{"key": option["key"], "score": option["score"]} for option in sighting.candidates],
        pictures=[picture.id],
        look=list(crop.resize((8, 8)).tobytes()) if crop else [],
        mark=print_of(crop) if crop else "",
    )
    note_doubts(row)
    return row, crop


def valid_key(catalog: Catalog, kind: str, key: Any) -> str | None:
    known = catalog.neighbors if kind == "neighbor" else catalog.items
    return key if key in known else None


def note_doubts(row: Row) -> None:
    """Чего не хватает для записи, то и требует проверки."""
    if row.key is None and not KEY_DOUBTS & set(row.doubts):
        row.doubts.append("icon")
    if row.kind == "stock" and row.qty is None and "qty" not in row.doubts:
        row.doubts.append("qty")
    if row.confidence < SURE and not row.doubts:
        row.doubts.append("unsure")
    row.doubts = list(dict.fromkeys(row.doubts))


# Объединение -------------------------------------------------------------------------------------------------


def alike(left: list[int], right: list[int]) -> bool:
    return bool(left) and len(left) == len(right) and sum(abs(a - b) for a, b in zip(left, right, strict=True)) < 7 * len(left)


def combine(draft: Draft, new: Row) -> None:
    """Добавляет строку. Тот же предмет с другого снимка уточняет прежнюю строку, а не прибавляется к ней."""
    for index, old in enumerate(draft.rows):
        if old.kind != new.kind:
            continue
        if old.mark and new.mark == old.mark and (old.checked_at or old.dropped):
            old.pictures = list(dict.fromkeys(old.pictures + new.pictures))
            return
        if new.key is None:
            if old.look and alike(old.look, new.look) and (old.key is None or old.checked_at or old.dropped):
                old.pictures += new.pictures
                return
        elif old.key == new.key and not TYPED_DOUBTS.intersection(new.doubts):
            if REVIEW_ONLY.intersection(old.doubts) != REVIEW_ONLY.intersection(new.doubts):
                continue  # подсказка не должна подменить проверенную строку
            draft.rows[index] = settle(old, new)
            return
    draft.rows.append(new)


def settle(old: Row, new: Row) -> Row:
    """Выбирает из двух наблюдений одного предмета. Уверенное важнее сомнительного, свежее важнее старого."""
    first, last = (old, new) if moment(old.at) <= moment(new.at) else (new, old)
    pictures = list(dict.fromkeys(old.pictures + new.pictures))
    together = moment(last.at) - moment(first.at) <= SAME_MOMENT
    known_dispute = "differs" in old.doubts and new.qty in old.options and together
    if old.dropped or known_dispute or (old.checked_at and moment(new.at) <= moment(old.checked_at)):
        winner = old
    elif agree(old, new):
        winner = min((last, first), key=lambda row: (bool(row.doubts), not row.checked_at))
        winner.at = last.at if not last.doubts else winner.at
        winner.confidence = max(old.confidence, new.confidence)
        winner.fields = {**first.fields, **last.fields}
    elif bool(old.doubts) != bool(new.doubts) and "differs" not in old.doubts:
        winner = new if old.doubts else old
    elif old.kind == "stock" and None in (old.qty, new.qty):  # оба сомнительны, но у одного число хотя бы есть
        winner = old if new.qty is None else new
    elif not together and not last.doubts:
        winner = last
    else:
        winner = last
        winner.options = sorted({*old.options, *new.options, *(row.qty for row in (old, new) if row.qty is not None)})
        winner.doubts = list(dict.fromkeys([*winner.doubts, "differs"]))
        winner.checked_at = None
    winner.pictures = pictures
    return winner


def agree(old: Row, new: Row) -> bool:
    if old.kind == "stock":
        return old.qty == new.qty
    return all(new.fields.get(name) in (None, value) for name, value in old.fields.items() if value is not None)


# Проверка и сохранение -------------------------------------------------------------------------------------------


def verdicts(app: App, draft: Draft) -> dict[str, str]:
    """Что будет с каждой строкой черновика при сохранении."""
    writers = app.store.writers() if draft.rows else {}
    return {row.id: verdict(row, app.store.get(row.kind, row.key) if row.key else None, writers) for row in draft.rows}


def outlived(row: Row, record: Record, writers: dict[tuple[str, str], str]) -> bool:
    """Запись знает больше снимка. Снимок того же времени уже записан, а число с тех пор исправили или потратили.

    Действие оставляет запасу прежнее время наблюдения, поэтому его видно только по журналу изменений.
    """
    seen, shot = moment(record.observed_at), moment(row.at)
    if seen > shot or seen == shot and any(record.data.get(name) not in (None, value) for name, value in row.data.items()):
        return True
    return moment(record.updated_at) > shot and writers.get((record.kind, record.key), "action") == "action"


def verdict(row: Row, record: Record | None, writers: dict[tuple[str, str], str]) -> str:
    """dropped, doubt, same, newer, less, change или new."""
    data = row.data
    if row.dropped:
        return "dropped"
    if REVIEW_ONLY.intersection(row.doubts):
        return "doubt"
    same = record is not None and data is not None and {**record.data, **data} == record.data
    if same and "differs" not in row.doubts:
        return "same"
    if row.doubts or data is None:
        return "doubt"
    if record is None:
        return "new"
    if not row.forced:
        if outlived(row, record, writers):
            return "newer"
        if any(name in GROWING and (record.data.get(name) or 0) > value for name, value in data.items()):
            return "less"
    return "change"


def row_view(app: App, row: Row, state: str) -> dict:
    catalog, record = app.catalog, app.store.get(row.kind, row.key) if row.key else None
    brief = catalog.neighbor_brief if row.kind == "neighbor" else catalog.brief
    return {
        "id": row.id,
        "kind": row.kind,
        "item": brief(row.key) if row.key else None,
        "qty": row.qty,
        "fields": row.fields,
        "state": state,
        "doubts": row.doubts,
        "caption": row.caption,
        "options": row.options,
        "text": row.text,
        "at": row.at,
        "source": SOURCES[row.source],
        "confidence": row.confidence,
        "crop": bool(row.look),
        "checked": bool(row.checked_at),
        "candidates": [
            {"key": option["key"], "item": brief(option["key"])}
            for option in row.candidates[:6]
            if option["key"] != row.key and valid_key(catalog, row.kind, option["key"])
        ],
        "was": record.data if record else None,
        "was_at": record.updated_at if record else None,
    }


@router.get("/draft")
def draft_view(app: App, query: dict) -> dict:
    desk = desk_of(app)
    start_reading(app, desk)  # после перезапуска приложения очередь продолжается сама
    with desk.lock:
        states = verdicts(app, desk.draft)
        rows = [row_view(app, row, states[row.id]) for row in desk.draft.rows]
        pictures = [
            {name: value for name, value in vars(picture).items() if name not in ("print", "file", "sample")}
            for picture in desk.draft.pictures
        ]
        return {
            "id": desk.draft.id,
            "job": desk.job,
            "reading": desk.reading,
            "rows": rows,
            "pictures": pictures,
            "comparisons": review.comparisons(app.store, app.catalog, desk.draft),
            "remembered": len(app.store.all(review.MEMORY)),
            "limit": MAX_PICTURES,
        }


@router.post("/forget")
def forget(app: App, body: dict) -> dict:
    """Стирает подсказки для будущих импортов, текущие строки остаются как есть."""
    with app.store.change("Забыть исправления распознавания") as change:
        for key in app.store.all(review.MEMORY):
            change.delete(review.MEMORY, key)
    app.events.publish("import")
    return {"change_id": change.id if change.steps else None}


@router.get("/people")
def people(app: App, query: dict) -> dict:
    found = [app.catalog.neighbor_brief(key) for key, person in app.catalog.neighbors.items() if person["role"] == "neighbor"]
    return {"people": sorted(found, key=lambda person: person["ru"])}


@router.get("/reader")
def reader_state(app: App, query: dict) -> dict:
    """Для коллекции без подписей достаточно скачать только картинки существ."""
    from ..vision import names_needed

    names = names_needed(app.catalog)
    missing = len(app.icons.missing(names))
    creatures = creature_icons(app.catalog)
    return {
        "missing": missing if missing > 0.02 * len(names) else 0,
        "total": len(names),
        "creatures": len(app.icons.missing(creatures)),
        "creatures_total": len(creatures),
    }


def creature_icons(catalog: Catalog) -> list[str]:
    return list(dict.fromkeys(item["icon"] for item in catalog.items.values() if item["kind"] == "critter" and item.get("icon")))


@router.post("/creatures")
def load_creatures(app: App, body: dict) -> dict:
    names = creature_icons(app.catalog)

    def work(progress):
        result = app.icons.warm(names, lambda done, total: progress(f"{done} из {total}", done / max(1, total)))
        if result["failed"] and not result["saved"]:
            raise UserError("Картинки не скачались. Без сети можно загрузить снимок с подписями или ввести названия списком.")
        return result

    return app.jobs.start("icons", "Картинки существ", work)


@router.get("/preview")
def preview(app: App, query: dict) -> Download:
    desk = desk_of(app)
    with desk.lock:
        shot = next((p for p in desk.draft.pictures if p.id == query.get("id") and p.source == "screenshot"), None)
        if not shot or shot.status != "read":
            raise UserError("Этого снимка уже нет в черновике.")
        with Image.open(desk.folder / shot.file) as file:
            image = ImageOps.exif_transpose(file).convert("RGB")
            image.thumbnail((1280, 800))
        data = io.BytesIO()
        image.save(data, "JPEG", quality=85)
        return Download("preview.jpg", data.getvalue(), "image/jpeg")


@router.get("/crop")
def crop(app: App, query: dict) -> Download:
    desk = desk_of(app)
    path = desk.crop_path(desk.row(query.get("id")).id)
    if not path.is_file():
        raise UserError("Вырезки уже нет.")
    return Download("crop.jpg", path.read_bytes(), "image/jpeg")


@router.post("/row")
def edit_row(app: App, body: dict) -> dict:
    """Правка строки. Поля: key, qty, kind, fields, ok (всё верно), dropped, forced (записать поверх более свежего)."""
    desk = desk_of(app)
    with desk.lock:
        row = desk.row(body.get("id"))
        if "kind" in body:
            change_kind(app.catalog, row, str(body["kind"]))
        if "key" in body:
            corrected = body["key"] != row.key or bool(review.GUESSES.intersection(row.doubts))
            change_key(app.catalog, row, body["key"])
            if corrected and "key" not in row.edits:
                row.edits.append("key")
        if "qty" in body:
            corrected = body["qty"] != row.qty and "differs" not in row.doubts
            change_qty(row, body["qty"])
            if corrected and "qty" not in row.edits:
                row.edits.append("qty")
        if "fields" in body:
            change_fields(row, body["fields"])
        if body.get("ok"):
            if row.data is None:
                raise UserError("Сначала выберите предмет и число.")
            if TYPED_DOUBTS.intersection(row.doubts) and "key" not in row.edits:
                row.edits.append("key")
            row.doubts = []
        if row.key and ("key" in body or body.get("ok")):
            absorb_twin(desk.draft, row)
        if "dropped" in body:
            row.dropped = bool(body["dropped"])
        if "forced" in body:
            row.forced = bool(body["forced"])
        if {"ok", "key", "qty", "kind", "fields"} & set(body):
            row.checked_at = utc_now() if not row.doubts and row.data else None
        desk.save()
    app.events.publish("import")
    return {}


@router.post("/confirm-captions")
def confirm_captions(app: App, body: dict) -> dict:
    """Подтвердить в черновике только точные подписи, которые видел игрок."""
    desk = desk_of(app)
    with desk.lock:
        states = verdicts(app, desk.draft)
        rows = [row for row in desk.draft.rows if states[row.id] == "doubt"]
        if desk.reading or not rows or not all(row.caption for row in rows) or body.get("ids") != [row.id for row in rows]:
            raise UserError("Список изменился. Проверьте названия ещё раз.")
        now = utc_now()
        for row in rows:
            row.doubts, row.checked_at = [], now
        desk.save()
    app.events.publish("import")
    return {}


def change_kind(catalog: Catalog, row: Row, kind: str) -> None:
    if kind not in KINDS:
        raise UserError("Такого вида записи нет.")
    row.kind, row.fields, row.options, row.doubts = kind, dict(DEFAULTS[kind]), [], []
    row.edits = []
    row.key = valid_key(catalog, kind, row.key)
    row.confidence = max(row.confidence, SURE)
    note_doubts(row)


def change_key(catalog: Catalog, row: Row, key: Any) -> None:
    if valid_key(catalog, row.kind, key) is None:
        raise UserError("Такого предмета нет в справочнике.")
    row.key, row.doubts = key, [code for code in row.doubts if code not in KEY_DOUBTS]


def absorb_twin(draft: Draft, row: Row) -> None:
    """После выбора предмета в черновике могла оказаться вторая такая строка. Остаётся одна, спор о числе решает игрок."""
    twin = next((other for other in draft.rows if other is not row and (other.kind, other.key) == (row.kind, row.key)), None)
    if twin is None:
        return
    draft.rows.remove(twin)
    row.pictures = list(dict.fromkeys(row.pictures + twin.pictures))
    if row.kind == "stock" and not twin.dropped and twin.qty != row.qty:
        row.options = sorted({qty for qty in (twin.qty, row.qty, *twin.options, *row.options) if qty is not None})
        row.doubts = [*row.doubts, "differs"]


def change_qty(row: Row, qty: Any) -> None:
    if not isinstance(qty, int) or isinstance(qty, bool) or not 0 <= qty <= MAX_QTY:
        raise UserError("Количество должно быть от 0 до 99 999.")
    row.qty, row.doubts = qty, [code for code in row.doubts if code not in QTY_DOUBTS]


def change_fields(row: Row, fields: Any) -> None:
    checks = {"bond": lambda v: v is None or v in range(1, 9), "stars": lambda v: v is None or v in range(1, 4)}
    for name, value in dict(fields).items():
        if name not in FIELDS[row.kind] or not checks.get(name, lambda v: v is None or isinstance(v, bool))(value):
            raise UserError("Такое значение записать нельзя.")
        row.fields[name] = value
    row.doubts = [code for code in row.doubts if code not in QTY_DOUBTS]


@router.post("/apply")
def apply(app: App, body: dict) -> dict:
    """Записывает проверенное одним изменением. Сомнительное и устаревшее остаётся как было, о нём сообщает ответ."""
    desk = desk_of(app)
    with desk.lock:
        if desk.reading:
            raise UserError("Снимки ещё читаются. Подождите немного.")
        states = verdicts(app, desk.draft)
        counted = Counter(states.values())
        ready = [row for row in desk.draft.rows if states[row.id] in ("new", "change")]
        seen_again = [row for row in desk.draft.rows if states[row.id] == "same" and not row.doubts]
        left = {"doubt": counted["doubt"], "held": counted["newer"] + counted["less"]}
        if not ready and not seen_again and any(left.values()):
            raise UserError("Пока записывать нечего. Проверьте строки выше или удалите черновик.")
        with app.store.change(LABEL + summary(ready), main_source(desk.draft)) as change:
            written = [row for row in ready + seen_again if write(app, change, row)]
            review.remember(change, ready + seen_again)
            if written:
                review.remember_screens(change, desk.draft, ready + seen_again)
                for picture in desk.draft.pictures:
                    if app.store.get("import", picture.print) is None:
                        change.put("import", picture.print, {"at": picture.at}, observed_at=picture.at, source=picture.source)
        desk.clear()
    app.events.publish("import")
    return {"change_id": change.id if change.steps else None, "saved": len(ready), "same": counted["same"], "left": left}


def summary(rows: list[Row]) -> str:
    names = {
        "stock": ("предмет", "предмета", "предметов"),
        "collect": ("запись коллекции", "записи коллекции", "записей коллекции"),
        "neighbor": ("сосед", "соседа", "соседей"),
        "recipe": ("рецепт", "рецепта", "рецептов"),
    }
    counts = Counter(row.kind for row in rows)
    return ", ".join(count(counts[kind], *names[kind]) for kind in KINDS if counts[kind]) or "всё уже записано, обновлено время"


def main_source(draft: Draft) -> str:
    return Counter(row.source for row in draft.rows).most_common(1)[0][0] if draft.rows else "import"


def write(app: App, change: Change, row: Row) -> bool:
    record = app.store.get(row.kind, row.key)
    data = {**(record.data if record else {}), **row.data}
    confidence = 1.0 if row.checked_at else row.confidence
    # Повторное наблюдение того же значения пишется, только если оно свежее.
    if record and data == record.data and moment(row.at) <= moment(record.observed_at):
        return False
    change.put(row.kind, row.key, data, observed_at=row.at, source=row.source, confidence=confidence)
    return True


@router.post("/discard")
def discard(app: App, body: dict) -> dict:
    desk = desk_of(app)
    with desk.lock:
        desk.clear()
    app.events.publish("import")
    return {}


@router.post("/reread")
def reread(app: App, body: dict) -> dict:
    """Читает снимки черновика заново, например когда скачались иконки. Проверенное вручную остаётся."""
    desk = desk_of(app)
    with desk.lock:
        if desk.reading:
            raise UserError("Снимки уже читаются.")
        desk.draft.rows = [row for row in desk.draft.rows if row.checked_at or row.dropped or not row.pictures]
        for picture in desk.draft.pictures:
            picture.status, picture.error, picture.found, picture.note = "waiting", None, 0, ""
            picture.sample = {}
        desk.save()
    app.events.publish("import")
    start_reading(app, desk)
    return {}


# Списки текстом ------------------------------------------------------------------------------------------------------

ENDINGS = (
    "ами",
    "ями",
    "ого",
    "его",
    "ому",
    "ему",
    "ыми",
    "ими",
    "ов",
    "ев",
    "ей",
    "ой",
    "ый",
    "ий",
    "ая",
    "яя",
    "ое",
    "ее",
    "ые",
    "ие",
    "ых",
    "их",
    "ом",
    "ем",
    "ам",
    "ям",
    "ах",
    "ях",
    "ую",
    "юю",
    "а",
    "я",
    "о",
    "е",
    "ы",
    "и",
    "у",
    "ю",
    "ь",
    "й",
)
NUMBER = r"(?P<qty>\d{1,9})"
UNIT = r"(?:(?:шт(?:ук[аи]?)?|pcs?)\.?)"
THOUSANDS = re.compile(r"(?<=\d)[ \u00a0\u202f](?=\d{3}(?!\d))")
MARKER = re.compile(r"^\s*(?:\d{1,4}[.)]|[-–—*•·])\s+(?=\S)")  # «1. яблоко 5», «- яблоко 5»: номер строки это не число
TAIL = re.compile(rf"^(?P<name>.*\D)[\s\-–—:=xх×]*?\s*[xх×(]?{NUMBER}\s*{UNIT}?\s*[.!)]?$", re.IGNORECASE)
HEAD = re.compile(rf"^[xх×]?{NUMBER}\s*(?:[xх×]\s+|{UNIT}\s+)?(?P<name>[^\d\s].*)$", re.IGNORECASE)
HEADER = {"название", "предмет", "имя", "name", "item", "количество", "кол во", "число", "qty", "quantity", "count"}
OFTEN = {"crop": 0, "forage": 0, "critter": 0, "item": 0, "recipe": 1, "currency": 2, "furniture": 3, "clothing": 3}


def stem(word: str) -> str:
    """Грубая основа слова, чтобы «помидора», «яблок» и «огурцов» находили свои предметы."""
    if word.isascii():
        return word.removesuffix("s").removesuffix("e")
    root = next((word.removesuffix(end) for end in ENDINGS if word.endswith(end) and len(word) - len(end) >= 3), word)
    return root[:-2] + root[-1] if len(root) >= 5 and root[-2] in "ео" else root


class Names:
    """Поиск предмета по тому, как его написал игрок: падеж, число, раскладка языка, опечатка."""

    def __init__(self, catalog: Catalog, creatures: bool = False):
        self.catalog = catalog
        self.creatures = creatures
        self.named: dict[str, list[str]] = defaultdict(list)
        self.stems: dict[str, list[str]] = defaultdict(list)
        self.pairs: list[tuple[str, set[str], str]] = []
        for key, item in catalog.items.items():
            if creatures and item["kind"] != "critter":
                continue
            for name in {fold(item["ru"]), fold(item["en"])}:
                self.named[name].append(key)
                self.stems[self._root(name)].append(key)
                self.pairs.append((name, self._grams(name), key))

    @staticmethod
    def _root(name: str) -> str:
        return " ".join(stem(word) for word in name.split())

    @staticmethod
    def _grams(name: str) -> set[str]:
        return {f" {name} "[at : at + 2] for at in range(len(name) + 1)}

    def namesakes(self, text: str) -> list[str]:
        """Все предметы с таким именем, сначала самый нужный. «Бамбук» это и растение, и материал из него."""
        name = fold(text)
        found = dict.fromkeys(self.named.get(name) or self.stems.get(self._root(name), ()))
        often = {key: OFTEN[self.catalog.items[key]["kind"]] for key in found}
        top = [key for key in found if often[key] == min(often.values())]
        return sorted(top, key=lambda key: -len(self.catalog.used_in.get(key, ())))

    def exact(self, text: str) -> str | None:
        """Предмет без сомнений: точное имя или то же имя в другом падеже."""
        found = self.namesakes(text)
        return found[0] if len(found) == 1 else None

    def similar(self, text: str, limit: int = 6) -> list[dict]:
        wanted = fold(text)
        grams = self._grams(wanted)
        rough = sorted(
            ((2 * len(grams & other) / (len(grams) + len(other)), name, key) for name, other, key in self.pairs), reverse=True
        )[:40]
        scores: dict[str, float] = {}
        for _, name, key in rough:
            close = SequenceMatcher(None, wanted, name, autojunk=False).ratio() - 0.02 * OFTEN[self.catalog.items[key]["kind"]]
            scores[key] = max(scores.get(key, 0), close)
        best = sorted(scores.items(), key=lambda pair: -pair[1])[:limit]
        found = {key: round(score, 3) for key, score in best if score >= 0.5}
        for item in self.catalog.search(text, kinds={"critter"} if self.creatures else None, limit=limit):
            found.setdefault(item["id"], 0.5)
        return [{"key": key, "score": score} for key, score in found.items()][:limit]


@lru_cache(maxsize=2)
def names_of(catalog: Catalog, creatures: bool = False) -> Names:
    return Names(catalog, creatures)


def decode(content: bytes) -> str:
    """Текст из Блокнота и Excel: UTF-8, UTF-16 или кодировка русской Windows."""
    if content[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return content.decode("utf-16", errors="replace")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1251", errors="replace")


def split_qty(part: str) -> tuple[str, int | None]:
    """«5 яблок», «яблоко x5», «яблоко: 5 шт» → имя и число."""
    if found := TAIL.match(part) or HEAD.match(part):
        name = re.sub(r"(?:\s+[xх]|×)$", "", found["name"].strip(" \t-–—:=|("), flags=re.IGNORECASE)
        return name.strip(), int(found["qty"])
    return part, None


def cells(line: str) -> list[str]:
    """Ячейки строки: разделитель запятая, точка с запятой или табуляция."""
    line = THOUSANDS.sub("", MARKER.sub("", line))
    if line.count('"') % 2:
        line = line.replace('"', "")
    try:
        found = next(csv.reader(io.StringIO(re.sub(r"[;\t]", ",", line)), skipinitialspace=True), [])
    except csv.Error:  # не строка списка, а кусок чужого файла
        return []
    return [cell.strip() for cell in found if cell.strip()]


def split_list(text: str, names: Names) -> list[tuple[str, int | None]]:
    """Разбирает список игрока на пары «имя, число»."""
    out: list[tuple[str, int | None]] = []
    for line in text.splitlines():
        parts = cells(line)
        if parts and fold(parts[0]) in HEADER:
            continue
        first = None  # число стоит в строке раньше имени: «5;Яблоко»
        for number, part in enumerate(parts):
            if part.isdecimal():
                qty = int(part[:9])
                if number == 0 and len(parts) > 1:
                    first = qty
                elif out and out[-1][1] is None:
                    out[-1] = (out[-1][0], qty)
            elif out and out[-1][1] is None and names.exact(whole := split_qty(f"{out[-1][0]}, {part}")[0]):
                out[-1] = (whole, split_qty(part)[1])
            else:
                out += [(piece, None) if names.exact(piece) else split_qty(piece) for piece in pieces(part, names)]
                if first is not None and out[-1][1] is None:
                    out[-1] = (out[-1][0], first)
                first = None
    return out


def pieces(part: str, names: Names) -> list[str]:
    """Делит «яблоко 5 рис 14» и «5 яблок и 3 помидора», если это не одно название."""
    if names.creatures and not names.exact(part):
        pieces = re.split(r"\s+(?:и|and)\s+", part, flags=re.IGNORECASE)
        if all(names.exact(name) for name in pieces):
            return pieces
    if len(re.findall(r"\d+", part)) < 2 or names.exact(part) or names.exact(split_qty(part)[0]):
        return [part]
    gap = r"\s+(?:и\s+)?(?=\d)" if part[0].isdigit() else r"(?<=\d)\s+(?:и\s+)?(?=[^\W\d])(?!шт|pcs)|(?<=\d)\s+шт\.?\s+(?:и\s+)?"
    return re.split(gap, part)


def text_row(names: Names, name: str, qty: int | None, at: str, source: str) -> Row:
    """Строка из списка. Похожее, но не точное имя остаётся догадкой до проверки."""
    found = names.namesakes(name)
    row = Row(
        uuid.uuid4().hex[:10],
        "collect" if names.creatures else "stock",
        found[0] if found else None,
        at,
        source,
        1.0,
        qty if not names.creatures and (qty is None or qty <= MAX_QTY) else None,
        fields={"caught": True} if names.creatures else {},
        text=name[:80],
    )
    if len(found) > 1:
        row.candidates, row.confidence, row.doubts = [{"key": key, "score": 1.0} for key in found[1:]], 0.7, ["twins"]
    elif not found:
        row.candidates = names.similar(name)
        scores = [option["score"] for option in row.candidates] + [0, 0]
        if scores[0] >= 0.8 and scores[0] - scores[1] >= 0.08:
            row.key = row.candidates[0]["key"]
        row.confidence = min(0.7, scores[0])
        row.doubts = ["name"]
    note_doubts(row)
    return row


def take_text(app: App, text: str, source: str, *, creatures: bool = False) -> dict:
    names, at = names_of(app.catalog, creatures), utc_now()
    found = split_list(text, names)
    if not found:
        raise UserError("В списке не нашлось ни одного предмета. Напишите, например: яблоко 5, рис 14.")
    if len(found) > MAX_LINES:
        raise UserError(f"Слишком длинный список. Предел: {MAX_LINES} строк.")
    if len(found) > 30 and sum(bool(names.namesakes(name)) for name, _ in found) * 5 < len(found):
        raise UserError("Это не похоже на список предметов: почти все названия незнакомы.")
    desk = desk_of(app)
    with desk.lock:
        for name, qty in found:
            row = text_row(names, name, qty, at, source)
            review.suggest(app.store, app.catalog, row)
            combine(desk.draft, row)
        desk.save()
    app.events.publish("import")
    return {"status": "list", "rows": len(found)}


@router.post("/text")
def from_text(app: App, body: dict) -> dict:
    if body.get("kind", "stock") not in ("stock", "collect"):
        raise UserError("Выберите сумку или список пойманных существ.")
    return take_text(app, str(body.get("text") or ""), "manual", creatures=body.get("kind") == "collect")


# Что переснять и прошлые импорты -------------------------------------------------------------------------------------------


@router.get("/stale")
def stale(app: App, query: dict) -> dict:
    """Что снять заново. Сначала то, на чём держится план дня."""
    screens = [bag_screen(app), neighbor_screen(app), collection_screen(app)]
    return {"screens": [screen for screen in screens if screen]}


def screen(name: str, title: str, hint: str, items: Sequence[dict] = (), people: Sequence[dict] = ()) -> dict:
    return {"id": name, "title": title, "hint": hint, "items": items[:12], "more": max(0, len(items) - 12), "people": people}


def bag_screen(app: App) -> dict | None:
    day, stock = app.day(), app.store.all("stock")
    if not stock:
        return screen("bag", "Сумка", "Петитка ещё не знает, что у вас лежит. Снимите её целиком, прокручивая список.")
    edge = day.ctx.clock.now - timedelta(hours=STALE_HOURS)
    promised = {claim.item for claim in day.stock.claims}
    needed = Counter(need["id"] for card in day.cards if not card.done for need in card.needs if need.get("id"))
    rows = [(0, -uses, key, "нужно для плана, количество неизвестно") for key, uses in needed.items() if key not in stock]
    for key, record in stock.items():
        old, used = moment(record.observed_at) < edge, key in promised or key in needed
        if record.confidence < SURE:
            rows.append((1, not used, key, "количество примерное"))
        elif old and (used or record.data["qty"] > 0):
            why = "нужно для плана" if used else "давно не проверяли"
            rows.append((2 if used else 3, moment(record.observed_at).timestamp(), key, why))
    if not rows:
        return None
    items = [
        {"item": app.catalog.brief(key), "why": why, "at": stock[key].observed_at if key in stock else None}
        for *_, key, why in sorted(rows)
    ]
    return screen("bag", "Сумка", "Откройте сумку и снимите ячейки с этими предметами.", items)


def neighbor_screen(app: App) -> dict | None:
    people = app.store.all("neighbor")
    if not people:
        return screen("neighbor", "Звёздная бухта", "Соседи ещё не отмечены. Их профили лежат в телефоне, в Звёздной бухте.")
    unknown = [
        key
        for key, record in people.items()
        if record.data.get("home") and record.data.get("bond") is None and key in app.catalog.neighbors
    ]
    if not unknown:
        return None
    return screen(
        "neighbor",
        "Звёздная бухта",
        "Откройте в телефоне профили соседей: их уровень доверия неизвестен.",
        people=[app.catalog.neighbor_brief(key) for key in unknown],
    )


def collection_screen(app: App) -> dict | None:
    if app.store.all("collect"):
        return None
    return screen("collect", "Универсопедия", "Снимите названия существ на русском или английском либо их цветные рисунки.")


@router.get("/history")
def history(app: App, query: dict) -> dict:
    rows = [row for row in app.store.history(300) if row["label"].startswith(LABEL)]
    return {
        "rows": [
            {
                "id": row["id"],
                "at": row["at"],
                "text": row["label"].removeprefix(LABEL),
                "source": SOURCES[row["source"]],
                "undone_at": row["undone_at"],
            }
            for row in rows[:12]
        ]
    }


# Пример ------------------------------------------------------------------------------------------------------------------------

DEMO_SURE = {
    "Яблоко": 5,
    "Слива": 4,
    "Помидор": 7,
    "Рис": 14,
    "Пшеница": 31,
    "Картофель": 9,
    "Клубника": 11,
    "Кукуруза": 6,
    "Бамбук": 8,
    "Кварц": 7,
    "Железная жеода": 5,
    "Белый гриб": 3,
    "Семена помидоров": 8,
    "Щепка": 40,
}
DEMO_DOUBTS = [
    ("Удивительный помидор", 4, "grade", ("Помидор", "Наливной помидор", "Сказочный помидор")),
    ("Мангровый краб", None, "qty", ()),
    ("Манго", 3, "cut", ()),
]


def demo_cell(app: App, key: str, qty: int | None, cut: bool) -> Image.Image:
    """Ячейка рюкзака, нарисованная для примера. Игровых картинок в приложении нет, берётся скачанная иконка."""
    cell = Image.new("RGB", (132, 132), "#e9dfc8")
    draw = ImageDraw.Draw(cell)
    draw.rounded_rectangle((8, 8, 124, 124), 20, fill="#fff8e6", outline="#d8c9a6", width=3)
    icon = app.icons.path(app.catalog.items[key].get("icon") or "")
    if icon and icon.is_file():
        with Image.open(icon) as file:
            art = file.convert("RGBA").resize((88, 88))
        cell.paste(art, (22, 14), art)
    draw.rounded_rectangle((74, 92, 122, 120), 12, fill="#4b3f35")
    draw.text((98, 106), "?" if qty is None else str(qty), fill="#fff8e6", anchor="mm", font_size=20)
    return cell.crop((0, 0, 132, 84)) if cut else cell


def demo(app: App, change: Change) -> None:
    """Черновик после двух снимков рюкзака: большинство строк понятны, три ждут проверки, одна старше записи."""
    desk, now, catalog, names = desk_of(app), app.clock().now, app.catalog, names_of(app.catalog)
    at = (now - timedelta(minutes=50)).isoformat(timespec="seconds")
    with desk.lock:
        desk.clear()
        picture = Picture(uuid.uuid4().hex[:10], "Снимок сумки", "demo.png", at, "screenshot", "demo", "read")
        rows = [(name, qty, None, ()) for name, qty in DEMO_SURE.items()] + DEMO_DOUBTS + [("Тиляпия", 3, None, ())]
        cells = []
        for name, qty, doubt, others in rows:
            if not (keys := names.namesakes(name)):
                continue
            key = keys[0]
            row = Row(
                uuid.uuid4().hex[:10],
                "stock",
                key,
                at,
                "screenshot",
                0.55 if doubt else 0.96,
                qty,
                pictures=[picture.id],
                doubts=[doubt] if doubt else [],
                candidates=[{"key": other, "score": 0.5} for other in map(catalog.by_name, others) if other],
            )
            cells.append(demo_cell(app, key, qty, doubt == "cut"))
            row.look = [0]
            desk.draft.rows.append(row)
        desk.folder.mkdir(parents=True, exist_ok=True)
        sheet = Image.new("RGB", (6 * 132, 132 * (len(cells) // 6 + 1)), "#e9dfc8")
        for number, (row, cell) in enumerate(zip(desk.draft.rows, cells, strict=True)):
            cell.save(desk.crop_path(row.id), "JPEG", quality=88)
            sheet.paste(cell, (number % 6 * 132, number // 6 * 132))
        sheet.save(desk.folder / picture.file)
        picture.found = len(cells)
        desk.draft.pictures.append(picture)
        desk.save()
    if fish := catalog.by_name("Тиляпия"):
        change.put("stock", fish, {"qty": 2}, observed_at=now.isoformat(timespec="seconds"), source="action")
