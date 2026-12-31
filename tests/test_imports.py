"""Импорт: снимки, перекрытия, повтор, сомнительные строки, отмена, списки текстом."""

from __future__ import annotations

import time
from collections import namedtuple
from datetime import UTC, datetime, timedelta

import cv2
import numpy as np
import pytest
from PIL import Image

from petitka.app import App
from petitka.catalog import Catalog
from petitka.modules import imports
from petitka.plan import adjust
from petitka.web import UserError

Seen = namedtuple("Seen", "kind key qty fields confidence box frame candidates text doubts")
Frame = namedtuple("Frame", "image")
NOW = datetime.now(UTC).replace(microsecond=0)
CATALOG = Catalog.load()


def at(minutes: int) -> str:
    """Время относительно начала теста, все снимки в прошлом."""
    return (NOW - timedelta(minutes=600 - minutes)).isoformat()


class FakeReader:
    """Вместо нейросети: цвет картинки → что на ней увидели."""

    def __init__(self):
        self.answers: dict[tuple, list[Seen]] = {}

    def read(self, images, hint, progress):
        progress("смотрю", 0.5)
        found = self.answers[images[0].getpixel((0, 0))]
        if isinstance(found, Exception):
            raise found
        return [Frame(images[0])], found

    def read_video(self, path, hint, progress):
        return [Frame(Image.new("RGB", (50, 50)))], self.answers["video"]

    def close(self):
        pass


class Player:
    """Действия игрока на экране импорта."""

    def __init__(self, app: App, reader: FakeReader):
        self.app, self.reader, self.shots = app, reader, 0

    def key(self, name: str) -> str:
        return self.app.catalog.by_name(name)

    def see(
        self, name: str | None, qty: int | None, sure: float = 0.95, doubts=(), guesses=(), box=(0, 0, 20, 20), **extra
    ) -> Seen:
        return Seen(
            extra.get("kind", "stock"),
            self.key(name) if name else None,
            qty,
            extra.get("fields", {}),
            sure,
            box,
            0,
            [{"key": self.key(guess), "score": 0.5} for guess in guesses],
            "",
            list(doubts),
        )

    def picture(self, *seen: Seen) -> Image.Image:
        self.shots += 1
        colour = (self.shots * 20 % 256, self.shots, 7)
        self.reader.answers[colour] = list(seen)
        return Image.new("RGB", (60, 60), colour)

    def shoot(self, minute: int, *seen: Seen) -> Image.Image:
        image = self.picture(*seen)
        self.add(image, minute)
        return image

    def add(self, image: Image.Image, minute: int) -> None:
        imports.receive(self.app, image, {"at": at(minute), "origin": "hotkey"})
        self.wait()

    def wait(self) -> None:
        end = time.time() + 5
        while imports.desk_of(self.app).reading:
            assert time.time() < end, "чтение зависло"
            time.sleep(0.005)

    def draft(self) -> dict:
        return imports.draft_view(self.app, {})

    def row(self, name: str) -> dict:
        return next(row for row in self.draft()["rows"] if row["item"] and row["item"]["ru"] == name)

    def edit(self, row: dict, **body) -> None:
        imports.edit_row(self.app, {"id": row["id"], **body})

    def save(self) -> dict:
        return imports.apply(self.app, {})

    def have(self, name: str) -> int | None:
        record = self.app.store.get("stock", self.key(name))
        return record.data["qty"] if record else None

    def know(self, name: str, qty: int, minute: int) -> None:
        with self.app.store.change("вручную") as change:
            change.put("stock", self.key(name), {"qty": qty}, observed_at=at(minute))


@pytest.fixture
def player(tmp_path, monkeypatch):
    reader = FakeReader()
    monkeypatch.setattr(Catalog, "load", lambda updated=None: CATALOG)  # один разбор справочника на все проверки
    monkeypatch.setattr(imports, "make_reader", lambda app: reader)
    app = App(tmp_path)
    yield Player(app, reader)
    app.close()


def records(app: App) -> dict:
    return {kind: app.store.all(kind) for kind in ("stock", "collect", "neighbor", "recipe", "import")}


