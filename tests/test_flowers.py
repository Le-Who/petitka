"""Цветы: цепочки, клумбы, полив, новые кусты и предупреждения глазами игрока."""

from datetime import UTC, datetime, timedelta

import pytest

from petitka.app import App
from petitka.breeding import BARE, BLOCK, PATH, Bed, Garden, arrange, survey
from petitka.catalog import Catalog
from petitka.modules import flowers
from petitka.modules.today import add_goal
from petitka.web import UserError

WHITE, YELLOW, TEAL = "forage.50195", "forage.50197", "forage.50304"
GOLDEN, MAUVE, BLACK = "forage.56200", "forage.56201", "forage.56202"
WHITE_SEED, TEAL_SEED = "item.30244", "item.30253"
STARLACE = "forage.56216"
START = datetime(2026, 12, 30, 12, tzinfo=UTC)


class Clock:
    now = START

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def app(tmp_path, clock):
    app = App(tmp_path, now=clock)
    yield app
    app.close()


@pytest.fixture(scope="module")
def garden():
    return Garden(Catalog.load())


def own(app, **counts):
    for colour, qty in counts.items():
        flowers.save_plants(app, {"id": globals()[colour], "plants": qty})


def stock(app, **counts):
    with app.store.change("Сумка") as change:
        for item, qty in counts.items():
            change.put("stock", globals()[item], {"qty": qty})


def planted(app, pair=(WHITE, YELLOW), rows=4, cols=6):
    draft = {"name": "Лилии", "rows": rows, "cols": cols, "cells": [BARE] * (rows * cols), "pairs": [list(pair)]}
    cells = flowers.arrange_plot(app, draft)["cells"]
    return flowers.save_plot(app, {**draft, "cells": cells, "plant": True})["id"]


def cards(app):
    return {card.id: card for card in app.day().cards if card.module == "flowers"}


def test_chain_starts_from_what_already_grows(garden):
    fresh = garden.routes(BLACK, {})[0]
    assert [step.result for step in fresh.steps] == [MAUVE, BLACK]
    assert fresh.generations == 2
    ready = garden.routes(BLACK, {MAUVE: 2})[0]
    assert [step.result for step in ready.steps] == [BLACK]


def test_one_plant_is_not_enough_for_a_same_colour_pair(garden):
    assert [step.result for step in garden.routes(BLACK, {MAUVE: 1})[0].steps] == [MAUVE, BLACK]


def test_shorter_chain_comes_first_and_the_alternative_stays(garden):
    routes = garden.routes(STARLACE, {})
    assert [len(route.steps) for route in routes] == [3, 4]


def test_every_bred_colour_has_a_chain_to_known_sources(garden):
    for colour in garden.pairs:
        for route in garden.routes(colour, {}):
            assert all(garden.source(parent) in ("shop", "islet", "breed") for parent in route.needs), colour


def test_petunia_colours_without_known_pairs_say_unknown(app):
    lavender = next(key for key in app.catalog.flowers if app.catalog.name(key) == "Лавандовая петуния")
    page = flowers.colour_page(app, {"id": lavender})
    assert page["source"] == "unknown" and page["routes"] == []


def test_seeds_to_buy_have_a_price_and_bag_is_counted(app):
    stock(app, TEAL_SEED=4)
    row = flowers.colour_page(app, {"id": BLACK})["routes"][0]["shop"][0]
    assert (row["qty"], row["buy"], row["cost"], row["currency"]) == (10, 6, 12, "Монетка")


def test_colours_no_shop_sells_are_dug_up_on_islets(app):
    route = flowers.colour_page(app, {"id": STARLACE})["routes"][0]
    assert route["shop"] == []
    assert {row["islet"]["grade"] for row in route["dig"]} == {"обычный", "редкий"}


@pytest.mark.parametrize("size", [(2, 2), (4, 6), (5, 10), (12, 12), (20, 20)])
def test_layout_pairs_every_plant_and_leaves_room_and_access(garden, size):
    rows, cols = size
    view = survey(arrange(Bed(rows, cols, [BARE] * (rows * cols)), [(WHITE, YELLOW)], garden), garden)
    assert view.pairs and view.sprouts and not view.lonely and not view.unreachable


