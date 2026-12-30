"""Огород глазами игрока: рост по дням, сбор, схемы под каждый сорт и план дня."""

from datetime import UTC, datetime, timedelta

import pytest

from petitka.app import App
from petitka.catalog import Catalog
from petitka.layouts import Farmer, Grid, Planner, Request, Rules, crown_pairs
from petitka.modules import farm
from petitka.web import UserError

START = datetime(2026, 12, 30, 12, tzinfo=UTC)
TOMATO, WHEAT = "crop.30220", "forage.30215"
TOMATO_SEEDS, WHEAT_SEEDS = "item.30213", "item.30212"


class Clock:
    now = START

    def __call__(self):
        return self.now

    def sleep(self, days: int = 1):
        self.now += timedelta(days=days)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def app(tmp_path, clock):
    app = App(tmp_path, now=clock)
    yield app
    app.close()


@pytest.fixture(scope="module")
def rules():
    return Rules(Catalog.load())


def bed(app, rows=3, cols=4):
    return farm.save_bed(app, {"rows": rows, "cols": cols, "name": "У дома"})["bed"]


def view(app, index=0):
    return farm.state(app, {})["beds"][index]


def paint(app, key, tool, cells, **more):
    return farm.paint(app, {"bed": key, "tool": tool, "cells": cells, **more})


def have(app, item):
    return app.store.data("stock", item).get("qty")


def stock(app, **items):
    with app.store.change("Запас") as change:
        for item, qty in items.items():
            change.put("stock", item.replace("_", "."), {"qty": qty})


def layout(rules, goal, rows=4, cols=6, level=12, **more):
    farmer = more.pop("farmer", None) or Farmer(rules, level=level)
    return Planner(farmer, Request(goal, rows, cols, **more)).plan()


def roles(step, *names):
    return [index for index, spot in enumerate(step["cells"]) if spot and spot["role"] in names]


# Грядки ----------------------------------------------------------------------------------------------


def test_bed_grows_by_itself_and_ripens_on_time(app, clock):
    key = bed(app)
    paint(app, key, "plant", [0, 1], crop="tomato")
    paint(app, key, "plant", [2], crop="wheat")
    assert [cell and cell["left"] for cell in view(app)["cells"][:4]] == [2, 2, 1, None]
    farm.water_all(app, {"bed": key})
    assert view(app)["dry"] == 0
    clock.sleep()
    after = view(app)
    assert after["cells"][2]["ripe"] and not after["cells"][0]["ripe"]
    assert after["ripe"] == 1 and after["dry"] == 2  # за ночь земля высохла, а пшеница созрела
    clock.sleep()
    assert view(app)["ripe"] == 3


def test_new_day_starts_at_six_not_at_midnight(app, clock):
    key = bed(app)
    paint(app, key, "plant", [0], crop="wheat")
    clock.now = datetime(2026, 12, 31, 4, 59, tzinfo=UTC)  # 05:59 на сервере
    assert not view(app)["cells"][0]["ripe"]
    clock.now = datetime(2026, 12, 31, 5, 1, tzinfo=UTC)
    assert view(app)["cells"][0]["ripe"]


def test_forgotten_watering_warns_about_stunted_harvest(app, clock):
    key = bed(app)
    paint(app, key, "plant", [0], crop="wheat")
    clock.sleep()
    cell = view(app)["cells"][0]
    assert cell["missed"] == ["2026-12-30"] and cell["likely"] == "stunted"


def test_harvest_goes_to_bag_and_plant_starts_over(app, clock):
    key = bed(app)
    paint(app, key, "plant", [0, 1], crop="tomato")
    for _ in range(3):
        for _ in range(2):
            farm.water_all(app, {"bed": key})
            clock.sleep()
        farm.harvest(app, {"bed": key})
    assert have(app, TOMATO) == 6
    assert view(app)["plants"] == 0  # три сбора, затем нужны новые семена


def test_one_tap_marks_a_rare_crop_and_keeps_it_as_parent(app, clock):
    key = bed(app)
    paint(app, key, "plant", [0, 1, 2], crop="wheat", age="ripe")
    farm.harvest(app, {"bed": key, "marks": {"0": "plump"}, "keep": [0], "counts": {WHEAT: 5}})
    after = view(app)
    assert after["cells"][0]["grade"] == "plump" and after["cells"][0]["keep"]
    assert after["cells"][1] is None and after["ripe"] == 0
    assert have(app, WHEAT) == 5 and have(app, "forage.30217") is None


def test_dreamcrown_takes_whole_square_and_first_one_is_protected(app, clock):
    key = bed(app, 3, 2)
    paint(app, key, "plant", [2, 3], crop="wheat", age="ripe")
    paint(app, key, "keep", [2], grade="plump")
    paint(app, key, "keep", [3], grade="strange")
    paint(app, key, "plant", [0, 1, 4, 5], crop="wheat")
    farm.water_all(app, {"bed": key})
    clock.sleep()
    farm.harvest(app, {"bed": key, "marks": {"0": "dreamcrown"}})
    assert [cell for cell in view(app)["cells"]] == [None] * 6
    assert have(app, "forage.30218") == 1 and have(app, WHEAT) == 2
    assert app.store.data("keep", "forage.30218") == {"qty": 1}
    assert app.store.data("collect", "forage.30218")["caught"]


