"""Чтение снимков на нарисованных страницах: простые фигуры вместо иконок игры, крошечный справочник."""

from __future__ import annotations

import math
import sys

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from petitka.catalog import Catalog
from petitka.icons import IconCache
from petitka.vision import Reader, Sighting, names_needed
from petitka.vision.grid import GRADES, find_slots
from petitka.vision.names import Names
from petitka.vision.quantity import parse
from petitka.vision.reader import merge

PAPER, DARK = (229, 224, 202), (78, 64, 50)
SHAPES = {
    "critter.1": ("Белый амур", "Grass Carp"),
    "crop.2": ("Помидор", "Tomato"),
    "forage.3": ("Морской ёж", "Sea Urchin"),
    "furniture.4": ("Верстак", "DIY Bench"),
    "item.5": ("Лопата", "Shovel"),
    "recipe.6": ("Грибной суп", "Mushroom Soup"),
}


class TinyCatalog:
    """Только то, что читает `Reader`."""

    def __init__(self) -> None:
        self.items = {
            key: {"id": key, "kind": key.split(".")[0], "ru": ru, "en": en, "icon": f"{key.replace('.', '_')}.png"}
            for key, (ru, en) in SHAPES.items()
        }
        self.items["recipe.6"]["dish"] = {}
        self.neighbors = {"neighbor.7": {"id": "neighbor.7", "ru": "Мобай", "en": "Mobai"}}


def shape(key: str) -> Image.Image:
    icon = Image.new("RGBA", (100, 100))
    draw = ImageDraw.Draw(icon)
    if key == "critter.1":
        draw.ellipse([8, 30, 78, 70], fill=(60, 60, 80), outline="black", width=3)
        draw.polygon([(74, 50), (96, 28), (96, 72)], fill=(90, 90, 120))
    elif key == "crop.2":
        draw.ellipse([14, 20, 86, 90], fill=(225, 80, 60))
        draw.polygon([(50, 26), (30, 8), (70, 8)], fill=(40, 120, 50))
    elif key == "forage.3":
        spikes = [
            (50 + (44 if i % 2 else 20) * math.cos(i * math.pi / 9), 50 + (44 if i % 2 else 20) * math.sin(i * math.pi / 9))
            for i in range(18)
        ]
        draw.polygon(spikes, fill=(120, 100, 160))
    elif key == "furniture.4":
        draw.rectangle([10, 30, 90, 46], fill=(170, 110, 50), outline="black", width=2)
        for x in (18, 72):
            draw.rectangle([x, 46, x + 10, 86], fill=(130, 80, 40))
    elif key == "item.5":
        draw.line([(24, 84), (70, 30)], fill=(150, 95, 45), width=9)
        draw.polygon([(60, 34), (76, 46), (94, 8)], fill=(150, 160, 170), outline="black")
    else:
        draw.ellipse([8, 34, 92, 84], fill=(240, 235, 225))
        draw.ellipse([20, 38, 80, 64], fill=(190, 130, 60))
    return icon


@pytest.fixture(scope="module")
def reader(tmp_path_factory: pytest.TempPathFactory) -> Reader:
    folder = tmp_path_factory.mktemp("icons")
    catalog = TinyCatalog()
    for key, item in catalog.items.items():
        shape(key).save(folder / item["icon"])
    reader = Reader(catalog, IconCache(folder, cdn="http://127.0.0.1:9/"))  # type: ignore[arg-type]
    yield reader
    reader.close()


def badge(text: str, height: float) -> Image.Image:
    """Число тёмным по светлой кайме. Встроенный шрифт шире игрового, поэтому цифры стоят врозь, а затем сжаты."""
    big = Image.new("RGBA", (115 * len(text) + 75, 180))
    draw = ImageDraw.Draw(big)
    font = ImageFont.load_default(size=100 / 0.72)
    for width, fill in ((22, (238, 233, 214)), (3, DARK)):
        for index, digit in enumerate(text):
            draw.text((95 + 115 * index, 90), digit, font=font, anchor="mm", fill=fill, stroke_width=width, stroke_fill=fill)
    scale = height / 106
    return big.resize((round(big.width * scale * 0.7), round(180 * scale)), Image.Resampling.LANCZOS)