def test_layout_keeps_paths_and_obstacles(garden):
    cells = [BARE] * 60
    cells[3], cells[14], cells[24] = BLOCK, PATH, PATH
    bed = arrange(Bed(6, 10, cells), [(WHITE, YELLOW)], garden)
    assert (bed.cells[3], bed.cells[14], bed.cells[24]) == (BLOCK, PATH, PATH)


def test_layout_shares_the_plot_between_two_pairs(garden):
    bed = arrange(Bed(6, 10, [BARE] * 60), [(WHITE, YELLOW), (TEAL, TEAL)], garden)
    assert set(survey(bed, garden).results) == {GOLDEN, MAUVE}


def test_layout_never_uses_more_plants_than_there_are(garden):
    bed = arrange(Bed(6, 8, [BARE] * 48), [(WHITE, YELLOW)], garden, {WHITE: 4, YELLOW: 3})
    counts = survey(bed, garden).counts
    assert counts[WHITE] <= 4 and counts[YELLOW] <= 3 and counts.total() >= 6


def test_path_between_parents_breaks_the_pair_and_corners_do_not_count(garden):
    assert survey(Bed(1, 5, [BARE, WHITE, PATH, YELLOW, BARE]), garden).pairs == 0
    corners = survey(Bed(2, 2, [WHITE, BARE, BARE, YELLOW]), garden)
    assert (corners.pairs, corners.diagonal) == (0, 1)


def test_sprouts_need_bare_ground(garden):
    view = survey(Bed(1, 4, [PATH, WHITE, YELLOW, BLOCK]), garden)
    assert view.pairs == 1 and view.active == 0 and not view.sprouts


def test_watering_resets_on_the_next_game_day_and_the_plot_stays(app, clock):
    key = planted(app)
    assert not cards(app)[f"water:{key}"].done
    flowers.water_plot(app, {"id": key})
    assert cards(app)[f"water:{key}"].done and flowers.plot(app, {"id": key})["watered"]
    clock.now += timedelta(days=1)
    assert not cards(app)[f"water:{key}"].done and not flowers.plot(app, {"id": key})["watered"]


def test_undo_of_watering_brings_the_card_back(app):
    key = planted(app)
    app.store.undo(flowers.water_plot(app, {"id": key})["change_id"])
    assert not cards(app)[f"water:{key}"].done and not flowers.plot(app, {"id": key})["watered"]


def test_wanted_sprout_adds_a_plant_and_closes_the_goal(app):
    add_goal(app, {"type": "flower", "id": GOLDEN})
    key = planted(app)
    cell = int(next(iter(flowers.plot(app, {"id": key})["report"]["sprouts"])))
    copy = flowers.sprout(app, {"id": key, "cell": cell, "colour": WHITE})
    assert not copy["goal_closed"] and app.store.all("goal")
    free = int(next(iter(flowers.plot(app, {"id": key})["report"]["sprouts"])))
    done = flowers.sprout(app, {"id": key, "cell": free, "colour": GOLDEN})
    assert done["goal_closed"] and not app.store.all("goal")
    assert flowers.plants(app)[GOLDEN] == 1
    app.store.undo(done["change_id"])
    assert app.store.all("goal") and GOLDEN not in flowers.plants(app)


def test_cut_flowers_and_garden_plants_are_counted_apart(app):
    stock(app, GOLDEN=2)
    own(app, GOLDEN=3)
    flowers.harvest(app, {"id": GOLDEN, "qty": 1})
    page = flowers.colour_page(app, {"id": GOLDEN})["item"]
    assert (page["plants"], page["cut"], page["harvests"]) == (3, 3, 1)