def test_harvest_can_be_undone(app, clock):
    key = bed(app)
    paint(app, key, "plant", [0], crop="wheat", age="ripe")
    change = farm.harvest(app, {"bed": key})["change_id"]
    app.store.undo(change)
    assert view(app)["ripe"] == 1 and have(app, WHEAT) is None


def test_player_correction_teaches_regrowth_time(app, clock):
    key = bed(app)
    paint(app, key, "plant", [0, 1], crop="tomato", age="ripe")
    farm.harvest(app, {"bed": key, "cells": [0]})
    clock.sleep()
    paint(app, key, "ripe", [0])
    farm.harvest(app, {"bed": key, "cells": [1]})
    assert view(app)["cells"][1]["need"] == 1


def test_planting_spends_known_seeds_and_leaves_unknown_unknown(app):
    key = bed(app)
    stock(app, item_30212=10)
    paint(app, key, "plant", [0, 1, 2], crop="wheat")
    paint(app, key, "plant", [3], crop="tomato")
    assert have(app, WHEAT_SEEDS) == 7 and have(app, TOMATO_SEEDS) is None


def test_bed_cannot_shrink_over_plants_and_respects_plot_limit(app):
    key = bed(app, 10, 10)
    with pytest.raises(UserError, match="90"):
        paint(app, key, "plant", list(range(91)), crop="wheat")
    paint(app, key, "plant", [99], crop="wheat")
    with pytest.raises(UserError, match="растения"):
        farm.save_bed(app, {"bed": key, "rows": 5, "cols": 5})


def test_fertilizer_waters_and_speed_shortens_growth(app):
    key = bed(app)
    paint(app, key, "plant", [0], crop="tomato")
    paint(app, key, "plant", [1], crop="wheat")
    paint(app, key, "feed", [0], item="item.20082")
    cell = view(app)["cells"][0]
    assert cell["wet"] and cell["need"] == 1
    with pytest.raises(UserError, match="один день"):
        paint(app, key, "feed", [1], item="item.20082")


# Схемы --------------------------------------------------------------------------------------------------