def test_import_writes_what_the_picture_shows_and_nothing_else(player):
    player.know("Рис", 14, 0)
    player.shoot(10, player.see("Яблоко", 5))
    answer = player.save()
    assert (player.have("Яблоко"), player.have("Рис"), player.have("Помидор")) == (5, 14, None)
    assert answer["saved"] == 1
    record = player.app.store.get("stock", player.key("Яблоко"))
    assert (record.observed_at, record.source, record.confidence) == (at(10), "screenshot", 0.95)


def test_same_pictures_again_change_nothing(player):
    image = player.shoot(10, player.see("Яблоко", 5), player.see("Рис", 3))
    player.add(image, 10)
    assert len(player.draft()["pictures"]) == 1
    player.save()
    before, history = records(player.app), len(player.app.store.history())
    player.add(image, 10)
    assert player.save()["change_id"] is None
    assert records(player.app) == before
    assert len(player.app.store.history()) == history


def test_overlapping_pictures_never_add_up(player):
    player.shoot(10, player.see("Яблоко", 5), player.see("Рис", 3))
    player.shoot(11, player.see("Рис", 3), player.see("Помидор", 2))
    assert len(player.draft()["rows"]) == 3
    player.save()
    assert player.have("Рис") == 3


def test_newer_picture_wins_whatever_the_order(player):
    player.shoot(20, player.see("Яблоко", 4))
    player.shoot(10, player.see("Яблоко", 7))
    player.save()
    assert player.have("Яблоко") == 4


def test_different_numbers_at_the_same_moment_are_a_question(player):
    player.shoot(10, player.see("Яблоко", 4))
    player.shoot(10, player.see("Яблоко", 7))
    row = player.row("Яблоко")
    assert (row["state"], row["options"]) == ("doubt", [4, 7])


def test_two_pictures_of_one_scroll_with_different_numbers_are_a_question(player):
    """На одном снимке видны обе стопки, на другом осталась одна: свежий снимок не значит, что яблоки потрачены."""
    player.shoot(10, player.see("Яблоко", 111))
    player.shoot(11, player.see("Яблоко", 12))
    row = player.row("Яблоко")
    assert (row["state"], row["options"]) == ("doubt", [12, 111])
    player.edit(row, qty=111)
    player.save()
    assert player.have("Яблоко") == 111


def test_record_newer_than_the_picture_is_kept_by_default(player):
    player.know("Яблоко", 2, 30)
    player.shoot(10, player.see("Яблоко", 5), player.see("Рис", 3))
    assert player.row("Яблоко")["state"] == "newer"
    assert player.save()["left"] == {"doubt": 0, "held": 1}
    assert (player.have("Яблоко"), player.have("Рис")) == (2, 3)


def test_player_can_write_the_older_picture_anyway(player):
    player.know("Яблоко", 2, 30)
    player.shoot(10, player.see("Яблоко", 5))
    player.edit(player.row("Яблоко"), forced=True)
    player.save()
    assert player.have("Яблоко") == 5


def test_unreviewed_guess_never_replaces_a_known_value(player):
    player.know("Яблоко", 2, 0)
    player.shoot(10, player.see("Яблоко", 8, sure=0.5), player.see("Рис", None, doubts=["qty"]), player.see("Помидор", 6))
    assert player.save()["left"]["doubt"] == 2
    assert (player.have("Яблоко"), player.have("Рис"), player.have("Помидор")) == (2, None, 6)


def test_doubtful_row_is_fixed_with_one_tap(player):
    player.shoot(10, player.see(None, 3, sure=0.4, doubts=["icon"], guesses=["Яблоко", "Помидор"]))
    row = player.draft()["rows"][0]
    assert [option["item"]["ru"] for option in row["candidates"]] == ["Яблоко", "Помидор"]
    player.edit(row, key=row["candidates"][1]["key"])
    assert player.row("Помидор")["state"] == "new"
    player.save()
    assert player.have("Помидор") == 3
    assert player.app.store.get("stock", player.key("Помидор")).confidence == 1.0


def test_second_view_of_a_corrected_row_keeps_the_correction(player):
    player.shoot(10, player.see("Яблоко", 5))
    player.edit(player.row("Яблоко"), qty=6)
    player.shoot(11, player.see("Яблоко", 5))
    player.save()
    assert player.have("Яблоко") == 6


