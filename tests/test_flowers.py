"""Цветы: цепочки, клумбы, полив, новые кусты и предупреждения глазами игрока."""

import json
import random
from datetime import UTC, datetime, timedelta

import pytest

from petitka.app import App
from petitka.breeding import BARE, BLOCK, PATH, Bed, Garden, arrange, survey
from petitka.catalog import Catalog
from petitka.modules import flowers
from petitka.modules.today import add_goal, undone
from petitka.web import UserError

WHITE, YELLOW, TEAL = "forage.50195", "forage.50197", "forage.50304"
GOLDEN, MAUVE, BLACK = "forage.56200", "forage.56201", "forage.56202"
WHITE_SEED, TEAL_SEED = "item.30244", "item.30253"
STARLACE = "forage.56216"
VIOLET, PINK_VIOLET, TEAL_VIOLET = "forage.50211", "forage.50213", "forage.52058"
FUCHSIA, PALE = "forage.56217", "forage.56218"
MIDNIGHT, SMOKY, STAR = "forage.56219", "forage.56220", "forage.56221"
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


def test_catalogue_mistakes_never_make_an_endless_chain(garden):
    """После обновления справочник может назвать пару по кругу, копию родителя или цвет, которого нет."""
    data = json.loads(json.dumps(garden.catalog.data))
    data["flowers"]["pairs"] += [
        {"result": MAUVE, "a": BLACK, "b": TEAL},
        {"result": BLACK, "a": BLACK, "b": BLACK},
        {"result": GOLDEN, "a": "forage.1", "b": WHITE},
        {"result": WHITE, "a": YELLOW, "b": GOLDEN},
    ]
    broken = Garden(Catalog(data))
    assert [[step.result for step in route.steps] for route in broken.routes(BLACK, {})] == [[MAUVE, BLACK]]
    assert broken.routes(GOLDEN, {}) == [] == broken.routes(WHITE, {})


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


def test_colour_without_a_known_islet_points_to_the_islets_of_its_species(app):
    known, guess = (flowers.colour_page(app, {"id": colour})["islet"] for colour in (VIOLET, TEAL_VIOLET))
    assert known["names"] and not known["kin"]
    assert guess["kin"] == known["names"] and not guess["names"]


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


@pytest.mark.parametrize("size", [(1, 1), (1, 4), (3, 3), (2, 7), (4, 4)])
def test_layout_survives_more_pairs_than_the_plot_can_hold(garden, size):
    rows, cols = size
    pairs = [(WHITE, YELLOW), (TEAL, TEAL), (VIOLET, PINK_VIOLET), (PINK_VIOLET, TEAL_VIOLET)]
    view = survey(arrange(Bed(rows, cols, [BARE] * (rows * cols)), pairs, garden), garden)
    assert not view.lonely and bool(view.results) == (rows * cols > 1)


def test_every_plant_on_a_cramped_plot_has_room_for_a_new_flower(garden):
    chance = random.Random(11)
    for _ in range(40):
        rows, cols = chance.randint(3, 9), chance.randint(3, 9)
        ground = [chance.choice((PATH, BLOCK)) if chance.random() < 0.4 else BARE for _ in range(rows * cols)]
        bed = arrange(Bed(rows, cols, ground), [(WHITE, YELLOW)], garden)
        assert survey(bed, garden).working.keys() == set(bed.plants())


@pytest.mark.parametrize(
    "limits, results",
    [
        ({VIOLET: 1, PINK_VIOLET: 0, TEAL_VIOLET: 1, FUCHSIA: 1}, {"forage.56219"}),
        ({VIOLET: 3, PINK_VIOLET: 3, TEAL_VIOLET: 3, FUCHSIA: 0}, {FUCHSIA, PALE}),
        ({VIOLET: 2, PINK_VIOLET: 1, TEAL_VIOLET: 0, FUCHSIA: 1}, {FUCHSIA, "forage.56219"}),
    ],
)
def test_own_plants_are_shared_between_pairs_with_a_common_parent(garden, limits, results):
    pairs = [(VIOLET, PINK_VIOLET), (PINK_VIOLET, TEAL_VIOLET), (VIOLET, FUCHSIA)]
    assert set(survey(arrange(Bed(6, 10, [BARE] * 60), pairs, garden, limits), garden).results) >= results


