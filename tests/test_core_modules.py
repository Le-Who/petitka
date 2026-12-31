"""«Сегодня», сумка и настройки: отметки, выбор под время, защита запаса, копии, очистка."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime

import pytest

from petitka import news
from petitka.app import SETTINGS, App
from petitka.catalog import Catalog
from petitka.modules import bag, settings, today
from petitka.plan import Card, adjust, pick
from petitka.web import UserError


def card(name: str, value: float, minutes: float, **more) -> Card:
    return Card(name, "kitchen", more.pop("kind", "cook"), name, ["причина"], minutes, value, "/kitchen", **more)


def test_short_time_takes_the_best_per_minute():
    now, later = pick([card("долго", 90, 15), card("быстро", 40, 2), card("средне", 50, 5)], 10)
    assert {row.id for row in now} == {"быстро", "средне"}
    assert [row.id for row in later] == ["долго"]


def test_daily_chance_goes_before_an_equal_one():
    now, later = pick([card("когда угодно", 50, 6), card("сгорит", 50, 6, daily=True)], 10)
    assert [row.id for row in now] == ["сгорит"]
    assert [row.id for row in later] == ["когда угодно"]


def test_talk_and_gift_of_one_person_stay_together():
    rows = [
        card("разговор", 50, 1, kind="talk", person="neighbor.11"),
        card("подарок", 80, 9, kind="gift", person="neighbor.11"),
        card("суп", 60, 4),
    ]
    now, later = pick(rows, 5)
    assert [row.id for row in now] == ["суп"]
    assert {row.id for row in later} == {"разговор", "подарок"}


def test_free_play_shows_everything_that_can_be_done():
    now, later = pick(
        [card("есть", 10, 60), card("нечем", 99, 1, blocked="Не хватает риса"), card("сделано", 99, 1, done=True)], None
    )
    assert [row.id for row in now] == ["есть"]
    assert later == []


def first_gift(app):
    gift = next(row for row in app.day().cards if row.kind == "gift" and row.spend and not row.blocked)
    item, qty = next(iter(gift.spend.items()))
    return gift, item, qty, app.store.data("stock", item)["qty"]


def test_unticking_returns_what_was_spent_even_after_other_actions(app):
    app.enter_demo()
    gift, item, qty, before = first_gift(app)
    change_id = today.done(app, {"id": gift.id})["change_id"]
    with app.store.change("Ещё одно дело", "action") as change:
        adjust(app, change, {}, {item: 4})
    today.undone(app, {"id": gift.id})
    assert app.store.data("stock", item)["qty"] == before + 4
    assert not app.day().ctx.is_done(gift.id)
    assert app.store.undo(change_id)["status"] == "already", "вторая отмена того же дела вернула бы предмет дважды"


def test_a_fresh_count_is_trusted_more_than_an_undo(app):
    app.enter_demo()
    gift, item, qty, before = first_gift(app)
    today.done(app, {"id": gift.id})
    with app.store.change("Пересчёт", observed_at="2026-12-30T12:00:00+00:00") as change:
        change.put("stock", item, {"qty": 7})
    today.undone(app, {"id": gift.id})
    assert app.store.data("stock", item)["qty"] == 7
    assert not app.day().ctx.is_done(gift.id)


def test_an_action_does_not_make_an_old_count_fresh(app):
    app.enter_demo()
    gift, item, qty, before = first_gift(app)
    seen = app.store.get("stock", item)
    today.done(app, {"id": gift.id})
    after = app.store.get("stock", item)
    assert (after.observed_at, after.source, after.data["qty"]) == (seen.observed_at, seen.source, before - qty)


def test_unticking_after_a_restored_backup_keeps_everything_else(app):
    """Отметка из копии принадлежит изменению «Восстановление». Отменять его целиком нельзя."""
    apple = app.catalog.by_name("Яблоко")
    for body in ({"id": "neighbor.1010", "home": True},):
        today.resident(app, body)
    bag.set_count(app, {"id": apple, "qty": 3})
    today.done(app, {"id": "gift:neighbor.1010"})
    content = settings.backup(app, {}).content
    settings.wipe(app, {})
    settings._restore(app, content)
    today.undone(app, {"id": "gift:neighbor.1010"})
    assert app.store.data("stock", apple)["qty"] == 3
    assert app.store.data("neighbor", "neighbor.1010")["home"] is True


def test_sample_planet_cannot_wipe_or_replace_real_data(app):
    bag.set_count(app, {"id": app.catalog.by_name("Яблоко"), "qty": 5})
    content = settings.backup(app, {}).content
    app.enter_demo()
    with pytest.raises(UserError):
        settings.wipe(app, {})
    with pytest.raises(UserError):
        settings._restore(app, content)
    app.leave_demo()
    assert app.store.data("stock", app.catalog.by_name("Яблоко"))["qty"] == 5


def test_same_card_cannot_be_ticked_twice(app):
    app.enter_demo()
    gift = next(row for row in app.day().cards if row.kind == "talk")
    today.done(app, {"id": gift.id})
    with pytest.raises(UserError):
        today.done(app, {"id": gift.id})


def test_shopping_tick_lasts_until_the_next_day(app):
    app.enter_demo()
    row = today.shopping_view(app)[0]
    today.got(app, {"key": row["key"], "on": True})
    assert next(other for other in today.shopping_view(app) if other["key"] == row["key"])["got"]
    today.got(app, {"key": row["key"], "on": False})
    assert not any(other["got"] for other in today.shopping_view(app))


def test_one_broken_section_leaves_the_rest_of_the_plan(app, monkeypatch):
    app.enter_demo()

    def broken(ctx, stock):
        raise RuntimeError("ошибка в расчёте")

    monkeypatch.setattr(app.modules["kitchen"], "plan", broken)
    app._day = None
    answer = today.plan(app, {"minutes": "0"})
    assert answer["broken"] == ["kitchen"]
    assert {row["module"] for row in answer["now"]} >= {"neighbors", "travel", "farm"}


def test_protected_stock_is_visible_on_the_item_card(app):
    apple = app.catalog.by_name("Яблоко")
    bag.set_count(app, {"id": apple, "qty": 5})
    bag.keep(app, {"id": apple, "qty": 2})
    assert app.day().stock.free(apple) == 3
    bag.keep(app, {"id": apple, "qty": None})
    assert app.day().stock.free(apple) == 0
    bag.keep(app, {"id": apple, "qty": 0})
    assert app.day().stock.free(apple) == 5


def test_every_catalogue_item_has_a_card(app):
    for key in app.catalog.items:
        assert bag.item_card(app, {"id": key})["item"]["ru"]


def test_start_over_clears_progress_but_keeps_settings_and_can_be_undone(app):
    app.save_settings(chef_level=7)
    bag.set_count(app, {"id": app.catalog.by_name("Яблоко"), "qty": 5})
    today.use_code(app, {"code": "PETIT", "used": True})
    with app.store.change("Новый вид записи") as change:
        change.put("что-то новое", "ключ", {"поле": 1})
    change_id = settings.wipe(app, {})["change_id"]
    assert app.store.kinds() == ["settings"] or all(not app.store.all(kind) for kind in app.store.kinds() if kind != "settings")
    assert app.settings()["chef_level"] == 7
    assert list((app.folder / "backups").glob("перед очисткой*.petitka"))
    app.store.undo(change_id)
    assert app.store.data("stock", app.catalog.by_name("Яблоко"))["qty"] == 5


def test_backup_moves_to_another_computer(app, tmp_path):
    from petitka.app import App

    bag.set_count(app, {"id": app.catalog.by_name("Яблоко"), "qty": 5})
    copy = settings.backup(app, {})
    other = App(tmp_path / "другой")
    file = tmp_path / copy.name
    file.write_bytes(copy.content)
    settings.restore(other, file, {})
    assert other.store.data("stock", other.catalog.by_name("Яблоко"))["qty"] == 5
    other.close()


def test_sample_planet_never_touches_real_data(app):
    bag.set_count(app, {"id": app.catalog.by_name("Яблоко"), "qty": 5})
    before = app.own_store.export()["records"]
    settings.switch_demo(app, {"on": True})
    for row in [row for row in app.day().cards if not row.blocked and not row.done][:6]:
        if not app.day().card(row.id) or app.day().card(row.id).done:
            continue
        today.done(app, {"id": row.id})
    settings.switch_demo(app, {"on": False})
    assert app.own_store.export()["records"] == before


def test_timers_are_in_the_future_and_events_are_not_over(app):
    app.enter_demo()
    answer = today.game_now(app, {})
    assert answer["timers"] == sorted(answer["timers"], key=lambda row: row["at"])
    now = app.clock().now
    assert all(datetime.fromisoformat(row["at"]) > now for row in answer["timers"])
    assert all(row["until"] is None or datetime.fromisoformat(row["until"]) > now for row in news.events(app))
    assert now == datetime(2026, 12, 30, 11, 0, tzinfo=UTC)


def repacked(content: bytes, edit) -> bytes:
    """Та же копия с испорченными записями."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        packet = json.loads(archive.read("petitka.json"))
    edit(packet["records"])
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("petitka.json", json.dumps(packet))
    return out.getvalue()