def test_dropped_row_is_not_saved_and_can_come_back(player):
    player.shoot(10, player.see("Яблоко", 5), player.see("Рис", 3))
    player.edit(player.row("Яблоко"), dropped=True)
    assert player.row("Яблоко")["state"] == "dropped"
    player.edit(player.row("Яблоко"), dropped=False)
    player.edit(player.row("Рис"), dropped=True)
    player.save()
    assert (player.have("Яблоко"), player.have("Рис")) == (5, None)


def test_undo_restores_everything(player):
    player.know("Яблоко", 2, 0)
    before = records(player.app)
    player.shoot(
        10, player.see("Яблоко", 5), player.see("Рис", 3), player.see("Лосось", None, kind="collect", fields={"caught": True})
    )
    player.app.store.undo(player.save()["change_id"])
    assert records(player.app) == before
    assert imports.history(player.app, {})["rows"][0]["undone_at"]


def test_crash_while_saving_leaves_data_and_draft(player, monkeypatch):
    player.know("Яблоко", 2, 0)
    player.shoot(10, player.see("Яблоко", 5), player.see("Рис", 3))
    original, calls = imports.write, []

    def breaks(app, change, row):
        calls.append(row)
        if len(calls) == 2:
            raise RuntimeError("свет отключили")
        return original(app, change, row)

    monkeypatch.setattr(imports, "write", breaks)
    with pytest.raises(RuntimeError):
        player.save()
    assert (player.have("Яблоко"), player.have("Рис")) == (2, None)
    assert len(player.draft()["rows"]) == 2


def test_draft_survives_restart(player, tmp_path):
    player.shoot(10, player.see("Яблоко", 5))
    player.app.close()
    again = App(tmp_path)
    assert [row["qty"] for row in imports.draft_view(again, {})["rows"]] == [5]
    again.close()


def test_pictures_are_deleted_after_saving_and_discarding(player):
    for finish in (player.save, lambda: imports.discard(player.app, {})):
        player.shoot(10, player.see("Яблоко", 5))
        assert any((player.app.folder / "inbox").glob("*.png"))
        finish()
        assert not [path for path in (player.app.folder / "inbox").glob("*") if path.is_file()]


def test_collection_import_keeps_other_fields_and_never_unlearns(player):
    fish = player.key("Лосось")
    with player.app.store.change("вручную") as change:
        change.put("collect", fish, {"caught": True, "donated": True, "stars": None}, observed_at=at(0))
    player.shoot(10, player.see("Лосось", None, kind="collect", fields={"caught": True, "stars": 2}))
    player.save()
    assert player.app.store.data("collect", fish) == {"caught": True, "donated": True, "stars": 2}
    player.shoot(20, player.see("Лосось", None, kind="collect", fields={"donated": False}))
    assert player.draft()["rows"][0]["state"] == "less"


def test_creature_names_from_crops_wait_for_confirmation(player):
    seen = player.see("Иглобрюх", None, kind="collect", fields={"caught": True}, doubts=["collection"])
    player.shoot(10, seen)
    player.shoot(11, seen)
    [row] = player.draft()["rows"]
    assert row["state"] == "doubt"
    with pytest.raises(UserError, match="Проверьте строки"):
        player.save()
    assert not player.app.store.all("collect")
    player.edit(row, key=player.key("Золотой иглобрюх"))
    assert player.save()["saved"] == 1
    assert player.app.store.data("collect", player.key("Золотой иглобрюх")) == {"caught": True}
    assert not player.app.store.data("collect", player.key("Иглобрюх"))
    assert not player.app.store.all("stock")


def test_confirming_captions_only_prepares_reviewed_creatures(player):
    def caption(name):
        return player.see(name, None, kind="collect", fields={"caught": True}, doubts=["collection"])

    player.shoot(1, caption("Иглобрюх"), caption("Гамбузия"))
    shown = [row["id"] for row in player.draft()["rows"]]
    player.shoot(2, caption("Белый амур"))
    with pytest.raises(UserError):
        imports.confirm_captions(player.app, {"ids": shown})
    assert all(row["state"] == "doubt" for row in player.draft()["rows"])
    imports.confirm_captions(player.app, {"ids": [row["id"] for row in player.draft()["rows"]]})
    assert all(row["state"] == "new" for row in player.draft()["rows"])
    assert not player.app.store.all("collect")
    assert player.save()["saved"] == 3


