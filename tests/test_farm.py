"""Огород глазами игрока: рост по дням, сбор, схемы под каждый сорт и план дня."""

from datetime import UTC, datetime, timedelta
from itertools import permutations, product

import pytest

from petitka.app import App
from petitka.catalog import Catalog
from petitka.layouts import GOALS, MODES, Farmer, Planner, Request, Rules
from petitka.modules import farm
from petitka.plan import Section
from petitka.web import UserError

START = datetime(2026, 12, 30, 12, tzinfo=UTC)
TOMATO, WHEAT = "crop.30220", "forage.30215"
TOMATO_SEEDS, WHEAT_SEEDS = "item.30213", "item.30212"
YIELD, QUALITY, SPEED = "item.20080", "item.20081", "item.20082"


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


def parents(plump, strange, crop="tomato"):
    """Спелые родители на своих клетках, в виде для генератора."""
    grades = dict.fromkeys(plump, "plump") | dict.fromkeys(strange, "strange")
    return {cell: {"crop": crop, "ripe": True, "grade": grade} for cell, grade in grades.items()}


def grow_parent(app, key, cell, grade, crop="tomato"):
    paint(app, key, "plant", [cell], crop=crop, age="ripe")
    paint(app, key, "keep", [cell], grade=grade)


def ripen(app, clock, key, days=2):
    for _ in range(days):
        farm.water_all(app, {"bed": key})
        clock.sleep()


def save(app, step=0, **query):
    return farm.save_scheme(app, {"query": query, "step": step})["bed"]


def update_catalog(app, crops):
    """Справочник обновился, и список культур в нём другой."""
    data = app.catalog.data
    meta = data["meta"] | {"built_at": data["meta"]["built_at"] + "+"}
    app.catalog = Catalog(data | {"meta": meta, "farm": crops}, "updated")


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


def test_fertilizer_leaves_the_bag_and_returns_after_a_correction(app):
    key = bed(app)
    stock(app, item_20081=5)
    paint(app, key, "plant", [0, 1], crop="tomato")
    paint(app, key, "feed", [0, 1], item=QUALITY)
    assert have(app, QUALITY) == 3
    paint(app, key, "feed", [0], item=YIELD)
    assert have(app, QUALITY) == 4 and have(app, YIELD) is None  # сколько было «Крупноплода», неизвестно


def test_speed_on_the_second_day_does_not_ripen_at_once(app, clock):
    key = bed(app)
    paint(app, key, "plant", [0], crop="tomato")
    clock.sleep()
    paint(app, key, "feed", [0], item=SPEED)
    assert not view(app)["cells"][0]["ripe"] and view(app)["cells"][0]["left"] == 1


def test_crop_lost_by_an_update_comes_back_with_its_progress(app, clock):
    key, crops = bed(app, 1, 3), app.catalog.data["farm"]
    paint(app, key, "plant", [0, 1], crop="corn")
    clock.sleep()
    before = view(app)["cells"]
    update_catalog(app, [crop for crop in crops if crop["key"] != "corn"])
    paint(app, key, "plant", [2], crop="wheat")
    with pytest.raises(UserError, match="растения"):
        farm.save_bed(app, {"bed": key, "rows": 1, "cols": 1})
    assert view(app)["plants"] == 1 and app.day().broken == []
    update_catalog(app, crops)
    assert view(app)["cells"][:2] == before[:2] and view(app)["plants"] == 3


def test_new_crop_works_before_its_tables_arrive(app):
    crops = app.catalog.data["farm"]
    update_catalog(app, [crop | {"key": "yam", "ru": "Ямс", "en": "Yam"} if crop["key"] == "tomato" else crop for crop in crops])
    key = bed(app)
    paint(app, key, "plant", [0], crop="yam")
    assert view(app)["cells"][0]["odds"]["regular"] == 92 and app.day().broken == []
    assert farm.layout(app, {"goal": "radiant", "crop": "yam"})["steps"]


def test_fertilizer_waters_and_speed_shortens_growth(app):
    key = bed(app)
    paint(app, key, "plant", [0], crop="tomato")
    paint(app, key, "plant", [1], crop="wheat")
    paint(app, key, "feed", [0], item=SPEED)
    cell = view(app)["cells"][0]
    assert cell["wet"] and cell["need"] == 1
    with pytest.raises(UserError, match="один день"):
        paint(app, key, "feed", [1], item=SPEED)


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


def test_chess_admits_equal_neighbours_that_already_grow(rules):
    tomato = {"crop": "tomato", "ripe": False, "grade": None}
    step = layout(rules, "strange", 3, 4, crop="tomato", standing=dict.fromkeys((0, 1, 2, 3), tomato))["steps"][0]
    assert any("уже растёт такая же культура" in text for text in step["why"])
    assert not any("нет одинаковых" in text for text in step["why"])