def spoil(kind: str, **fields):
    def edit(records: list) -> None:
        row = next(row for row in records if row["kind"] == kind)
        row["data"] = {**row["data"], **fields} if fields else {}

    return edit


@pytest.mark.parametrize(
    "fields",
    [
        {"server": []},
        {"server": "mars"},
        {"minutes": "двадцать"},
        {"theme": []},
        {"hotkey": []},
        {"region": {"x": 0}},
        {"compact_buttons": "да"},
        {"farm_level": 99},
    ],
)
def test_wrong_setting_in_a_copy_gives_way_to_the_usual_one(app, fields):
    """Из-за одной испорченной настройки игрок не теряет планету и не остаётся с приложением, которое не запускается."""
    bag.set_count(app, {"id": app.catalog.by_name("Яблоко"), "qty": 3})
    app.save_settings(server="asia", minutes=30, onboarded=True)
    settings._restore(app, repacked(settings.backup(app, {}).content, spoil("settings", **fields)))
    expected = {"server": "asia", "minutes": 30, "onboarded": True, **{key: SETTINGS[key] for key in fields}}
    assert {key: app.settings()[key] for key in expected} == expected
    with pytest.raises(UserError):
        app.save_settings(**fields)


@pytest.mark.parametrize("edit", [spoil("done"), lambda records: records.append(records[0])])
def test_copy_that_would_break_the_app_is_refused(app, edit):
    apple = app.catalog.by_name("Яблоко")
    app.save_settings(server="asia", minutes=30, onboarded=True)
    today.resident(app, {"id": "neighbor.1010", "home": True})
    bag.set_count(app, {"id": apple, "qty": 3})
    today.done(app, {"id": "gift:neighbor.1010"})
    content = repacked(settings.backup(app, {}).content, edit)
    before = app.own_store.export()["records"]
    with pytest.raises(UserError):
        settings._restore(app, content)
    assert [(row["kind"], row["key"], row["data"]) for row in app.own_store.export()["records"]] == [
        (row["kind"], row["key"], row["data"]) for row in before
    ]
    assert today.plan(app, {})["clock"]["server"] == "asia"