def test_planting_new_flowers_spends_seeds_once(app):
    stock(app, WHITE_SEED=20)
    own(app, WHITE=2)
    key = planted(app)
    standing = flowers.plants(app)[WHITE]
    assert app.store.data("stock", WHITE_SEED)["qty"] == 20 - (standing - 2)
    plot = flowers.plot(app, {"id": key})
    flowers.save_plot(app, plot)
    assert app.store.data("stock", WHITE_SEED)["qty"] == 20 - (standing - 2)


def test_goal_without_parents_asks_for_seeds(app):
    add_goal(app, {"type": "flower", "id": BLACK})
    card = cards(app)[f"breed:{MAUVE}"]
    assert card.blocked and card.needs == [{"id": TEAL_SEED, "qty": 10, "why": card.title}]
    assert f"breed:{BLACK}" not in cards(app)


def test_seeds_for_the_goal_are_reserved_and_planting_makes_a_plot(app, clock):
    stock(app, TEAL_SEED=12)
    add_goal(app, {"type": "flower", "id": BLACK})
    assert app.day().stock.free(TEAL_SEED) == 2
    app.complete(f"breed:{MAUVE}")
    assert app.store.data("stock", TEAL_SEED)["qty"] == 2 and flowers.plants(app)[TEAL] == 10
    assert f"breed:{MAUVE}" not in cards(app)
    clock.now += timedelta(days=1)
    assert cards(app)[f"breed:{MAUVE}"].kind == "check"


def test_grown_colour_moved_to_the_next_plot_is_not_counted_twice(app):
    key = planted(app, (TEAL, TEAL))
    for _ in range(2):
        cell = int(next(iter(flowers.plot(app, {"id": key})["report"]["sprouts"])))
        flowers.sprout(app, {"id": key, "cell": cell, "colour": MAUVE})
    draft = {"id": None, "name": "Дальше", "rows": 4, "cols": 4, "cells": [BARE] * 16, "pairs": [[MAUVE, MAUVE]], "own": True}
    cells = flowers.arrange_plot(app, draft)["cells"]
    flowers.save_plot(app, {**draft, "cells": cells, "plant": True})
    assert flowers.plants(app)[MAUVE] == 2
    assert MAUVE not in flowers.plot(app, {"id": key})["cells"]


def test_own_plants_that_work_on_another_plot_are_not_offered(app):
    planted(app)
    with pytest.raises(UserError):
        flowers.arrange_plot(app, {"rows": 4, "cols": 4, "cells": [BARE] * 16, "pairs": [[WHITE, YELLOW]], "own": True})


def test_goal_for_a_shop_colour_plants_its_seed(app):
    add_goal(app, {"type": "flower", "id": WHITE})
    assert cards(app)[f"breed:{WHITE}"].blocked
    stock(app, WHITE_SEED=3)
    app.complete(f"breed:{WHITE}")
    assert flowers.plants(app)[WHITE] == 1 and not app.store.all("goal")
    assert app.store.data("stock", WHITE_SEED)["qty"] == 2


def test_worn_out_colour_is_not_offered_for_cutting(app):
    own(app, BLACK=5)
    assert cards(app)[f"harvest:{BLACK}"].gain == {BLACK: 3}
    for _ in range(4):
        flowers.harvest(app, {"id": BLACK, "qty": 3})
    card = cards(app)[f"harvest:{BLACK}"]
    assert card.blocked and not card.gain


def test_unknown_colours_and_broken_plots_are_refused(app):
    with pytest.raises(UserError):
        flowers.save_plants(app, {"id": "forage.1", "plants": 1})
    with pytest.raises(UserError):
        flowers.save_plot(app, {"name": "x", "rows": 21, "cols": 1, "cells": [BARE] * 21, "pairs": []})
    with pytest.raises(UserError):
        flowers.arrange_plot(app, {"rows": 2, "cols": 2, "cells": [BARE] * 4, "pairs": [[WHITE, TEAL]]})


def test_sample_planet_shows_a_living_garden(app):
    app.enter_demo()
    data = flowers.listing(app, {})
    assert data["goals"] and len(data["plots"]) == 2 and data["ready"]
    assert any(card.id == "water:demo0" and not card.done for card in app.day().cards)