def bag(
    cells: list[tuple[str, int]],
    size: tuple[int, int] = (1920, 1080),
    hide: int | None = None,
    turn: float = 0.0,
    bend: float = 0.0,
    pale: int | None = None,
) -> Image.Image:
    """Рюкзак справа, как в игре: ряды по четыре круга, количество в углу, единица не подписана.

    `turn`: поворот сетки в градусах. `bend`: насколько каждый следующий ряд уходит в сторону сильнее предыдущего.
    `pale`: ячейка, которую игра показывает полупрозрачной."""
    width, height = size
    unit = min(width / 1920, height / 1080)
    page = Image.new("RGB", size, (60, 120, 90))
    draw = ImageDraw.Draw(page)
    draw.rectangle([width - 660 * unit, 0, width, height], fill=PAPER)
    radius = 44 * unit
    for index, (key, qty) in enumerate(cells):
        row, col = divmod(index, 4)
        right, down = col * 103.3 + bend * row * row, row * 103.3 + col * 2.5
        cos, sin = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        x, y = width - (530 - right * cos + down * sin) * unit, (150 + down * cos + right * sin) * unit
        before = page.copy() if index == pale else None
        draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=list(GRADES.values())[index % 4])
        side = round(2 * radius * 0.915)
        icon = shape(key).resize((side, side), Image.Resampling.LANCZOS)
        page.paste(icon, (round(x - side / 2), round(y - side / 2)), icon)
        if qty > 1:
            stamp = badge(str(qty), 0.27 * radius)
            left, middle = x + (0.655 if qty < 10 else 0.615) * radius, y + 0.572 * radius
            page.paste(stamp, (round(left - stamp.width / 2), round(middle - stamp.height / 2)), stamp)
        if index == hide:
            draw.rectangle([x - radius * 0.6, y - radius * 0.6, x + radius * 0.6, y + radius * 0.6], fill=(250, 90, 200))
        if before:
            page.paste(Image.blend(before, page, 0.4))
    return page


CELLS = [("critter.1", 1), ("crop.2", 25), ("forage.3", 3), ("furniture.4", 1), ("item.5", 48), ("recipe.6", 7)]


@pytest.mark.parametrize("size", [(1920, 1080), (1920, 1200), (2560, 1440), (3440, 1440), (5120, 1080)])
def test_bag_is_read_at_any_resolution(reader: Reader, size: tuple[int, int]) -> None:
    frames, seen = reader.read([bag(CELLS, size)])
    assert frames[0].screen == "bag"
    assert {s.key: s.qty for s in seen} == dict(CELLS)
    assert all(not s.doubts and s.confidence > 0.85 for s in seen)


GRID = [CELLS[(row + col) % 6] for row in range(4) for col in range(4)]


@pytest.mark.parametrize("scale", [5 / 6, 1, 2])
@pytest.mark.parametrize(
    ("area", "rows"),
    [((1310, 95, 1770, 525), 4), ((1310, 95, 1770, 310), 2), ((1310, 95, 1770, 205), 1), ((1240, 0, 1920, 1080), 4)],
)
def test_cut_out_part_of_the_bag_is_read_like_the_whole_window(reader: Reader, area, rows: int, scale: float) -> None:
    whole = bag(GRID, (round(1920 * scale), round(1080 * scale)))
    piece = whole.crop(tuple(round(edge * scale) for edge in area))
    frames, seen = reader.read([piece])
    assert frames[0].screen == "bag"
    expected: dict[str, int] = {}
    for key, qty in GRID[: 4 * rows]:
        expected[key] = expected.get(key, 0) + qty
    assert {s.key: s.qty for s in seen} == expected


@pytest.mark.parametrize(("turn", "bend"), [(-7, 0), (-5, 3), (0, 5), (5, -3), (7, 0)])
def test_slanted_and_curved_grid_keeps_every_cell(turn: float, bend: float) -> None:
    # Бледная угловая ячейка сама по себе не видна, её место подсказывает только форма сетки.
    page = bag(GRID, turn=turn, bend=bend, pale=15)
    for picture in (page, page.crop((1240, 60, 1920, 640))):
        assert len(find_slots(np.asarray(picture)).slots) == 16


def test_cells_cut_by_the_edge_of_the_picture_are_not_guessed(reader: Reader) -> None:
    frames, seen = reader.read([bag(GRID).crop((1310, 95, 1770, 485))])
    expected: dict[str, int] = {}
    for key, qty in GRID[:12]:
        expected[key] = expected.get(key, 0) + qty
    assert {s.key: s.qty for s in seen} == expected
    assert "краем снимка" in frames[0].note


def test_boxes_point_at_the_original_picture(reader: Reader) -> None:
    _, seen = reader.read([bag(CELLS[:1], (3840, 2160))])
    x, y, w, h = seen[0].box
    assert abs(x + w / 2 - (3840 - 1060)) < 8 and abs(y + h / 2 - 300) < 8