def test_locked_backup_folder_does_not_stop_the_start(app, monkeypatch):
    bag.set_count(app, {"id": app.catalog.by_name("Яблоко"), "qty": 5})

    def locked(target):
        raise PermissionError("занято антивирусом")

    monkeypatch.setattr(app.own_store, "backup", locked)
    settings.daily_copy(app)


@pytest.mark.parametrize("cut", [0, 5, 2000, -8])
def test_half_downloaded_catalogue_is_ignored(tmp_path, cut):
    from petitka.catalog import BUNDLED, Catalog

    whole = BUNDLED.read_bytes()
    broken = tmp_path / "catalog.json.gz"
    broken.write_bytes(whole[:cut])
    assert Catalog.load(broken).origin == "bundled"


def test_minutes_on_the_screen_go_on_within_an_hour(tmp_path):
    from petitka.app import App

    now = [datetime(2026, 12, 30, 11, 2, tzinfo=UTC)]
    core = App(tmp_path, now=lambda: now[0])
    first = core.day()
    now[0] = datetime(2026, 12, 30, 11, 41, tzinfo=UTC)
    assert core.day() is first
    assert today.plan(core, {})["clock"]["local"].startswith("2026-12-30T12:41")
    core.close()


def test_click_on_an_outdated_card_spends_nothing(app):
    """Окно показывало яблоко, а план тем временем предложил другой подарок."""
    app.enter_demo()
    gift, item, _, before = first_gift(app)
    shown = today.card_view(app, gift)
    bag.keep(app, {"id": item, "qty": None})
    now = app.day().card(gift.id)
    assert now is None or now.spend != gift.spend
    with pytest.raises(UserError):
        today.done(app, {"id": gift.id, "seen": shown["stamp"]})
    assert app.store.data("stock", item)["qty"] == before
    assert gift.id not in app.day().ctx.done
    bag.keep(app, {"id": item, "qty": 0})
    today.done(app, {"id": gift.id, "seen": shown["stamp"]})
    assert gift.id in app.day().ctx.done