def test_plump_wants_a_block_of_one_crop(rules):
    step = layout(rules, "plump", 5, 5, crop="tomato", seeds=9)["steps"][0]
    spots = roles(step, "grow")
    assert len({spot // 5 for spot in spots}) == len({spot % 5 for spot in spots}) == 3  # квадрат 3 на 3
    assert step["seeds"][0]["qty"] == 9 and step["seeds"][0]["cost"] == 18


def test_strange_never_has_two_equal_neighbours(rules):
    step = layout(rules, "strange", 5, 7, crop="tomato", blocked=frozenset({8, 17}))["steps"][0]
    for index, spot in enumerate(step["cells"]):
        for other in ([index + 1] if index % 7 < 6 else []) + ([index + 7] if index < 28 else []):
            if spot and step["cells"][other] and "crop" in spot and "crop" in step["cells"][other]:
                assert spot["crop"] != step["cells"][other]["crop"]
    assert step["plants"] == 33 and step["cells"][8] == {"role": "block"}


def test_dreamcrown_grows_parents_first_then_two_by_three(rules):
    steps = layout(rules, "dreamcrown", 4, 6, crop="tomato")["steps"]
    assert len(steps) == 2 and steps[1]["later"]
    bed = steps[1]
    (plump,), (strange,) = roles(bed, "plump"), roles(bed, "strange")
    fresh = roles(bed, "new")
    assert len(fresh) == 4 and {bed["cells"][spot]["crop"] for spot in fresh} == {"tomato"}
    for spot in fresh:  # каждый росток стоит с обоими родителями в одном квадрате 2 на 2
        rows, cols = zip(*(divmod(cell, 6) for cell in (plump, strange, spot)), strict=True)
        assert max(rows) - min(rows) == 1 and max(cols) - min(cols) == 1
    assert bed["chance"][0]["any"] == ["15", "28"]


def test_standing_pair_stays_where_it_is(rules):
    standing = {5: {"crop": "wheat", "ripe": True, "grade": "plump"}, 6: {"crop": "wheat", "ripe": True, "grade": "strange"}}
    steps = layout(rules, "dreamcrown", 3, 4, standing=standing)["steps"]
    assert len(steps) == 1 and (roles(steps[0], "plump"), roles(steps[0], "strange")) == ([5], [6])
    assert roles(steps[0], "new") == [1, 2, 9, 10]


def test_two_pairs_share_a_cross_when_space_is_tight():
    grid = Grid(4, 4)
    (cross,) = crown_pairs(grid, grid.full, set(), set(), 0, 2)
    assert len(cross.new) == 8 and len(cross.plump) == len(cross.strange) == 2


def test_low_level_says_what_opens_and_offers_something_now(rules):
    plan = layout(rules, "radiant", level=4, crop="tomato")
    assert plan["locked"]["need"] == 12 and [row["level"] for row in plan["locked"]["path"]] == list(range(5, 13))
    assert plan["steps"][0]["plants"] and plan["steps"][0]["locked"] is None and "6 уровне" in plan["steps"][-1]["locked"]


def test_ready_pair_below_level_six_waits_while_the_rest_grows(rules):
    standing = {5: {"crop": "wheat", "ripe": True, "grade": "plump"}, 6: {"crop": "wheat", "ripe": True, "grade": "strange"}}
    now, later = layout(rules, "dreamcrown", 3, 4, level=5, standing=standing)["steps"]
    assert now["plants"] == 10 and now["locked"] is None and later["locked"]


def test_radiant_surrounds_the_bed_with_matching_colour(rules):
    step = layout(rules, "radiant", 5, 6, crop="tomato", variant="crop.121064")["steps"][-1]
    painted = roles(step, "color")
    assert painted and {step["cells"][spot]["crop"] for spot in painted} == {"eggplant"}  # пурпурный сорт любит фиолетовое
    assert any("18%" in text for text in step["why"])


def test_modes_choose_different_crops_and_effort(rules):
    counts = {"item.120025": 5}
    farmer = Farmer(
        rules,
        level=12,
        counts=counts,
        collected={"forage.30217"},
        prices={"crop.120054": 48},
        wanted=[{"crop": "corn", "grade": "regular", "qty": 7, "why": "Нужно для блюда."}],
    )
    assert layout(rules, "plump", farmer=farmer, mode="collection")["crop"]["key"] == "rice"
    assert layout(rules, "plump", farmer=farmer, mode="profit")["crop"]["key"] == "pineapple"
    assert layout(rules, "regular", farmer=farmer, mode="recipes")["steps"][0]["seeds"][0]["qty"] == 3  # 7 штук за 3 сбора
    easy = layout(rules, "plump", farmer=farmer, mode="easy")["steps"][0]
    assert easy["plants"] == 9 and easy["fertilizer"] is None and easy["harvests"] == 3


def test_odds_come_from_the_tables(rules):
    assert rules.odds("tomato", 2) == {"stunted": 0, "regular": 92, "rare": 4, "top": 4}
    assert rules.odds("wheat", 1, quality=True)["rare"] == 15
    assert rules.odds("tomato", 1)["stunted"] == 50


# План дня -------------------------------------------------------------------------------------------------


def saved_scheme(app, **query):
    return farm.save_scheme(app, {"query": {"goal": "plump", "crop": "wheat", "rows": 3, "cols": 3, **query}, "step": 0})["bed"]


def card(app, kind):
    return next((row for row in app.day().cards if row.module == "farm" and row.kind == kind and not row.done), None)


def test_scheme_buys_seeds_then_plants_in_one_tap(app):
    stock(app, item_30212=5)
    key = saved_scheme(app)
    waiting = card(app, "plant")
    assert waiting.blocked and waiting.needs == [{"id": WHEAT_SEEDS, "qty": 4, "why": "Посадка: Грядка 1"}]
    assert app.day().stock.free(WHEAT_SEEDS) == 0
    stock(app, item_30212=9)
    farm.sow(app, {"bed": key})
    assert view(app)["plants"] == 9 and have(app, WHEAT_SEEDS) == 0
    assert card(app, "plant") is None and card(app, "water").title == "Полить: Грядка 1, 9 растений"


def test_plan_marks_watering_and_harvest(app, clock):
    key = bed(app)
    paint(app, key, "plant", [0, 1], crop="wheat")
    assert card(app, "water").id == f"water:{key}" and card(app, "water").daily
    app.complete(f"water:{key}")
    assert card(app, "water") is None
    paint(app, key, "plant", [2], crop="wheat")
    assert card(app, "water") is not None  # вторая посадка за день тоже ждёт воды
    clock.sleep()
    app.complete(f"harvest:{key}")
    assert have(app, WHEAT) == 2 and have(app, "forage.30214") == 1  # третью полить забыли
    assert app.store.get("stock", WHEAT).confidence < 0.8  # сорт и количество записаны по расчёту, а не со слов игрока


def test_goal_dish_tells_what_to_grow(app):
    with app.store.change("Цель") as change:
        change.put("goal", "a", {"type": "crop", "id": "forage.30217", "qty": 2})
    assert card(app, "plant").route == "/farm/plan/plump/wheat"
    plan = farm.layout(app, {"goal": "plump", "mode": "recipes"})
    assert plan["crop"]["key"] == "wheat" and "цель" in plan["crop_why"]


def test_plan_is_fast_with_a_full_farm(app):
    import time

    for _ in range(3):
        paint(app, bed(app, 5, 6), "plant", list(range(30)), crop="tomato")
    ctx = app.day().ctx
    started = time.perf_counter()
    farm.plan(ctx, ctx.stock())
    assert time.perf_counter() - started < 0.06