def test_two_stacks_on_one_picture_add_up_and_scrolling_does_not_double(reader: Reader) -> None:
    first = bag([("crop.2", 64), ("crop.2", 25), ("forage.3", 3)])
    second = bag([("forage.3", 3), ("item.5", 48)])
    _, seen = reader.read([first, second])
    assert {s.key: s.qty for s in seen} == {"crop.2": 89, "forage.3": 3, "item.5": 48}


def test_unknown_thing_is_not_guessed(reader: Reader) -> None:
    _, seen = reader.read([bag([("crop.2", 5), ("critter.1", 1), ("item.5", 2)], hide=1)])
    assert "critter.1" not in {s.key for s in seen}
    stranger = next(s for s in seen if s.key is None)
    assert "icon" in stranger.doubts and stranger.candidates


def test_other_pictures_are_rejected_with_an_explanation(reader: Reader) -> None:
    frames, seen = reader.read([Image.new("RGB", (1920, 1080), (40, 90, 60)), Image.new("RGB", (100, 60))])
    assert seen == []
    assert [f.screen for f in frames] == ["unknown", "unknown"]
    assert "рюкзак" in frames[0].note and "маленький" in frames[1].note


@pytest.mark.parametrize("ink", [DARK, (134, 134, 134)])
def test_collection_page_gives_names_and_stars(reader: Reader, ink: tuple[int, int, int]) -> None:
    page = Image.new("RGB", (1920, 1080), (244, 244, 228))
    draw = ImageDraw.Draw(page)
    draw.rectangle([0, 0, 1920, 110], fill=(140, 215, 170))
    for x, name, stars in ((250, "Grass Carp", 2), (530, "???", 0), (800, "Sea Urchin", 0)):
        colour = ink if name != "???" else (170, 165, 150)
        draw.text(
            (x, 450), name, font=ImageFont.load_default(size=27), anchor="mm", fill=colour, stroke_width=1, stroke_fill=colour
        )
        for index in range(stars):
            middle = x - 14 + 28 * index
            draw.polygon([(middle, 404), (middle + 9, 413), (middle, 422), (middle - 9, 413)], fill=(228, 180, 50))
    frames, seen = reader.read([page], hint="collection")
    assert frames[0].screen == "collection"
    assert {s.key: s.fields for s in seen} == {"critter.1": {"caught": True, "stars": 2}, "forage.3": {"caught": True}}