def test_group_confirmation_never_accepts_a_guessed_name(player):
    player.shoot(1, player.see("Иглобрюх", None, kind="collect", fields={"caught": True}, doubts=["name"]))
    [guess] = player.draft()["rows"]
    with pytest.raises(UserError):
        imports.confirm_captions(player.app, {"ids": [guess["id"]]})
    assert player.row("Иглобрюх")["state"] == "doubt"


def test_neighbor_and_recipe_rows(player):
    person = next(iter(player.app.catalog.neighbors))
    dish = player.key("Томатный суп с рыбой")
    player.shoot(
        10,
        player.see(None, None, kind="neighbor", fields={"bond": 5})._replace(key=person),
        player.see("Томатный суп с рыбой", None, kind="recipe", fields={"known": True}),
    )
    player.save()
    assert player.app.store.data("neighbor", person) == {"bond": 5}
    assert player.app.store.data("recipe", dish) == {"known": True}


def test_changing_the_kind_of_a_row(player):
    player.shoot(10, player.see("Лосось", 1))
    player.edit(player.row("Лосось"), kind="collect")
    player.save()
    assert player.have("Лосось") is None
    assert player.app.store.data("collect", player.key("Лосось")) == {"caught": True}


def test_broken_picture_does_not_stop_the_others(player):
    bad = player.picture()
    player.reader.answers[bad.getpixel((0, 0))] = ValueError("не читается")
    player.add(bad, 10)
    player.shoot(11, player.see("Яблоко", 5))
    assert [picture["status"] for picture in player.draft()["pictures"]] == ["failed", "read"]
    player.save()
    assert player.have("Яблоко") == 5


def test_uploaded_files_picture_video_list_and_garbage(player, tmp_path):
    path = tmp_path / "upload.bin"
    player.picture(player.see("Яблоко", 5)).save(path, "PNG")
    assert imports.take_file(player.app, path, {"name": "Снимок.png", "at": at(10)})["status"] == "added"
    assert imports.take_file(player.app, path, {"name": "Копия.png", "at": at(50)})["status"] == "same"
    player.reader.answers["video"] = [player.see("Рис", 3)]
    path.write_bytes(b"\0\0\0\x18ftypmp42" + bytes(40))
    assert imports.take_file(player.app, path, {"name": "Запись.mp4", "at": at(12)})["status"] == "added"
    path.write_bytes("Предмет;Количество\nПомидор;9\n".encode("cp1251"))
    assert imports.take_file(player.app, path, {"name": "список.csv"})["rows"] == 1
    path.write_bytes(b"MZ not a picture")
    with pytest.raises(UserError):
        imports.take_file(player.app, path, {"name": "игра.exe"})
    player.wait()
    player.save()
    sources = [player.app.store.get("stock", player.key(name)).source for name in ("Яблоко", "Рис", "Помидор")]
    assert sources == ["screenshot", "video", "import"]


def test_doubtful_cells_of_a_recording_get_their_own_frames(tmp_path):
    path = tmp_path / "запись.mp4"
    video = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (320, 240))
    for shade in (40, 220):
        for _ in range(20):
            video.write(np.full((240, 320, 3), shade, np.uint8))
    video.release()
    assert imports.is_video(path)
    images = imports.video_images(path, {1})
    assert list(images) == [1] and images[1].size == (320, 240) and images[1].getpixel((9, 9))[0] > 200


def test_old_picture_pasted_later_does_not_bring_spent_items_back(player, tmp_path):
    path = tmp_path / "upload.bin"
    player.picture(player.see("Яблоко", 5)).save(path, "PNG")
    imports.take_file(player.app, path, {"at": at(10)})
    player.wait()
    player.save()
    player.know("Яблоко", 1, 20)
    imports.take_file(player.app, path, {"at": at(500)})
    player.wait()
    assert player.row("Яблоко")["state"] == "newer"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("яблоко 5, рис 14, 3 помидора", {"Яблоко": 5, "Рис": 14, "Помидор": 3}),
        ("5 яблок и 3 помидора", {"Яблоко": 5, "Помидор": 3}),
        ("яблоко 5 рис 14 шт", {"Яблоко": 5, "Рис": 14}),
        ("Apple x7\nTomatoes: 2", {"Яблоко": 7, "Помидор": 2}),
        ("огурцов 4; рис — 1 200 шт.", {"Огурец": 4, "Рис": 1200}),
        ("Шашлычки из грибов, овощей и фруктов 2, рис 5", {"Шашлычки из грибов, овощей и фруктов": 2, "Рис": 5}),
    ],
)
def test_typed_list(player, text, expected):
    imports.from_text(player.app, {"text": text})
    assert {row["item"]["ru"]: row["qty"] for row in player.draft()["rows"]} == expected
    player.save()
    assert {name: player.have(name) for name in expected} == expected