def test_card_without_materials_cannot_be_ticked(app):
    app.enter_demo()
    blocked = next(card for card in app.day().cards if card.blocked)
    with pytest.raises(UserError, match="Пока не получится"):
        today.done(app, {"id": blocked.id})


def test_catch_is_not_undone_while_its_fish_is_given_away(app):
    fish = app.catalog.by_name("Белый амур")
    bag.set_count(app, {"id": fish, "qty": 0})
    with app.store.change("Поездка", "action") as trip:
        adjust(app, trip, {}, {fish: 1})
    with app.store.change("Подарок Морзу", "action") as given:
        adjust(app, given, {fish: 1}, {})
    with pytest.raises(UserError, match="уже потрачено: Белый амур"):
        today.undo(app, {"change_id": trip.id})
    today.undo(app, {"change_id": given.id})
    today.undo(app, {"change_id": trip.id})
    assert app.store.data("stock", fish) == {"qty": 0}


@pytest.mark.parametrize(("recount", "expected"), [(None, 3), (13, 13)])
def test_unticking_after_moving_to_a_new_computer(app, tmp_path, recount, expected):
    """В копии нет журнала изменений. Подарок возвращается, но свежий пересчёт важнее."""
    apple = app.catalog.by_name("Яблоко")
    app.save_settings(onboarded=True)
    today.resident(app, {"id": "neighbor.1010", "home": True})
    bag.set_count(app, {"id": apple, "qty": 3})
    today.done(app, {"id": "gift:neighbor.1010"})
    assert app.store.data("stock", apple) == {"qty": 2}
    other = App(tmp_path / "новый", now=lambda: app.clock().now)
    settings._restore(other, settings.backup(app, {}).content)
    if recount:
        bag.set_count(other, {"id": apple, "qty": recount})
    today.undone(other, {"id": "gift:neighbor.1010"})
    assert other.store.data("stock", apple) == {"qty": expected}
    assert not other.day().ctx.done
    other.close()


# Страницы одного предмета: без его имени в запросе они и должны отвечать отказом.
NEED_QUERY = {
    ("bag", "/item"),
    ("farm", "/layout"),
    ("farm", "/rare"),
    ("flowers", "/colour"),
    ("flowers", "/plot"),
    ("imports", "/crop"),
    ("imports", "/preview"),
    ("kitchen", "/dish"),
    ("market", "/history"),
    ("neighbors", "/dinner"),
    ("neighbors", "/person"),
    ("travel", "/place"),
}
GHOSTS = {
    "stock": {"qty": 7},
    "keep": {"qty": 2},
    "collect": {"caught": True, "donated": None, "stars": None},
    "recipe": {"known": True, "skill": 2, "picks": {"0": "crop.ghost"}},
    "price": {"price": 90, "until": "2027-01-01T11:00:00+00:00"},
    "flower": {"plants": 3, "reserve": None, "harvests": 0, "harvested": None},
    "bed": {
        "name": "Старая",
        "rows": 1,
        "cols": 2,
        "order": 9,
        "cells": [
            None,
            {"crop": "ghost", "from": "2026-12-28", "need": 3, "cut": 0, "wet": [], "seen": "2026-12-28", "item": "ghost.1"},
        ],
    },
    "plot": {
        "name": "Старый",
        "rows": 1,
        "cols": 2,
        "cells": ["ghost.1", ""],
        "pairs": [],
        "planted": None,
        "watered": None,
        "created": "2026-12-28",
    },
}