@pytest.mark.parametrize(
    ("background", "ink", "size"), [("white", DARK, 21), ("#2d3340", "#f8f6dd", 31), ((244, 244, 228), DARK, 51)]
)
def test_collection_recognizes_creature_names_without_icons_or_page_frame(tmp_path, background, ink, size) -> None:
    catalog = Catalog.load()
    reader = Reader(catalog, IconCache(tmp_path))
    page = Image.new("RGB", (960, 440), background)
    draw = ImageDraw.Draw(page)
    names = ("Белый амур", "Иглобрюх", "Гамбузия", "Огненный угорь")
    font = ImageFont.truetype("seguisb.ttf" if sys.platform == "win32" else "DejaVuSans-Bold.ttf", size)
    for index, name in enumerate(names):
        draw.text((250 + 460 * (index % 2), 132 + 158 * (index // 2)), name, font=font, anchor="mm", fill=ink)
    frames, seen = reader.read([page])
    reader.close()
    assert {s.key for s in seen} == {catalog.by_name(name) for name in names}
    assert frames[0].screen == "collection"
    assert all(s.kind == "collect" and s.fields == {"caught": True} and s.doubts for s in seen)


def test_cropped_labels_join_words_but_not_adjacent_creatures(tmp_path) -> None:
    reader = Reader(Catalog.load(), IconCache(tmp_path))
    page = Image.new("RGB", (790, 138), "#edefff")
    draw = ImageDraw.Draw(page)
    for column, words in enumerate((("Mantis", "Shrimp"), ("Grass Carp", "Firefly"), ("???", "Tomato"))):
        for row, word in enumerate(words):
            draw.text((130 + 264 * column, 45 + 36 * row), word, font=ImageFont.load_default(size=26), anchor="mm", fill=DARK)
    _, seen = reader.read([page])
    reader.close()
    assert {s.key for s in seen} == {"critter.43024", "critter.41002", "critter.44062"}
    assert {s.text for s in seen} == {"Mantis Shrimp", "Grass Carp", "Firefly"}
    assert all(0 <= s.box[1] < page.height and s.doubts for s in seen)


def test_ordinary_labels_outside_the_collection_are_not_catches(reader: Reader) -> None:
    page = Image.new("RGB", (980, 560), "white")
    draw = ImageDraw.Draw(page)
    for i, word in enumerate(("Tomato", "Mushroom Soup", "DIY Bench", "???", "Storage room")):
        draw.text((300, 70 + 75 * i), word, font=ImageFont.load_default(size=32), anchor="mm", fill=DARK)
    frames, seen = reader.read([page])
    assert not seen and frames[0].screen == "unknown"


def test_video_with_scrolling_is_one_inventory(reader: Reader, tmp_path) -> None:
    path = tmp_path / "bag.avi"
    video = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (1920, 1080))
    for cells in (CELLS[:4], CELLS[2:]):
        for _ in range(12):
            video.write(np.asarray(bag(cells))[..., ::-1])
    video.release()
    frames, seen = reader.read_video(path)
    assert 2 <= len(frames) <= 4
    assert {s.key: s.qty for s in seen} == dict(CELLS)


def test_missing_video_is_explained(reader: Reader, tmp_path) -> None:
    with pytest.raises(RuntimeError, match="не найден"):
        reader.read_video(tmp_path / "нет.mp4")


def test_reader_works_again_after_close(reader: Reader) -> None:
    reader.close()
    _, seen = reader.read([bag(CELLS[:2])])
    assert [s.key for s in seen] == ["critter.1", "crop.2"]


def test_ready_reports_missing_icons(reader: Reader, tmp_path) -> None:
    assert reader.ready() == {"ocr": True, "icons": 6, "icons_total": 6, "ready": True}
    empty = Reader(reader.catalog, IconCache(tmp_path / "пусто"))
    assert empty.ready()["icons"] == 0 and not empty.ready()["ready"]
    frames, seen = empty.read([bag(CELLS)])
    assert seen == [] and "Иконки" in frames[0].note


def test_names_needed_lists_each_icon_once(reader: Reader) -> None:
    assert sorted(names_needed(reader.catalog)) == sorted(item["icon"] for item in reader.catalog.items.values())


def sighting(qty: int | None, confidence: float, frame: int, key: str | None = "crop.2") -> Sighting:
    return Sighting("stock", key, qty, {}, confidence, (0, 0, 9, 9), frame, [{"key": "crop.2", "score": 0.5}])


def test_disagreement_between_frames_keeps_the_surest_and_marks_doubt() -> None:
    [one] = merge([sighting(12, 0.95, 0), sighting(17, 0.80, 1)])
    assert one.qty == 12 and one.confidence < 0.95 and "qty" in one.doubts


def test_unread_stack_makes_the_sum_unknown() -> None:
    [one] = merge([sighting(12, 0.95, 0), sighting(None, 0.4, 0)])
    assert one.qty is None and "qty" in one.doubts


def test_puzzle_disappears_when_another_frame_solves_it() -> None:
    [one] = merge([sighting(12, 0.2, 0, key=None), sighting(12, 0.95, 1)])
    assert one.key == "crop.2"


@pytest.mark.parametrize(
    ("text", "qty"), [("12", 12), ("999", 999), ("x3", 3), ("×40", 40), ("1.2k", 1200), ("3/5", None), ("abc", None), ("", None)]
)
def test_count_formats(text: str, qty: int | None) -> None:
    assert parse(text) == qty


def test_names_forgive_a_typo_but_not_ambiguity() -> None:
    names = Names(
        [("a", "Морская жемчужница"), ("b", "Семена дыни"), ("c", "Семена сныи"), ("d", "Светлячок"), ("e", "Светлячок")]
    )
    assert names.find("Морская жемчужнща")[0] == "a"
    assert names.find("Семена днии")[0] is None
    key, _, options = names.find("Светлячок")
    assert key is None and {o["key"] for o in options} == {"d", "e"}
    assert names.find("Совсем другое") == (None, 0.0, [])


def test_short_creature_name_requires_exact_spelling() -> None:
    names = Names([("one", "Аю")])
    assert names.find("Аю")[0] == "one"
    assert names.find("Ая")[0] is None


def test_empty_bag_cells_are_not_slots() -> None:
    page = bag(CELLS[:3])
    draw = ImageDraw.Draw(page)
    for col in range(4):  # пустая ячейка: тонкий бледный круг на бумаге
        x, y = 1920 - 530 + col * 103, 360
        draw.ellipse([x - 40, y - 40, x + 40, y + 40], outline=(221, 216, 196), width=3)
    assert len(find_slots(np.asarray(page)).slots) == 3
