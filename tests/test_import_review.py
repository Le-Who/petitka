"""Исправления, последовательность снимков и распознавание существ без текста."""

from __future__ import annotations

import io
import json
import time
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from petitka.app import App
from petitka.catalog import Catalog
from petitka.icons import IconCache
from petitka.modules import import_review as review
from petitka.modules import imports
from petitka.vision import Frame, Reader, Sighting
from petitka.web import UserError

CATALOG = Catalog.load()
FISH = CATALOG.by_name("Белый амур")
APPLE = CATALOG.by_name("Яблоко")
RICE = CATALOG.by_name("Рис")
OTHER = CATALOG.by_name("Иглобрюх")


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(Catalog, "load", lambda updated=None: CATALOG)
    instance = App(tmp_path)
    instance.icons = IconCache(tmp_path / "icons", cdn="http://127.0.0.1:9/")
    yield instance
    imports.rest_reader(instance, None)
    instance.close()


def wait(app, job="import"):
    end = time.monotonic() + 10
    while app.jobs.state.get(job, {}).get("running"):
        assert time.monotonic() < end, "ожидание фонового чтения"
        time.sleep(0.005)


def draft(app):
    wait(app)
    return imports.draft_view(app, {})


def correct(app, **fields):
    [row] = draft(app)["rows"]
    imports.edit_row(app, {"id": row["id"], **fields})


def stock(key, qty, x=10):
    return Sighting("stock", key, qty, {}, 0.9, (x, 10, 30, 30), 0)


@pytest.fixture
def upload(app, tmp_path, monkeypatch):
    answers = {}

    def read(images, hint, progress):
        image = images[0]
        return [Frame(0, *image.size)], answers[image.getpixel((0, 0))[0]]

    monkeypatch.setattr(imports.reader_of(app), "read", read)

    def add(number, *seen, color="#168abe"):
        answers[number] = list(seen)
        # У разных файлов общая вырезка предмета, меняется только пиксель снаружи.
        image = Image.new("RGB", (200, 150), color)
        image.putpixel((0, 0), (number, 0, 0))
        path = tmp_path / f"shot-{number}.png"
        image.save(path)
        query = {"at": f"2026-01-01T10:{number:02}:00+00:00", "name": path.name}
        return imports.take_file(app, path, query)["status"]

    return add


def test_text_correction_is_local_reviewable_and_undoable(app):
    imports.from_text(app, {"text": "Риис 7"})
    correct(app, key=RICE)
    imports.discard(app, {})
    assert not app.store.all(review.MEMORY)
    imports.from_text(app, {"text": "Риис 7"})
    correct(app, key=RICE)
    saved = imports.apply(app, {})
    [lesson] = app.store.all(review.MEMORY).values()
    assert "риис" not in lesson.key and lesson.data == {"item": RICE}
    app.enter_demo()
    assert draft(app)["remembered"] == 0
    app.leave_demo()
    imports.from_text(app, {"text": "риис 12"})
    [row] = draft(app)["rows"]
    assert row["item"]["id"] == RICE and row["qty"] == 12 and row["doubts"] == ["memory"]
    with pytest.raises(UserError):
        imports.apply(app, {})
    assert app.store.data("stock", RICE)["qty"] == 7
    imports.discard(app, {})
    app.store.undo(saved["change_id"])
    assert not draft(app)["remembered"]


def test_exact_crop_can_suggest_corrected_label_and_quantity(app, upload):
    upload(1, stock(APPLE, 4))
    correct(app, key=RICE, qty=41)
    imports.apply(app, {})
    assert draft(app)["remembered"] == 1
    upload(2, stock(APPLE, 4))
    [row] = draft(app)["rows"]
    assert {"memory", "memory_qty"} == set(row["doubts"])
    assert (row["item"]["id"], row["qty"], row["options"], row["state"]) == (RICE, 41, [4, 41], "doubt")
    assert row["candidates"][0]["key"] == APPLE
    imports.discard(app, {})
    upload(3, stock(APPLE, 4), color="#168abf")
    [row] = draft(app)["rows"]
    assert row["item"]["id"] == APPLE and row["qty"] == 4
    imports.forget(app, {})
    assert not draft(app)["remembered"] and app.store.data("stock", RICE) == {"qty": 41}