def test_path_between_parents_breaks_the_pair_and_corners_do_not_count(garden):
    assert survey(Bed(1, 5, [BARE, WHITE, PATH, YELLOW, BARE]), garden).pairs == 0
    assert survey(Bed(2, 2, [WHITE, BARE, BARE, YELLOW]), garden).pairs == 0


def test_sprouts_need_bare_ground(garden):
    view = survey(Bed(1, 4, [PATH, WHITE, YELLOW, BLOCK]), garden)
    assert view.pairs == 1 and view.active == 0 and not view.sprouts


def test_a_new_plot_follows_the_advised_group_and_can_fill_the_ground(app):
    def bushes(answer):
        return sum(row["count"] for row in answer["report"]["counts"])

    small, large = (flowers.plot(app, {"pairs": f"{WHITE}+{YELLOW}", "group": size}) for size in ("4", "20"))
    assert (bushes(small), bushes(large)) == (4, 20)
    draft = {key: small[key] for key in ("rows", "cols", "cells", "pairs")}
    assert bushes(flowers.arrange_plot(app, {**draft, "whole": True})) > 20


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


def test_watering_and_new_plants_are_undone_apart(app, clock):
    key = planted(app)
    clock.now += timedelta(days=1)
    cell = int(next(iter(flowers.plot(app, {"id": key})["report"]["sprouts"])))
    grown = flowers.sprout(app, {"id": key, "cell": cell, "colour": GOLDEN})
    flowers.water_plot(app, {"id": key})
    app.store.undo(grown["change_id"])
    assert GOLDEN not in flowers.plants(app) and flowers.plot(app, {"id": key})["cells"][cell] == BARE
    flowers.sprout(app, {"id": key, "cell": cell, "colour": GOLDEN})
    undone(app, {"id": f"water:{key}"})
    page = flowers.plot(app, {"id": key})
    assert not page["watered"] and not cards(app)[f"water:{key}"].done and page["cells"][cell] == GOLDEN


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


def test_any_colour_can_be_marked_as_grown_but_only_a_plant_dug_up(app):
    key = planted(app)
    assert set(flowers.plot(app, {"id": key})["colours"]) == set(app.catalog.flowers)
    with pytest.raises(UserError):
        flowers.dig(app, {"id": key, "cell": app.store.data("plot", key)["cells"].index(BARE)})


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
    assert card.items[0]["id"] == MAUVE  # первый предмет становится картинкой карточки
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


def test_two_goals_never_share_the_same_plants(app, clock):
    own(app, VIOLET=5, PINK_VIOLET=5, TEAL_VIOLET=5)
    add_goal(app, {"type": "flower", "id": FUCHSIA})
    add_goal(app, {"type": "flower", "id": PALE})
    assert not cards(app)[f"breed:{FUCHSIA}"].blocked
    second = cards(app)[f"breed:{PALE}"]
    assert second.blocked and second.needs[0]["fits"] == [PINK_VIOLET] and second.needs[0]["qty"] == 5
    app.complete(f"breed:{FUCHSIA}")
    assert cards(app)[f"breed:{PALE}"].blocked
    (first,) = flowers.plot_ids(app)
    clock.now += timedelta(days=1)
    cell = int(next(iter(flowers.plot(app, {"id": first})["report"]["sprouts"])))
    flowers.sprout(app, {"id": first, "cell": cell, "colour": FUCHSIA})
    # Первый цвет выращен, его пара больше не нужна: розовые кусты можно пересадить.
    assert not cards(app)[f"breed:{PALE}"].blocked
    app.complete(f"breed:{PALE}")
    assert flowers.plants(app)[PINK_VIOLET] == 5
    assert PINK_VIOLET not in flowers.plot(app, {"id": first})["cells"]