def test_spoken_catches_have_no_quantity_and_preserve_donations(player):
    p = player
    with p.app.store.change("Отдано") as change:
        change.put("collect", p.key("Белый амур"), {"donated": True})
    imports.from_text(p.app, {"kind": "collect", "text": "Белый амур, гамбузия и иглобрюх"})
    assert len(p.draft()["rows"]) == 3
    assert all(row["kind"] == "collect" and row["state"] != "doubt" for row in p.draft()["rows"])
    p.save()
    assert p.app.store.data("collect", p.key("Белый амур")) == {"caught": True, "donated": True}
    assert not p.app.store.all("stock")
    imports.from_text(p.app, {"kind": "collect", "text": "Яблоко"})
    assert p.draft()["rows"][0]["state"] == "doubt"


def test_typo_is_offered_and_not_saved_silently(player):
    imports.from_text(player.app, {"text": "яблако 5, рис"})
    typo, rice = player.draft()["rows"]
    assert (typo["state"], typo["item"]["ru"], rice["state"]) == ("doubt", "Яблоко", "doubt")
    player.edit(typo, ok=True)
    player.save()
    assert (player.have("Яблоко"), player.have("Рис")) == (5, None)


def test_typo_for_an_already_listed_item_asks_which_number_is_right(player):
    imports.from_text(player.app, {"text": "яблоко 5, яблако 7"})
    typo = next(row for row in player.draft()["rows"] if row["state"] == "doubt")
    player.edit(typo, ok=True)
    row = player.row("Яблоко")
    assert (len(player.draft()["rows"]), row["state"], row["options"]) == (1, "doubt", [5, 7])
    player.edit(row, qty=7)
    player.save()
    assert player.have("Яблоко") == 7


def test_stale_list_names_unknown_screens_and_old_counts(player):
    assert [screen["id"] for screen in imports.stale(player.app, {})["screens"]] == ["bag", "neighbor", "collect"]
    with player.app.store.change("давно") as change:
        change.put("stock", player.key("Яблоко"), {"qty": 5}, observed_at=(NOW - timedelta(days=9)).isoformat())
        change.put("stock", player.key("Рис"), {"qty": 5}, observed_at=NOW.isoformat())
    bag = imports.stale(player.app, {})["screens"][0]
    names = [row["item"]["ru"] for row in bag["items"]]
    assert "Яблоко" in names and "Рис" not in names


def test_demo_draft_never_touches_own_draft(player):
    player.shoot(10, player.see("Яблоко", 5))
    player.app.enter_demo()
    assert {"doubt", "newer"} <= {row["state"] for row in player.draft()["rows"]}
    player.save()
    player.app.leave_demo()
    assert [row["qty"] for row in player.draft()["rows"]] == [5]
    assert player.have("Яблоко") is None


def test_same_picture_never_brings_spent_or_corrected_items_back(player):
    """Действие не меняет время наблюдения, поэтому время снимка и записи совпадает."""
    image = player.shoot(10, player.see("Яблоко", 5), player.see("Рис", 3))
    player.edit(player.row("Рис"), qty=4)
    other = player.picture(player.see("Яблоко", 5))
    player.save()
    with player.app.store.change("Съедено", "action") as change:
        adjust(player.app, change, {player.key("Яблоко"): 2}, {})
    player.add(image, 10)
    player.add(other, 11)  # тоже снято до траты, но в первый раз в импорт не попало
    assert {row["state"] for row in player.draft()["rows"]} == {"newer"}
    imports.discard(player.app, {})
    assert (player.have("Яблоко"), player.have("Рис")) == (3, 4)