def test_things_missing_from_a_new_catalogue_break_nothing(app):
    """После обновления справочника предмет мог исчезнуть. Запас виден, его можно исправить, остальные разделы работают."""
    app.enter_demo()
    with app.store.change("Записи о том, чего больше нет") as change:
        for kind, data in GHOSTS.items():
            change.put(kind, "ghost.1", data)
        for kind in today.GOAL_TYPES:
            change.put("goal", f"ghost-{kind}", {"type": kind, "id": "ghost.1", "qty": 1})
        change.put("neighbor", "neighbor.ghost", {"home": True, "bond": 3, "memo": True})
    assert app.day().broken == []
    today.plan(app, {})
    for name, module in app.modules.items():
        for (method, path), handler in module.router.handlers.items():
            if method == "GET" and (name, path) not in NEED_QUERY:
                assert handler(app, {}) is not None, f"/{name}{path}"
    row = next(row for row in bag.listing(app, {})["rows"] if row["id"] == "ghost.1")
    assert (row["qty"], row["group"]) == (7, "gone")
    assert bag.item_card(app, {"id": "ghost.1"})["item"]["qty"] == 7
    bag.set_count(app, {"id": "ghost.1", "qty": None})
    assert app.store.get("stock", "ghost.1") is None


def test_item_dropped_by_an_update_keeps_its_name(app):
    apple = app.catalog.by_name("Яблоко")
    fresh = {**app.catalog.data, "items": {key: item for key, item in app.catalog.items.items() if key != apple}}
    assert Catalog(fresh, "updated").brief(apple)["ru"] == "Яблоко"


def test_partial_undo_names_what_stayed(app):
    rice, apple = app.catalog.by_name("Рис"), app.catalog.by_name("Яблоко")
    with app.store.change("Два запаса") as first:
        first.put("stock", rice, {"qty": 5})
        first.put("stock", apple, {"qty": 3})
    with app.store.change("Пересчёт риса") as later:
        later.put("stock", rice, {"qty": 7})
    answer = today.undo(app, {"change_id": first.id})
    assert "Рис" in answer["note"]
    assert "Яблоко" not in answer["note"]
    assert app.store.data("stock", rice)["qty"] == 7
    assert app.store.get("stock", apple) is None


def test_refused_undo_can_be_tried_again(app):
    rice = app.catalog.by_name("Рис")
    with app.store.change("Рис: 5") as first:
        first.put("stock", rice, {"qty": 5})
    with app.store.change("Рис: 8") as second:
        second.put("stock", rice, {"qty": 8})
    with pytest.raises(UserError, match="изменились позже"):
        today.undo(app, {"change_id": first.id})
    today.undo(app, {"change_id": second.id})
    today.undo(app, {"change_id": first.id})
    assert app.store.get("stock", rice) is None


def test_search_finds_neighbours_and_forgives_a_typo(app):
    assert [person["id"] for person in bag.search(app, {"q": "манн", "people": "1"})["people"]] == [
        key for key, person in app.catalog.neighbors.items() if person["ru"] == "Манна"
    ]
    assert app.catalog.by_name("Помидор") in [item["id"] for item in bag.search(app, {"q": "помидорр"})["items"]]


def test_any_item_card_offers_a_goal(app):
    names = {"Помидор": "crop", "Томатный суп с рыбой": "dish", "Белая лилия": "flower", "Тиляпия": "critter", "Бамбук": "item"}
    for name, kind in names.items():
        key = app.catalog.by_name(name)
        assert key, name
        assert bag.item_card(app, {"id": key})["goal"]["type"] == kind, name
        today.add_goal(app, {"type": kind, "id": key, "qty": 2})
        assert bag.item_card(app, {"id": key})["goal"]["qty"] == 2
    app.day()


def test_season_events_end_with_the_season(app):
    ends = {row["id"]: row for row in news.events(app)}
    season = ends["season-of-snowfall"]
    assert season["last"] == "2027-02-22"
    assert season["until"].startswith("2027-02-21T21:59")