def test_standing_pair_stays_where_it_is(rules):
    steps = layout(rules, "dreamcrown", 3, 4, standing=parents([5], [6], "wheat"))["steps"]
    assert len(steps) == 1 and (roles(steps[0], "plump"), roles(steps[0], "strange")) == ([5], [6])
    assert roles(steps[0], "new") == [1, 2, 9, 10]


def promising(step):
    """Ростки, у которых в одном квадрате 2 на 2 стоят наливной, удивительный и второй росток."""
    cells, cols, found = step["cells"], step["cols"], set()
    for corner in (top * cols + left for top in range(step["rows"] - 1) for left in range(cols - 1)):
        square = [corner, corner + 1, corner + cols, corner + cols + 1]
        if sorted(cells[spot]["role"] if cells[spot] else "" for spot in square) == ["new", "new", "plump", "strange"]:
            found |= {spot for spot in square if cells[spot]["role"] == "new"}
    return len(found)


@pytest.mark.parametrize(
    ("rows", "cols", "plump", "strange", "best"),
    [(2, 2, 1, 1, 2), (2, 3, 1, 1, 4), (3, 3, 2, 1, 6), (3, 3, 1, 2, 6), (3, 4, 2, 2, 8), (4, 4, 2, 2, 8)],
)
def test_ready_parents_give_the_most_chances_wherever_they_grew(rules, rows, cols, plump, strange, best):
    """best найден полным перебором. Родителей можно пересадить, поэтому место, где они выросли, ничего не решает."""
    places = list(permutations(range(rows * cols), plump + strange))
    for spots in places[:: len(places) // 25 + 1]:
        standing = parents(spots[:plump], spots[plump:])
        (step,) = layout(rules, "dreamcrown", rows, cols, standing=standing)["steps"]
        assert promising(step) == len(roles(step, "new")) == step["chance"][0]["plants"] == best, spots


def test_parents_in_the_corners_are_told_to_move(rules):
    (step,) = layout(rules, "dreamcrown", 2, 3, standing=parents([0], [5]))["steps"]
    assert "пересадите" in step["why"][0]
    (step,) = layout(rules, "dreamcrown", 2, 3, standing=parents([1], [4]))["steps"]
    assert "пересадите" not in step["why"][0]


def test_low_level_says_what_opens_and_offers_something_now(rules):
    plan = layout(rules, "radiant", level=4, crop="tomato")
    assert plan["locked"]["need"] == 12 and [row["level"] for row in plan["locked"]["path"]] == list(range(5, 13))
    assert plan["steps"][0]["plants"] and plan["steps"][0]["locked"] is None and "6 уровне" in plan["steps"][-1]["locked"]


def test_ready_pair_below_level_six_waits_while_the_rest_grows(rules):
    pair, carrot = parents([5], [6], "wheat"), {"crop": "carrot", "ripe": False, "grade": None}
    now, later = layout(rules, "dreamcrown", 3, 4, level=5, standing=pair)["steps"]
    assert now["plants"] == 10 and now["locked"] is None and later["locked"]
    now, later = layout(rules, "dreamcrown", 3, 4, level=5, standing=pair | dict.fromkeys(range(4), carrot))["steps"]
    assert now["plants"] == 6 and roles(now, "stay") == [0, 1, 2, 3, 5, 6]  # ради обычного урожая морковь не выкапываем


def test_radiant_surrounds_the_bed_with_matching_colour(rules):
    step = layout(rules, "radiant", 5, 6, crop="tomato", variant="crop.121064")["steps"][-1]
    painted = roles(step, "color")
    assert painted and {step["cells"][spot]["crop"] for spot in painted} == {"eggplant"}  # пурпурный сорт любит фиолетовое
    assert any("18%" in text for text in step["why"])


def test_colour_ring_is_drawn_only_where_it_helps(rules):
    """Зелёные соседи усиливают сразу три раскраски пшеницы, поэтому доля нужной от них не растёт."""
    step = layout(rules, "radiant", 5, 6, crop="wheat", variant="forage.121057")["steps"][-1]
    assert not roles(step, "color") and any("цветные соседи не нужны" in text for text in step["why"])


def test_ring_uses_a_crop_of_one_colour_and_keeps_the_dates_of_the_main_one(rules):
    step = layout(rules, "radiant", 5, 6, crop="carrot", variant="crop.none")["steps"][-1]
    ring = {step["cells"][spot]["crop"] for spot in roles(step, "color")}
    assert ring and "melon" not in ring  # дыня и зелёная, и жёлтая
    step = layout(rules, "radiant", 5, 6, crop="wheat", variant="forage.121058")["steps"][-1]
    assert {step["cells"][spot]["crop"] for spot in roles(step, "color")} == {"tomato"}
    assert (step["days"], step["waterings"], step["harvests"]) == (1, 1, 1)  # помидор вокруг растёт дольше


def test_lone_plant_is_not_promised_a_rare_crop(rules):
    for goal in ("plump", "strange"):
        step = layout(rules, goal, crop="tomato", seeds=1)["steps"][0]
        assert step["chance"] == [] and "без соседей" in step["why"][0]


def test_pair_counts_only_plants_that_have_a_chance(rules):
    step = layout(rules, "dreamcrown", 4, 6, crop="tomato")["steps"][0]
    crops = {divmod(index, 6): spot["crop"] for index, spot in enumerate(step["cells"]) if spot}
    beside = [
        {crops.get(place) for place in ((row - 1, col), (row + 1, col), (row, col - 1), (row, col + 1))} - {None}
        for (row, col), crop in crops.items()
        if crop == "tomato"
    ]
    same, other = sum("tomato" in near for near in beside), sum(bool(near - {"tomato"}) for near in beside)
    assert [(row["grade"], row["plants"]) for row in step["chance"]] == [("plump", same), ("strange", other)]


@pytest.mark.parametrize("level", range(13))
def test_every_level_gets_a_step_for_today_with_seeds_in_reach(rules, level):
    for goal, mode in product(GOALS, MODES):
        plan = layout(rules, goal, level=level, mode=mode)
        step = plan["steps"][0]
        assert step["plants"] and not step["locked"] and not step["later"]
        assert all(rules.seed_level.get(row["item"]["id"], 1) <= max(1, level) for row in step["seeds"])
        assert "даёт 1 сбор" not in plan["crop_why"]


def test_recipes_get_seeds_for_the_sum_of_needs_and_hear_what_did_not_fit(rules):
    needs = [("corn", 4, "Для супа."), ("corn", 5, "Для рагу."), ("tomato", 30, "Для пиццы.")]
    wanted = [{"crop": crop, "grade": "regular", "qty": qty, "why": why} for crop, qty, why in needs]
    farmer = Farmer(rules, level=12, wanted=wanted)
    step = layout(rules, "regular", farmer=farmer, mode="recipes")["steps"][0]
    assert {row["crop"]: row["qty"] for row in step["seeds"]} == {"corn": 3, "tomato": 10}  # каждая посадка даёт 3 сбора
    step = layout(rules, "regular", 2, 5, farmer=farmer, mode="recipes")["steps"][0]
    assert step["plants"] == 10 and any("не хватило: помидор" in text for text in step["why"])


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
    return save(app, **{"goal": "plump", "crop": "wheat", "rows": 3, "cols": 3, **query})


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


def test_unknown_seeds_are_a_question_not_an_expense(app):
    saved_scheme(app)
    waiting = card(app, "plant")
    assert waiting.spend == {} and waiting.blocked is None and any("неизвестно" in text for text in waiting.why)


def test_other_crop_planted_by_hand_leaves_the_scheme(app):
    key = saved_scheme(app)
    paint(app, key, "plant", [0], crop="tomato")
    farm.sow(app, {"bed": key})
    assert view(app)["cells"][0]["crop"] == "tomato" and view(app)["plants"] == 9 and card(app, "plant") is None


def test_one_bed_leads_from_seeds_to_dreamcrown(app, clock):
    """Главный путь: пара растёт, остаётся на грядке, новые ростки встают рядом, первая попытка не удаётся."""
    app.save_settings(farm_level=7)
    key = save(app, goal="dreamcrown", crop="tomato", rows=4, cols=6)
    farm.sow(app, {"bed": key})
    ripen(app, clock, key)
    farm.harvest(app, {"bed": key, "marks": {"7": "plump", "4": "strange"}, "keep": [7, 4]})
    assert view(app)["pair"]["state"] == "here" and card(app, "plant") is None

    save(app, goal="dreamcrown", bed=key)
    before = view(app)
    change = farm.sow(app, {"bed": key})["change_id"]
    assert view(app)["plants"] == 24 and not view(app)["scheme"]["todo"]
    app.store.undo(change)
    assert view(app) == before
    farm.sow(app, {"bed": key})

    ripen(app, clock, key)
    farm.harvest(app, {"bed": key})
    assert view(app)["pair"]["state"] == "here" and not view(app)["scheme"]["todo"]
    ripen(app, clock, key)
    sprout = roles(app.store.data("bed", key)["scheme"], "new")[0]
    farm.harvest(app, {"bed": key, "marks": {str(sprout): "dreamcrown"}})
    assert have(app, "crop.30223") == 1
    assert view(app)["pair"] is None and view(app)["scheme"] is None  # пара ушла в сказочный урожай


def test_parents_from_two_beds_meet_on_one(app):
    here, there = bed(app, 2, 3), bed(app, 2, 3)
    grow_parent(app, here, 0, "plump")
    grow_parent(app, there, 5, "strange")
    assert [view(app, index)["pair"]["state"] for index in (0, 1)] == ["apart", "apart"]
    save(app, goal="dreamcrown", bed=here)
    change = farm.sow(app, {"bed": here})["change_id"]
    assert [view(app, index)["plants"] for index in (0, 1)] == [6, 0]
    app.store.undo(change)
    assert [view(app, index)["plants"] for index in (0, 1)] == [1, 1]


def test_ripe_plants_in_the_way_are_picked_first(app):
    key = bed(app, 2, 3)
    grow_parent(app, key, 1, "plump")
    grow_parent(app, key, 4, "strange")
    paint(app, key, "plant", [0], crop="carrot", age="ripe")
    save(app, goal="dreamcrown", bed=key)
    assert card(app, "plant") is None
    with pytest.raises(UserError, match="соберите спелое"):
        farm.sow(app, {"bed": key})
    farm.harvest(app, {"bed": key})
    farm.sow(app, {"bed": key})
    assert view(app)["plants"] == 6 and {cell["crop"] for cell in view(app)["cells"]} == {"tomato"}


def test_only_a_step_for_today_goes_to_the_bed(app):
    key = bed(app, 3, 4)
    query = {"goal": "dreamcrown", "crop": "wheat", "bed": key}
    assert [step["later"] for step in farm.layout(app, query)["steps"]] == [False, True, True]  # место одно, шаги по очереди
    with pytest.raises(UserError, match="нечего сажать"):
        save(app, 1, **query)
    app.save_settings(farm_level=5)
    grow_parent(app, key, 5, "plump", "wheat")
    grow_parent(app, key, 6, "strange", "wheat")
    with pytest.raises(UserError, match="нечего сажать"):
        save(app, 1, **query)


def test_plot_limit_counts_every_bed(app):
    for _ in range(2):
        paint(app, bed(app, 5, 8), "plant", list(range(40)), crop="corn")
    key = saved_scheme(app)
    paint(app, bed(app), "plant", list(range(8)), crop="corn")
    with pytest.raises(UserError, match="90"):
        app.complete(card(app, "plant").id)
    assert view(app, 2)["id"] == key and view(app, 2)["plants"] == 0
    (step,) = farm.layout(app, {"goal": "plump", "crop": "tomato", "rows": 4, "cols": 6})["steps"]
    assert step["plants"] == 2 and "35" in step["limit"]
    paint(app, key, "plant", [0, 1], crop="corn")
    plan = farm.layout(app, {"goal": "plump", "crop": "tomato", "rows": 4, "cols": 6})
    assert plan["steps"] == [] and "90" in plan["full"]


def test_today_shows_when_the_beds_ripen(app):
    for crop in ("tomato", "tomato", "wheat"):
        paint(app, bed(app), "plant", [0], crop=crop)
    rows = app.day().sections["farm"].data["timers"]
    assert {row["at"][:10]: row["title"] for row in rows} == {
        "2026-12-31": "Созреет: У дома",
        "2027-01-01": "Созреет: У дома и ещё 1 грядка",
    }


def test_scheme_reminds_of_fertilizer_only_on_the_day_of_planting(app, clock):
    key = saved_scheme(app, crop="tomato")
    farm.sow(app, {"bed": key})
    assert any("«Суперкачество» × 9" in text for text in card(app, "water").why)
    ripen(app, clock, key, 1)
    assert not any("«Суперкачество»" in text for text in card(app, "water").why)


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


def test_recipes_do_not_count_what_is_promised_to_others(app, monkeypatch):
    """Вся пшеница обещана соседу, поэтому для блюда её надо вырастить."""

    def promise(ctx, stock):
        stock.claim(WHEAT, 6, "neighbors", "Просьба")
        return Section()

    monkeypatch.setattr(app.modules["neighbors"], "plan", promise)
    stock(app, forage_30215=6)
    with app.store.change("Цель") as change:
        change.put("goal", "a", {"type": "dish", "id": "recipe.2010505", "qty": 3})  # «Солнечная лапша», 2 пшеницы на порцию
    step = farm.layout(app, {"goal": "regular", "mode": "recipes"})["steps"][0]
    assert [(row["crop"], row["qty"]) for row in step["seeds"]] == [("wheat", 6)]


def test_plan_is_fast_with_a_full_farm(app):
    import time

    for _ in range(3):
        paint(app, bed(app, 5, 6), "plant", list(range(30)), crop="tomato")
    ctx = app.day().ctx
    started = time.perf_counter()
    farm.plan(ctx, ctx.stock())
    assert time.perf_counter() - started < 0.06
