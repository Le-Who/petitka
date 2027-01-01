"""Экспедиции и коллекции: что видит игрок в советах, как записывается улов и пожертвования."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from petitka.app import App
from petitka.catalog import Catalog
from petitka.modules import travel
from petitka.web import UserError

NOON, NIGHT = datetime(2026, 12, 30, 12, tzinfo=UTC), datetime(2026, 12, 30, 20, tzinfo=UTC)
VISIT = "donate:gallery:1"
SNOWSPRING, LAKE, BAMBOO = "islet.snowspring-islet", "islet.lakeheart-islet", "islet.night-bamboo-islet"
H83, T31 = "hexia-h83", "taffeh-t31"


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


def target(app, place, key):
    return next(row for row in travel.place_card(app, {"id": place})["targets"] if row["item"]["id"] == key)


def home_target(app, key):
    return target(app, "home", key)


def mark_all(app, **marks):
    """Одна и та же отметка у всех существ справочника."""
    with app.store.change("тест") as change:
        for key, item in app.catalog.items.items():
            if item["kind"] == "critter":
                change.put("collect", key, marks)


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


def test_rain_creature_waits_for_rain_because_the_calendar_has_none(start):
    app = start()
    key = find(app, weather=["rain"])
    assert (home_target(app, key)["state"], home_target(app, key)["when"]) == ("off", "нужен дождь")
    travel.set_weather(app, {"sky": "rain"})
    assert home_target(app, key)["state"] == "now"


@pytest.mark.parametrize("now", [NOON, NIGHT, datetime(2027, 7, 1, 12, tzinfo=UTC)])
def test_featured_creatures_of_an_islet_are_never_ruled_out(start, now):
    """Игра сама показывает их на экране островка, а время суток там своё и от часов планеты не зависит."""
    app = start(now)
    for zone in travel.ZONES:
        travel.set_zone(app, {"id": zone, "open": True, "late": True})
    assert not [
        (name, row["item"]["ru"], row["when"])
        for name in travel.islet_places(app.catalog)
        for row in travel.place_card(app, {"id": name})["targets"]
        if row["state"] == "off"
    ]


def test_doubtful_conditions_on_islets_stay_a_question(start):
    app = start()
    flangetail, scarab = app.catalog.by_name("Common Flangetail"), app.catalog.by_name("White Scarab Beetle")
    row = target(app, "islet.ashen-ore-islet", flangetail)
    assert (row["state"], row["when"]) == ("maybe", "если идёт дождь")
    row = target(app, "islet.snowfield-islet", scarab)  # на островках H84 обещаны все 48 видов, а правило говорит о лете
    assert (row["state"], row["when"]) == ("maybe", "по справочнику летом")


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
    advice, best = app.day().card(f"trip:{travel.SNOW_ZONE}"), travel.place_card(app, {"id": travel.SNOW_ZONE})["best"]
    assert best[0]["ru"] in advice.why[0]
    assert not any("неизвестно" in line for line in advice.why)  # островки зоны постоянные: travel.random
    travel.set_map(app, {"islet": LAKE, "on": True})
    travel.set_map(app, {"islet": SNOWSPRING, "on": True})
    assert {row["id"] for row in travel.board(app, {})["rows"]} == {"home", LAKE, SNOWSPRING}
    assert app.day().card(f"trip:{travel.SNOW_ZONE}") is None and app.day().card(f"trip:{LAKE}")
    travel.set_map(app, {"clear": True})
    assert app.day().card(f"trip:{travel.SNOW_ZONE}")


def test_zone_is_worth_its_best_islet(start):
    """Островки постоянные, и лодку к любому из них ведёт сам игрок, поэтому среднее по зоне ничего не значит."""
    app = start()
    travel.set_zone(app, {"id": travel.SNOW_ZONE, "open": True})
    mark_all(app, caught=True, donated=True)
    flounder = app.catalog.by_name("Павлинья камбала")  # в этой зоне живёт только на одном островке
    travel.mark(app, {"ids": [flounder], "field": "caught", "value": False})
    best = travel.place_card(app, {"id": travel.SNOW_ZONE})["best"]
    assert best[0]["id"] == "islet.islet-of-paths" and best[1]["value"] == 0
    assert app.day().card(f"trip:{travel.SNOW_ZONE}").value == best[0]["value"]


def test_late_islets_appear_after_eight_landings_or_a_tap(start):
    app = start()
    travel.set_zone(app, {"id": "hexia-h83", "open": True})
    assert len(travel.place_card(app, {"id": "hexia-h83"})["best"]) == 8
    travel.set_zone(app, {"id": "hexia-h83", "late": True})
    assert len(travel.place_card(app, {"id": "hexia-h83"})["best"]) == 12


def test_zone_reasons_count_the_same_creatures_as_its_tiles(start):
    app = start()
    travel.set_zone(app, {"id": H83, "open": True})
    mark_all(app, caught=True, donated=False)
    zone = travel.place_card(app, {"id": H83})
    ready = sum(row["state"] == "now" for row in zone["targets"])
    assert ready > zone["best"][0]["count"]
    assert any(f"не отдано Морзу: {ready} вид" in line for line in zone["why"])


def test_creatures_without_a_known_islet_are_named_in_their_zone(start):
    app = start()
    travel.set_zone(app, {"id": H83, "open": True})
    crab = app.catalog.by_name("Мангровый краб")
    assert crab in [item["id"] for item in travel.place_card(app, {"id": H83})["unplaced"]]
    assert crab not in [item["id"] for item in travel.place_card(app, {"id": T31})["unplaced"]]
    put(app, "collect", crab, {"caught": True, "donated": True})
    assert crab not in [item["id"] for item in travel.place_card(app, {"id": H83})["unplaced"]]


def test_missing_plant_raises_its_islet_and_is_named(start):
    app = start()
    plant = next(key for key in app.catalog.islets[BAMBOO]["specialties"] if app.catalog.items[key].get("sub") == "wild")
    before = travel.place_card(app, {"id": BAMBOO})
    travel.mark(app, {"ids": [plant], "field": "caught", "value": False})
    after = travel.place_card(app, {"id": BAMBOO})
    assert after["value"] > before["value"] and any(app.catalog.name(plant) in line for line in after["why"])
    put(app, "stock", plant, {"qty": 1})
    assert travel.place_card(app, {"id": BAMBOO})["value"] == before["value"]


@pytest.mark.parametrize(
    ("material", "islet"),
    [
        ("Iron Ore", "islet.ashen-ore-islet"),
        ("Bamboo Log", BAMBOO),
        ("Ginkgo Wood", "islet.autumnbreeze-islet"),
        ("Dracaena Wood", "islet.nightshore-islet"),
        ("Cactus Fiber", "islet.cactus-islet"),
        ("Frostpine Wood", SNOWSPRING),
    ],
)
def test_goal_material_raises_the_islet_and_explains_why(start, material, islet):
    """В справочнике у островка записано дерево, а для дела нужна древесина с него."""
    app = start()
    for chosen in (LAKE, islet):
        travel.set_map(app, {"islet": chosen, "on": True})
    key = app.catalog.by_name(material)
    before = app.day().card(f"trip:{islet}").value
    put(app, "goal", "g", {"type": "item", "id": key, "qty": 2})
    card = app.day().card(f"trip:{islet}")
    assert card.value > before and f"Нужно: {app.catalog.name(key)}. Ваша цель, нужно 2" in card.why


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


def test_without_anchors_the_free_walk_comes_first(start):
    app = start()
    travel.set_zone(app, {"id": H83, "open": True})
    mark_all(app, caught=False)
    with app.store.change("тест") as change:  # дома ничего не осталось, нужное есть только на островках
        for key in travel.home_creatures(app.catalog, "hexia"):
            change.put("collect", key, {"caught": True, "donated": True})
    assert [row["id"] for row in travel.board(app, {})["rows"]] == [H83, "home"]
    put(app, "stock", travel.ANCHOR, {"qty": 0})
    rows = travel.board(app, {})["rows"]
    assert [row["id"] for row in rows] == ["home", H83] and "якоря" in rows[1]["blocked"] and not rows[0]["blocked"]


def test_catch_is_saved_even_if_the_anchor_was_not_recorded(start):
    app = start()
    travel.set_map(app, {"islet": LAKE, "on": True})
    put(app, "stock", travel.ANCHOR, {"qty": 0})
    key = app.catalog.islets[LAKE]["creatures"][0]
    travel.landed(app, {"place": LAKE, "caught": {key: 1}})
    assert app.store.data("collect", key)["caught"] and app.store.data("stock", travel.ANCHOR)["qty"] == 0


def test_night_walk_is_offered_after_the_day_walk(start):
    app = start()
    travel.landed(app, {"place": "home", "caught": {}})
    assert app.day().card("trip:home").done and travel.board(app, {})["rows"][0]["done"]
    app._now = lambda: NIGHT
    card = next(card for card in app.day().sections["travel"].cards if card.data.get("place") == "home")
    assert not card.done and not travel.board(app, {})["rows"][0]["done"]
    travel.landed(app, {"place": "home", "caught": {}})
    assert app.day().card(card.id).done
    app._now = lambda: datetime(2026, 12, 31, 4, tzinfo=UTC)  # 05:00 на сервере: те же сутки и та же ночь
    assert app.day().card(card.id).done


def test_last_day_of_the_snow_season_and_the_day_after(start):
    last, after = start(datetime(2027, 2, 21, 12, tzinfo=UTC)), start(datetime(2027, 2, 22, 12, tzinfo=UTC))
    for app in (last, after):
        travel.set_zone(app, {"id": travel.SNOW_ZONE, "open": True})
    before, later = (travel.place_card(app, {"id": travel.SNOW_ZONE}) for app in (last, after))
    assert before["why"][0] == "Снежный сезон кончится меньше чем через сутки" and before["meet"] and before["season"] == "on"
    assert "закончился" in later["why"][0] and not later["meet"] and later["season"] == "over"
    for app, page in ((last, before), (after, later)):  # в плане дня этот срок тоже виден
        assert page["why"][0] in app.day().card(f"trip:{travel.SNOW_ZONE}").why


def test_companion_is_somebody_the_player_has_met(start):
    app = start()
    put(app, "neighbor", "neighbor.11", {"home": False})  # случайное нажатие при первом запуске
    assert not travel.crew(app, "ore")
    put(app, "neighbor", "neighbor.11", {"home": False, "bond": 2})
    assert [person["id"] for person in travel.crew(app, "ore")] == ["neighbor.11"]


def test_updated_catalogue_with_surprises_keeps_the_plan(start):
    """Исчезли существо, находка и целая зона, появился новый тип островка, в календаре погоды строка без дат."""
    app = start()
    data = json.loads(json.dumps(app.catalog.data))
    data["islets"] = [row for row in data["islets"] if row["zone"] != travel.SNOW_ZONE]
    data["islets"][0]["type"] = "brand-new"
    gone = data["islets"][0]["creatures"][0]
    for key in (gone, data["islets"][0]["specialties"][0]):
        del data["items"][key]
    calendar = next(part for part in data["tables"]["weather"]["sections"] if part["id"] == "winter-calendar")
    calendar["rows"].insert(0, {"dates": "TBA"})
    data["meta"]["built_at"] = "2027-03-01T00:00:00+00:00"
    for zone in travel.ZONES:
        travel.set_zone(app, {"id": zone, "open": True})
    travel.set_map(app, {"islet": SNOWSPRING, "on": True})
    put(app, "collect", gone, {"caught": True})
    put(app, "stock", gone, {"qty": 1})
    app.catalog = Catalog(data, "updated")
    assert "travel" not in app.day().broken and travel.place_card(app, {"id": data["islets"][0]["id"]})["targets"]
    assert {row["id"] for row in travel.board(app, {})["rows"]} == {"home", H83, T31}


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


@pytest.mark.parametrize(("day", "snow"), [((2026, 12, 30), 100), ((2027, 1, 1), 100), ((2027, 1, 2), 22)])
def test_snow_forecast_follows_the_calendar(start, day, snow):
    app = start(datetime(*day, 12, tzinfo=UTC))
    assert travel.forecast(app.catalog, app.clock()) == {"snow": snow, "rain": 0}


def test_calendar_says_nothing_about_other_seasons(start):
    """Календарь составлен для зимы. Весной дождь возможен, обещать сухой день нельзя."""
    app = start(datetime(2027, 7, 1, 12, tzinfo=UTC))
    assert travel.forecast(app.catalog, app.clock()) is None and travel.board(app, {})["forecast"] is None


def test_catch_sheet_offers_every_islet_of_the_zone(start):
    """Высадок записано мало, но игрок мог открыть все 12 островков без Петитки."""
    app = start()
    travel.set_zone(app, {"id": T31, "open": True})
    view = travel.place_card(app, {"id": T31})
    known = {place.id for place in travel.islet_places(app.catalog).values() if place.zone == T31}
    assert view["rest"] and {row["id"] for row in view["best"]} | {row["id"] for row in view["rest"]} == known
    travel.set_zone(app, {"id": T31, "late": True})
    assert travel.place_card(app, {"id": T31})["rest"] == []


def test_gallery_total_matches_the_game(start):
    gallery = travel.collection(start(), {"group": "fish"})["gallery"]
    assert (gallery["total"], gallery["donated"]) == (317, 0)


def test_now_lists_only_reachable_creatures_and_puts_missing_first(start):
    day, night = start(NOON), start(NIGHT)
    owl, always = find(day, hours=[[18, 6]]), find(day)

    def rows(app):
        return {row["id"]: row for row in travel.catch_now(app, {})["rows"]}

    assert owl not in rows(day)
    assert rows(night)[owl]["when"] == "до 06:00"
    assert rows(day)[always]["where"] == ["Ваша планета"] and rows(day)[always]["missing"]
    travel.mark(day, {"ids": [always], "field": "caught", "value": True})
    assert not rows(day)[always]["missing"]
    order = [row["missing"] for row in travel.catch_now(day, {})["rows"]]
    assert order == sorted(order, reverse=True)
    before = set(rows(day))
    put(day, "zone", H83, {"open": True, "late": True})
    opened = rows(day)
    assert before < set(opened)
    assert any("Ваша планета" not in row["where"] for row in opened.values())