def test_saved_text_correction_survives_restart(tmp_path):
    first = App(tmp_path)
    imports.from_text(first, {"text": "Амуррр", "kind": "collect"})
    correct(first, key=FISH)
    imports.apply(first, {})
    first.close()
    second = App(tmp_path)
    try:
        imports.from_text(second, {"text": "Амуррр", "kind": "collect"})
        [row] = draft(second)["rows"]
        assert row["item"]["id"] == FISH and "memory" in row["doubts"] and row["state"] == "doubt"
        with pytest.raises(UserError):
            imports.confirm_captions(second, {"ids": [row["id"]]})
    finally:
        second.close()


def test_comparison_respects_capture_time_screen_and_duplicates(app, upload):
    assert upload(30, stock(APPLE, 7), stock(RICE, 3, 80)) == "added"
    assert upload(30, stock(APPLE, 7), stock(RICE, 3, 80)) == "same"
    upload(20, Sighting("collect", FISH, None, {"caught": True}, 1, (4, 6, 32, 24), 0))
    upload(10, stock(APPLE, 2), stock(OTHER, 1, 80))
    [pair] = draft(app)["comparisons"]
    assert (pair["previous"], pair["name"]) == ("shot-10.png", "shot-30.png")
    data = {item["key"]: item for item in pair["changes"]}
    assert (data[APPLE]["was"], data[APPLE]["now"]) == ({"qty": 2}, {"qty": 7})
    assert data[APPLE]["box"] == [5, pytest.approx(6.667), 15, 20]
    assert data[RICE]["was"] is None and data[OTHER]["now"] is None
    with Image.open(io.BytesIO(imports.preview(app, {"id": pair["id"]}).content)) as picture:
        assert picture.size == (200, 150)
    saved = imports.apply(app, {})
    assert app.store.data("stock", OTHER) == {"qty": 1}
    with pytest.raises(UserError):
        imports.preview(app, {"id": pair["id"]})
    assert "png" not in str(app.store.data(review.LAST, "stock"))
    upload(40, stock(APPLE, 7), stock(RICE, 9, 80))
    [next_pair] = draft(app)["comparisons"]
    assert next_pair["previous"] == "" and next_pair["previous_at"] == pair["at"]
    [change] = next_pair["changes"]
    assert (change["key"], change["was"], change["now"]) == (RICE, {"qty": 3}, {"qty": 9})
    app.store.undo(saved["change_id"])
    assert not draft(app)["comparisons"]


def test_comparison_uses_corrected_values_and_ignores_dropped_and_unreviewed(app, upload):
    upload(1, stock(APPLE, 2), stock(RICE, 7, 80), Sighting("stock", OTHER, 8, {}, 0.5, (120, 10, 30, 30), 0))
    apple, rice, _ = draft(app)["rows"]
    imports.edit_row(app, {"id": apple["id"], "qty": 10})
    imports.edit_row(app, {"id": rice["id"], "dropped": True})
    imports.apply(app, {})
    assert app.store.data(review.LAST, "stock")["values"] == {APPLE: {"qty": 10}}
    upload(5, stock(APPLE, 10))
    [pair] = draft(app)["comparisons"]
    assert pair["changes"] == []


def test_folder_batch_cannot_continue_in_another_draft(app, tmp_path):
    before = draft(app)["id"]
    imports.discard(app, {})
    with pytest.raises(UserError, match="Черновик сменился"):
        imports.take_file(app, tmp_path / "unused.png", {"draft": before})


def test_unfinished_older_draft_opens_without_forgetting_its_pictures(app, upload):
    upload(10, stock(APPLE, 3))
    wait(app)
    home = imports.desk_of(app).folder
    path = home / "draft.json"
    saved = json.loads(path.read_text("utf-8"))
    del saved["pictures"][0]["sample"]
    for prop in ("mark", "edits"):
        del saved["rows"][0][prop]
    path.write_text(json.dumps(saved), "utf-8")
    reopened = imports.Desk(home, "import")
    assert reopened.draft.rows[0].qty == 3
    assert (home / reopened.draft.pictures[0].file).is_file()
    assert review.comparisons(app.store, app.catalog, reopened.draft) == []