def test_two_goals_with_one_step_reserve_its_seeds_once(app):
    stock(app, TEAL_SEED=20)
    add_goal(app, {"type": "flower", "id": BLACK})
    add_goal(app, {"type": "flower", "id": MAUVE})
    assert app.day().stock.free(TEAL_SEED) == 10
    goals = flowers.listing(app, {})["goals"]
    assert [goal["next"]["blocked"] for goal in goals] == [None, None]


def test_a_new_plot_takes_idle_plants_first_and_keeps_awaited_pairs(app):
    awaited = planted(app, (MAUVE, MAUVE), 3, 4)
    pair = flowers.plot(app, {"id": awaited})["cells"]
    done = planted(app, (TEAL, TEAL))
    cell = int(next(iter(flowers.plot(app, {"id": done})["report"]["sprouts"])))
    flowers.sprout(app, {"id": done, "cell": cell, "colour": MAUVE})
    before = flowers.plants(app)[MAUVE]
    flowers.save_plot(app, {"name": "Один", "rows": 1, "cols": 2, "cells": [MAUVE, BARE], "pairs": [], "plant": True})
    assert flowers.plants(app)[MAUVE] == before
    assert flowers.plot(app, {"id": awaited})["cells"] == pair and flowers.plot(app, {"id": done})["cells"][cell] == BARE


def test_seeds_the_player_protects_are_not_planted(app):
    stock(app, TEAL_SEED=8)
    with app.store.change("Не тратить") as change:
        change.put("keep", TEAL_SEED, {"qty": None})
    with pytest.raises(UserError):
        flowers.arrange_plot(app, {"rows": 4, "cols": 4, "cells": [BARE] * 16, "pairs": [[TEAL, TEAL]], "own": True})


def test_planted_pair_is_not_offered_again(app):
    own(app, WHITE=4, YELLOW=4)
    assert [row["result"]["id"] for row in flowers.listing(app, {})["ready"]] == [GOLDEN]
    planted(app)
    assert flowers.listing(app, {})["ready"] == []
    step = flowers.colour_page(app, {"id": GOLDEN})["routes"][0]
    assert step["steps"][0]["state"] == "growing" and not step["shop"]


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


def test_next_cut_does_not_pretend_to_know_when_flowers_return(app, clock):
    own(app, BLACK=5)
    flowers.harvest(app, {"id": BLACK, "qty": 3})
    assert f"harvest:{BLACK}" not in cards(app)
    clock.now += timedelta(days=1)
    assert any("источники не пишут" in line for line in cards(app)[f"harvest:{BLACK}"].why)


def test_parents_of_every_awaited_pair_are_kept_from_cutting(app):
    own(app, MIDNIGHT=4)
    for goal in (STAR, SMOKY):
        add_goal(app, {"type": "flower", "id": goal})
    assert cards(app)[f"harvest:{MIDNIGHT}"].gain == {MIDNIGHT: 1}


def test_one_faded_plant_does_not_make_the_others_fresh(app):
    own(app, BLACK=5)
    for _ in range(4):
        flowers.harvest(app, {"id": BLACK, "qty": 3})
    flowers.faded(app, {"id": BLACK})
    assert flowers.plants(app)[BLACK] == 4 and cards(app)[f"harvest:{BLACK}"].blocked
    flowers.fresh_bushes(app, {"id": BLACK})
    assert not cards(app).get(f"harvest:{BLACK}")


def test_missing_records_are_called_unknown(app):
    add_goal(app, {"type": "flower", "id": MAUVE})
    assert any("неизвестно" in line for line in cards(app)[f"breed:{MAUVE}"].why)
    own(app, TEAL=0)
    assert not any("неизвестно" in line for line in cards(app)[f"breed:{MAUVE}"].why)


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
