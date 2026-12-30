"""Экспедиции и коллекции: что видит игрок в советах, как записывается улов и пожертвования."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from petitka.app import App
from petitka.modules import travel
from petitka.web import UserError

NOON, NIGHT = datetime(2026, 12, 30, 12, tzinfo=UTC), datetime(2026, 12, 30, 20, tzinfo=UTC)
VISIT = "donate:gallery:1"
SNOWSPRING, LAKE = "islet.snowspring-islet", "islet.lakeheart-islet"


@pytest.fixture
def start(tmp_path):
    apps = []

    def make(now=NOON):
        app = App(tmp_path / str(len(apps)), now=lambda: now)
        apps.append(app)
        travel.set_planet(app, {"planet": "hexia"})
        return app

    yield make
    for app in apps:
        app.close()


def put(app, kind, key, data):
    with app.store.change("тест") as change:
        change.put(kind, key, data)


def find(app, **wanted):
    """Первое существо своей планеты Хэся с таким единственным правилом появления."""
    for key, item in app.catalog.items.items():
        rules = item.get("spawn") or []
        if len(rules) == 1 and "hexia" in rules[0]["biomes"] and rules[0] == {"biomes": rules[0]["biomes"], **wanted}:
            return key
    raise AssertionError("нет такого существа")


def home_target(app, key):
    return next(row for row in travel.place_card(app, {"id": "home"})["targets"] if row["item"]["id"] == key)


def test_night_creature_waits_for_18_and_is_marked_until_06(start):
    day, night = start(NOON), start(NIGHT)
    key = find(day, hours=[[18, 6]])
    assert (home_target(day, key)["state"], home_target(day, key)["when"]) == ("later", "с 18:00")
    assert (home_target(night, key)["state"], home_target(night, key)["when"]) == ("now", "до 06:00")


def test_snow_creature_is_conditional_until_weather_is_set(start):
    app = start()
    key = find(app, seasons=["winter"], weather=["snow"])
    assert (home_target(app, key)["state"], home_target(app, key)["when"]) == ("maybe", "если идёт снег")
    travel.set_weather(app, {"sky": "snow"})
    assert home_target(app, key)["state"] == "now"
    travel.set_weather(app, {"sky": "clear"})
    assert (home_target(app, key)["state"], home_target(app, key)["when"]) == ("off", "нужен снег")


def test_summer_creature_is_out_of_season(start):
    app = start()
    target = home_target(app, find(app, seasons=["spring", "summer"]))
    assert (target["state"], target["when"]) == ("off", "появится весной и летом")


def test_unknown_creature_is_not_called_uncaught(start):
    app = start()
    card = app.day().card("trip:home")
    assert "Не отмечено" in card.why[0] and not any("не поймано" in line for line in card.why)
    key = card.items[0]["id"]
    travel.mark(app, {"ids": [key], "field": "caught", "value": False})
    card = app.day().card("trip:home")
    assert card.items[0]["id"] == key and app.catalog.name(key) in card.why[0]


def test_islets_are_ranked_by_zone_until_the_map_is_marked(start):
    app = start()
    assert [row["id"] for row in travel.board(app, {})["rows"]] == ["home"]
    travel.set_zone(app, {"id": travel.SNOW_ZONE, "open": True})
    assert "неизвестно" in app.day().card(f"trip:{travel.SNOW_ZONE}").why[0]
    travel.set_map(app, {"islet": LAKE, "on": True})
    travel.set_map(app, {"islet": SNOWSPRING, "on": True})
    assert {row["id"] for row in travel.board(app, {})["rows"]} == {"home", LAKE, SNOWSPRING}
    assert app.day().card(f"trip:{travel.SNOW_ZONE}") is None and app.day().card(f"trip:{LAKE}")
    travel.set_map(app, {"clear": True})
    assert app.day().card(f"trip:{travel.SNOW_ZONE}")


def test_late_islets_appear_after_eight_landings_or_a_tap(start):
    app = start()
    travel.set_zone(app, {"id": "hexia-h83", "open": True})
    assert len(travel.place_card(app, {"id": "hexia-h83"})["best"]) == 8
    travel.set_zone(app, {"id": "hexia-h83", "late": True})
    assert len(travel.place_card(app, {"id": "hexia-h83"})["best"]) == 12


def test_goal_material_raises_the_islet_and_explains_why(start):
    app = start()
    for islet in (LAKE, "islet.night-bamboo-islet"):
        travel.set_map(app, {"islet": islet, "on": True})
    bamboo = app.catalog.by_name("Бамбук")
    assert bamboo in app.catalog.islets["islet.night-bamboo-islet"]["specialties"]
    before = app.day().card("trip:islet.night-bamboo-islet").value
    put(app, "goal", "g", {"type": "item", "id": bamboo, "qty": 2})
    card = app.day().card("trip:islet.night-bamboo-islet")
    assert card.value > before and any("Бамбук" in line and "цель" in line for line in card.why)


def test_catch_is_recorded_without_claiming_a_donation(start):
    app = start()
    travel.set_map(app, {"islet": LAKE, "on": True})
    put(app, "stock", travel.ANCHOR, {"qty": 2})
    key = app.catalog.islets[LAKE]["creatures"][0]
    answer = travel.landed(app, {"place": LAKE, "caught": {key: 2}})
    assert app.store.data("collect", key) == {"caught": True}
    assert app.store.data("stock", key)["qty"] == 2 and app.store.data("stock", travel.ANCHOR)["qty"] == 1
    assert app.store.data("zone", "hexia-h83")["landed"] == [LAKE]
    travel.landed(app, {"place": LAKE, "caught": {key: 1}})
    assert app.store.data("stock", key)["qty"] == 3 and app.store.data("stock", travel.ANCHOR)["qty"] == 0
    app.store.undo(answer["change_id"])


def test_trip_can_be_undone_completely(start):
    app = start()
    key = travel.place_card(app, {"id": "home"})["targets"][0]["item"]["id"]
    answer = travel.landed(app, {"place": "home", "caught": {key: 1}})
    assert app.day().card("trip:home").done
    app.store.undo(answer["change_id"])
    assert not app.store.get("collect", key) and not app.store.get("stock", key) and not app.day().card("trip:home").done


def test_bad_catch_changes_nothing(start):
    app = start()
    with pytest.raises(UserError):
        travel.landed(app, {"place": "home", "caught": {"critter.0": 1}})
    assert not app.day().card("trip:home").done


def test_known_lack_of_anchors_blocks_the_landing(start):
    app = start()
    travel.set_map(app, {"islet": LAKE, "on": True})
    assert app.day().card(f"trip:{LAKE}").blocked is None
    put(app, "stock", travel.ANCHOR, {"qty": 0})
    assert "якоря" in app.day().card(f"trip:{LAKE}").blocked


def test_first_specimen_is_held_for_mors(start):
    app = start()
    salmon, carp = app.catalog.by_name("Лосось"), app.catalog.by_name("Белый амур")
    put(app, "stock", salmon, {"qty": 1})
    put(app, "stock", carp, {"qty": 3})
    put(app, "collect", carp, {"caught": True, "donated": True})
    day = app.day()
    assert day.card(VISIT).spend == {salmon: 1} and day.card(VISIT).data["unsure"] == [salmon]
    assert day.stock.free(salmon) == 0
    app.complete(VISIT)
    assert app.store.data("collect", salmon) == {"donated": True} and app.store.data("stock", salmon)["qty"] == 0


def test_specimen_mors_did_not_take_stays_in_the_bag(start):
    app = start()
    salmon = app.catalog.by_name("Лосось")
    put(app, "stock", salmon, {"qty": 1})
    app.complete(VISIT, {"already": [salmon]})
    assert app.store.data("collect", salmon)["donated"] is True and app.store.data("stock", salmon)["qty"] == 1


def test_new_catch_after_the_visit_offers_another_one(start):
    app = start()
    put(app, "stock", app.catalog.by_name("Лосось"), {"qty": 1})
    app.complete(VISIT)
    carp = app.catalog.by_name("Белый амур")
    put(app, "stock", carp, {"qty": 1})
    assert travel.donate_visit(app).spend == {carp: 1} and not travel.donate_visit(app).done


def test_errand_of_the_day_is_named_in_the_advice(start):
    app = start()
    travel.set_map(app, {"islet": LAKE, "on": True})
    travel.set_errand(app, {"goal": "Fish on an Islet", "on": True})
    rows = {row["id"]: row for row in travel.board(app, {})["rows"]}
    assert any("Порыбачьте на островке" in line for line in rows[LAKE]["why"])
    assert not any("Порыбачьте" in line for line in rows["home"]["why"])


def test_protected_specimen_is_not_offered_to_mors(start):
    app = start()
    salmon = app.catalog.by_name("Лосось")
    put(app, "stock", salmon, {"qty": 1})
    put(app, "keep", salmon, {"qty": None})
    assert travel.donate_visit(app) is None


def test_three_marks_do_not_leak_into_each_other(start):
    app = start()
    key = app.catalog.by_name("Лосось")

    def row():
        return next(row for row in travel.collection(app, {"group": "fish"})["rows"] if row["id"] == key)

    assert (row()["caught"], row()["donated"], row()["qty"]) == (None, None, None)
    travel.add_to_bag(app, {"id": key})
    assert (row()["caught"], row()["donated"], row()["qty"]) == (None, None, 1)
    travel.mark(app, {"ids": [key], "field": "donated", "value": True})
    assert (row()["caught"], row()["donated"]) == (None, True)


def test_mark_all_shown_is_one_undo(start):
    app = start()
    keys = [row["id"] for row in travel.collection(app, {"group": "bug"})["rows"]]
    answer = travel.mark(app, {"ids": keys, "field": "caught", "value": True})
    assert travel.collection(app, {"group": "bug"})["groups"][1]["caught"] == 96
    app.store.undo(answer["change_id"])
    assert not app.store.all("collect")


def test_only_creatures_can_be_donated(start):
    app = start()
    with pytest.raises(UserError):
        travel.mark(app, {"ids": [app.catalog.by_name("Яблоко")], "field": "donated", "value": True})


@pytest.mark.parametrize(("day", "snow"), [((12, 30), 100), ((1, 1), 100), ((1, 2), 22), ((7, 1), 0)])
def test_snow_forecast_follows_the_calendar(start, day, snow):
    assert travel.forecast(start().catalog, datetime(2026, *day).date()) == {"snow": snow}


def test_gallery_total_matches_the_game(start):
    gallery = travel.collection(start(), {"group": "fish"})["gallery"]
    assert (gallery["total"], gallery["donated"]) == (317, 0)