def test_oldest_lessons_are_evicted_and_unknown_items_are_ignored(app, monkeypatch):
    monkeypatch.setattr(review, "LIMIT", 2)
    with app.store.change("Старое исправление") as change:
        change.put(review.MEMORY, "old", {"item": RICE})
    for name in ("Риис", "Рисик"):
        imports.from_text(app, {"text": name + " 8"})
        correct(app, key=RICE)
        imports.apply(app, {})
    assert len(app.store.all(review.MEMORY)) == 2 and not app.store.get(review.MEMORY, "old")
    with app.store.change("Изменился справочник") as change:
        for key in app.store.all(review.MEMORY):
            change.put(review.MEMORY, key, {"item": "invalid.4321"})
    imports.from_text(app, {"text": "Риис 7"})
    assert "memory" not in draft(app)["rows"][0]["doubts"]


def fish() -> Image.Image:
    icon = Image.new("RGBA", (100, 100))
    pen = ImageDraw.Draw(icon)
    pen.ellipse([6, 27, 74, 73], fill="#2795c0", outline="#102f52", width=4)
    pen.polygon([(58, 50), (93, 26), (93, 74)], fill="#e29e41", outline="#102f52", width=3)
    pen.ellipse([20, 38, 29, 47], fill="#102f52")
    return icon


def add_reference(app, key):
    path: Path = app.icons.path(CATALOG.items[key]["icon"])
    path.parent.mkdir(exist_ok=True, parents=True)
    fish().save(path, "PNG")


def art_page(size, bg):
    page = Image.new("RGB", (320, 176), bg)
    icon = fish().resize((size, size), Image.Resampling.LANCZOS)
    page.paste(icon, (40, 8), icon)
    buf = io.BytesIO()
    page.save(buf, "JPEG", quality=75)
    return Image.open(buf).convert("RGB")


@pytest.mark.parametrize(("size", "background"), [(72, "#f5f4ed"), (130, "#263240")])
def test_scaled_compressed_art_only_ever_suggests_a_catch(app, size, background):
    add_reference(app, FISH)
    page = art_page(size, background)
    imports.receive(app, page, {})
    [row] = draft(app)["rows"]
    assert row["item"]["id"] == FISH and row["crop"] and row["state"] == "doubt"
    assert row["doubts"] == ["art"] and row["fields"] == {"caught": True}
    with pytest.raises(UserError):
        imports.confirm_captions(app, {"ids": [row["id"]]})
    with pytest.raises(UserError):
        imports.apply(app, {})
    assert not app.store.all("collect")
    correct(app, ok=True)
    imports.apply(app, {})
    assert app.store.data("collect", FISH) == {"caught": True}


def test_identical_references_need_an_explicit_choice(app):
    add_reference(app, FISH)
    add_reference(app, OTHER)
    imports.receive(app, art_page(120, "white"), {})
    [row] = draft(app)["rows"]
    assert row["item"] is None and {option["key"] for option in row["candidates"]} == {FISH, OTHER}
    with pytest.raises(UserError):
        correct(app, ok=True)
    correct(app, key=OTHER)
    imports.apply(app, {})
    assert list(app.store.all("collect")) == [OTHER]


def test_missing_references_work_without_network_and_can_be_reloaded(app, monkeypatch):
    page = art_page(112, "white")
    reader = Reader(app.catalog, app.icons)
    monkeypatch.setattr(app.icons, "get", lambda name: pytest.fail("Распознавание не должно обращаться к сети"))
    frames, seen = reader.read([page])
    assert not seen and "названия" in frames[0].note and "Скачайте" in frames[0].note
    monkeypatch.setattr(app.icons, "warm", lambda *args: {"failed": 1, "saved": 0})
    imports.load_creatures(app, {})
    wait(app, "icons")
    assert "Без сети" in app.jobs.state["icons"]["error"]
    add_reference(app, FISH)
    _, seen = reader.read([page])
    assert [row.key for row in seen] == [FISH]
    _, silhouette = reader.read([page.convert("L").convert("RGB")])
    assert not silhouette
    reader.close()