def test_spent_items_stay_spent_even_within_one_millisecond(player, monkeypatch):
    """Кто последним менял запас, решает журнал изменений, а не часы: импорт и трата могут получить одно время."""
    moment = datetime.now(UTC).isoformat(timespec="milliseconds")
    monkeypatch.setattr("petitka.store.utc_now", lambda: moment)
    player.shoot(10, player.see("Яблоко", 5))
    other = player.picture(player.see("Яблоко", 5))
    player.save()
    with player.app.store.change("Съедено", "action") as change:
        adjust(player.app, change, {player.key("Яблоко"): 2}, {})
    player.add(other, 11)
    assert player.row("Яблоко")["state"] == "newer"
    player.app.store.undo(player.app.store.history(1)[0]["id"])
    assert player.row("Яблоко")["state"] == "same"


def test_example_leaves_no_files_behind(player, tmp_path, monkeypatch):
    """Программа завершается через os._exit, поэтому за снимками примера убирает само приложение."""
    system = tmp_path / "temp"
    system.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(system))
    before = {path.name for path in player.app.folder.iterdir()}
    player.app.enter_demo()
    player.shoot(10, player.see("Яблоко", 5))
    assert player.row("Яблоко")
    player.app.close()
    assert not any(system.iterdir()) and {path.name for path in player.app.folder.iterdir()} <= before


def test_later_picture_wins_even_if_the_earlier_one_was_saved_after_it_was_taken(player):
    player.shoot(10, player.see("Яблоко", 5))
    player.save()
    player.shoot(15, player.see("Яблоко", 3))
    player.save()
    assert player.have("Яблоко") == 3


def test_reading_again_keeps_checked_rows(player):
    player.shoot(10, player.see("Яблоко", 5), player.see("Рис", 3))
    player.edit(player.row("Яблоко"), qty=6)
    imports.reread(player.app, {})
    player.wait()
    assert {row["item"]["ru"]: row["qty"] for row in player.draft()["rows"]} == {"Яблоко": 6, "Рис": 3}


@pytest.mark.parametrize(
    "text",
    [
        "5;Яблоко\n3;Рис",
        "Количество\tПредмет\n5\tЯблоко\n3\tРис",
        "1. яблоко 5\n2. рис 3",
        "яблоко (5)\nx3 рис",
        "яблоко\n5\nрис\n3",
        '"яблоко 5, рис 3',
    ],
)
def test_number_belongs_to_the_name_on_its_line(player, text):
    imports.from_text(player.app, {"text": text})
    assert {row["item"]["ru"]: row["qty"] for row in player.draft()["rows"]} == {"Яблоко": 5, "Рис": 3}


@pytest.mark.parametrize("line", ["яблоко, ²", "яблоко " + "9" * 5000, "x" * 200_000])
def test_strange_line_does_not_spoil_the_list(player, line):
    imports.from_text(player.app, {"text": f"{line}\nрис 3"})
    assert player.row("Рис")["qty"] == 3


def test_name_of_two_items_is_a_question(player):
    imports.from_text(player.app, {"text": "бамбук 8"})
    row = player.draft()["rows"][0]
    assert (row["state"], row["item"]["en"]) == ("doubt", "Bamboo Log")
    assert [option["item"]["en"] for option in row["candidates"]] == ["Bamboo"]
    player.edit(row, ok=True)
    player.save()
    assert player.app.store.data("stock", row["item"]["id"]) == {"qty": 8}


def test_file_that_is_not_a_list_is_refused(player):
    with pytest.raises(UserError):
        imports.from_text(player.app, {"text": "\n".join(f"строка журнала {number}" for number in range(50))})
    assert player.draft()["rows"] == []


def test_reader_gives_memory_back_when_pictures_stop(player, monkeypatch):
    closed = []
    monkeypatch.setattr(player.reader, "close", lambda: closed.append(time.monotonic()))
    monkeypatch.setattr(imports, "REST", 0.2)
    player.shoot(0, player.see("Яблоко", 5))
    player.shoot(1, player.see("Рис", 7))
    assert not closed
    end = time.monotonic() + 3
    while not closed and time.monotonic() < end:
        time.sleep(0.02)
    assert len(closed) == 1
