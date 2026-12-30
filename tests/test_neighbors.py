"""Соседи: подарки, задания доверия, просьбы и совместные ужины глазами игрока."""

from __future__ import annotations

from datetime import UTC, datetime
from itertools import product

import pytest

from petitka.app import App
from petitka.modules import neighbors
from petitka.modules.today import undone
from petitka.web import UserError

MANNA, MEDOWLYN, ISAKI, YUNGUO, TIKA, HEYU = (f"neighbor.{number}" for number in (11, 12, 1009, 1010, 1018, 1019))
WEDNESDAY = datetime(2026, 12, 30, 12, tzinfo=UTC)


class Planet:
    """Планета игрока: короткая запись исходных данных и ответов приложения."""

    def __init__(self, folder):
        self.now = WEDNESDAY
        self.app = App(folder, now=lambda: self.now)
        self.id = self.app.catalog.by_name

    def lives(self, *people: str, bond: int | None = 4, memo: bool = False) -> None:
        with self.app.store.change("жильцы") as change:
            for person in people:
                change.put("neighbor", person, {"home": True, "bond": bond, "memo": memo})

    def bag(self, **items: int) -> None:
        with self.app.store.change("сумка") as change:
            for name, qty in items.items():
                change.put("stock", self.id(name.replace("_", " ")), {"qty": qty})

    def knows(self, *dishes: str) -> None:
        with self.app.store.change("рецепты") as change:
            for name in dishes:
                change.put("recipe", self.id(name), {"known": True})

    def card(self, card_id: str):
        return self.app.day().card(card_id)

    def qty(self, name: str) -> int | None:
        return self.app.store.data("stock", self.id(name)).get("qty")


@pytest.fixture
def planet(tmp_path):
    built = Planet(tmp_path)
    yield built
    built.app.close()


def test_loved_item_wins_and_marking_it_spends_exactly_one(planet):
    planet.lives(YUNGUO)
    planet.bag(Яблоко=3, Помидор=5)
    card = planet.card(f"gift:{YUNGUO}")
    assert card.spend == {planet.id("Яблоко"): 1}
    planet.app.complete(card.id)
    assert planet.qty("Яблоко") == 2
    assert planet.card(card.id) is None


def test_one_item_is_never_promised_to_two_neighbors(planet):
    planet.lives(TIKA, YUNGUO)
    planet.bag(Капуста=1)
    spent = [item for card in planet.app.day().cards if card.kind == "gift" for item in card.spend]
    assert spent == [planet.id("Капуста")]


def test_shared_supply_is_split_for_the_best_total(planet):
    """Юньго обожает яблоко, Тике приятны и яблоко, и капуста: каждому своё."""
    planet.lives(TIKA, YUNGUO)
    planet.bag(Яблоко=1, Капуста=1)
    assert planet.card(f"gift:{YUNGUO}").spend == {planet.id("Яблоко"): 1}
    assert planet.card(f"gift:{TIKA}").spend == {planet.id("Капуста"): 1}


def test_assignment_matches_brute_force():
    options = [{"a": 9, "b": 8}, {"a": 9, "b": 2}, {"a": 7, "c": 1}]
    counts = {"a": 1, "b": 1, "c": 1}
    best = max(
        sum(row.get(item, 0) for row, item in zip(options, choice, strict=True))
        for choice in product("abc_", repeat=3)
        if all(choice.count(item) <= 1 for item in "abc")
        and all(item == "_" or item in row for row, item in zip(options, choice, strict=True))
    )
    given = neighbors.assign(options, counts)
    assert sum(row[item] for row, item in zip(options, given, strict=True) if item) == best


def test_cheaper_item_is_offered_at_the_same_reaction(planet):
    planet.lives(TIKA)
    planet.bag(Капуста=4, Сказочная_капуста=4)
    assert planet.card(f"gift:{TIKA}").spend == {planet.id("Капуста"): 1}


def test_protected_and_unknown_stock_is_not_offered(planet):
    planet.lives(YUNGUO)
    planet.bag(Яблоко=3)
    with planet.app.store.change("защита") as change:
        change.put("keep", planet.id("Яблоко"), {"qty": None})
    card = planet.card(f"gift:{YUNGUO}")
    assert card.blocked and not card.spend
    assert card.needs[0]["qty"] == 1


def test_disliked_gift_is_never_suggested_and_cannot_be_marked(planet):
    planet.lives(TIKA)
    planet.bag(Дикая_трава=9)
    assert planet.card(f"gift:{TIKA}").blocked
    with pytest.raises(UserError, match="вернёт"):
        neighbors.give(planet.app, {"id": TIKA, "item": planet.id("Дикая трава")})


def test_meat_dish_is_not_offered_to_the_one_who_dislikes_meat(planet):
    catalog = planet.app.catalog
    meat = [key for key, item in catalog.dishes.items() if any("meat" in slot["classes"] for slot in item["dish"]["slots"])]
    assert meat
    assert {neighbors.taste(catalog, HEYU, key).mood for key in meat} == {"disliked"}


def test_memo_comes_before_gifts_and_raises_the_level(planet):
    planet.lives(MEDOWLYN, bond=4, memo=True)
    planet.bag(Белая_лилия=5)
    assert planet.card(f"gift:{MEDOWLYN}") is None
    change = planet.app.complete(f"memo:{MEDOWLYN}")
    assert planet.app.store.data("neighbor", MEDOWLYN) == {"home": True, "bond": 5, "memo": False}
    assert planet.card(f"gift:{MEDOWLYN}").spend
    planet.app.store.undo(change)
    assert planet.app.store.data("neighbor", MEDOWLYN)["bond"] == 4


def test_gift_can_be_cooked_when_the_bag_has_nothing_pleasant(planet):
    planet.lives(MANNA)
    planet.knows("Аппетитные фруктовые шашлычки")
    planet.bag(Слива=6)
    card = planet.card(f"gift:{MANNA}")
    assert card.data == {"item": planet.id("Аппетитные фруктовые шашлычки"), "made": True}
    planet.app.complete(card.id)
    assert planet.qty("Слива") == 6 - sum(card.spend.values())


def test_items_saved_for_a_goal_are_not_given_away(planet):
    planet.lives(YUNGUO)
    planet.bag(Яблоко=2)
    with planet.app.store.change("цель") as change:
        change.put("goal", "g", {"type": "item", "id": planet.id("Яблоко"), "qty": 2})
    assert planet.card(f"gift:{YUNGUO}").blocked


def test_request_takes_items_from_the_bag_or_lists_what_is_missing(planet):
    planet.lives(TIKA)
    planet.bag(Манго=1)
    neighbors.ask(planet.app, {"id": TIKA, "request": "2 Mangoes"})
    card = planet.card(f"request:{TIKA}")
    assert card.blocked and card.needs == [{"id": planet.id("Манго"), "qty": 1, "why": card.title}]
    planet.bag(Манго=2)
    planet.app.complete(card.id)
    assert planet.qty("Манго") == 0


def test_every_counted_request_knows_its_items(planet):
    catalog = planet.app.catalog
    for person in neighbors.people(catalog):
        for request in neighbors.requests_of(catalog, person).values():
            if request["qty"] and "Tree" not in request["key"]:
                assert neighbors.request_fits(catalog, request["row"]), request["key"]


def feast(planet, *people: str) -> None:
    planet.lives(*people)
    planet.app.save_settings(chef_level=5)
    planet.knows("Нежный фруктово-цветочный чай", "Ароматный фруктовый чай")
    planet.bag(Слива=9, Белая_лилия=3)


def test_dinner_offers_two_dishes_of_one_theme_and_spends_their_products(planet):
    feast(planet, MANNA)
    card = planet.card(f"dinner:{MANNA}")
    dishes = [planet.app.catalog.items[row["id"]] for row in card.items]
    assert len({dish["id"] for dish in dishes}) == 2
    assert all(card.data["theme"] in dish["tags"] for dish in dishes)
    before = planet.qty("Слива")
    planet.app.complete(card.id)
    assert planet.qty("Слива") == before - card.spend[planet.id("Слива")]
    assert neighbors.dinner(planet.app, {})["used"] == 1


def test_two_dinners_a_week_and_monday_starts_over(planet):
    feast(planet, MANNA, TIKA)
    neighbors.meal(planet.app, {"id": MANNA})
    assert not [card for card in planet.app.day().cards if card.kind == "dinner"], "второй ужин в тот же день не предлагаем"
    planet.now = datetime(2026, 12, 31, 12, tzinfo=UTC)
    assert planet.card(f"dinner:{TIKA}"), "зовём того, с кем ещё не ужинали"
    neighbors.meal(planet.app, {"id": TIKA})
    planet.now = datetime(2027, 1, 1, 12, tzinfo=UTC)
    with pytest.raises(UserError, match="Оба ужина"):
        neighbors.meal(planet.app, {"id": MANNA})
    planet.now = datetime(2027, 1, 4, 12, tzinfo=UTC)
    assert neighbors.dinner(planet.app, {})["used"] == 0


def test_week_counter_can_be_corrected_both_ways(planet):
    feast(planet, MANNA)
    neighbors.meal(planet.app, {"id": MANNA})
    for count in (2, 0, 1):
        neighbors.meal_count(planet.app, {"count": count})
        assert neighbors.dinner(planet.app, {})["used"] == count


def test_dinner_waits_for_the_fifth_chef_level(planet):
    feast(planet, MANNA)
    planet.app.save_settings(chef_level=4)
    assert planet.card(f"dinner:{MANNA}") is None
    assert neighbors.dinner(planet.app, {})["open"] is False
    planet.app.save_settings(chef_level=None)
    assert neighbors.dinner(planet.app, {})["open"] is None


def test_talking_to_everyone_can_be_undone_one_by_one(planet):
    planet.lives(MANNA, TIKA)
    neighbors.talk_all(planet.app, {})
    undone(planet.app, {"id": f"talk:{TIKA}"})
    assert planet.card(f"talk:{TIKA}") and planet.card(f"talk:{MANNA}") is None


def test_unmarking_a_gift_returns_the_item(planet):
    planet.lives(YUNGUO)
    planet.bag(Яблоко=3)
    neighbors.give(planet.app, {"id": YUNGUO, "item": planet.id("Яблоко")})
    assert planet.qty("Яблоко") == 2
    neighbors.unmark(planet.app, {"id": YUNGUO, "what": "gift"})
    assert planet.qty("Яблоко") == 3


def test_next_day_brings_new_talks_and_gifts(planet):
    planet.lives(YUNGUO)
    planet.bag(Яблоко=3)
    planet.app.complete(f"talk:{YUNGUO}")
    planet.app.complete(f"gift:{YUNGUO}")
    planet.now = datetime(2026, 12, 31, 12, tzinfo=UTC)
    assert planet.card(f"talk:{YUNGUO}") and planet.card(f"gift:{YUNGUO}")


def test_marking_residents_and_every_page_opens(planet):
    for person in neighbors.people(planet.app.catalog):
        page = neighbors.person_page(planet.app, {"id": person})
        assert page["meeting"]["steps"] and len(page["levels"]) == 8
        neighbors.set_home(planet.app, {"id": person, "on": True})
        assert neighbors.person_page(planet.app, {"id": person})["meeting"] is None
    listing = neighbors.listing(planet.app, {})
    assert len(listing["residents"]) == 10 and not listing["others"]
    assert all(row["bond"] is None for row in listing["residents"]), "уровень неизвестен, пока его не отметили"


def test_pastimes_follow_the_server_hour(planet):
    planet.lives(YUNGUO)
    planet.now = datetime(2026, 12, 30, 5, 30, tzinfo=UTC)  # 06:30 в Европе
    morning = [row["name"] for row in neighbors.person_page(planet.app, {"id": YUNGUO})["pastimes"]]
    planet.now = datetime(2026, 12, 30, 12, 30, tzinfo=UTC)
    assert "Радиозарядка" in morning
    assert "Радиозарядка" not in [row["name"] for row in neighbors.person_page(planet.app, {"id": YUNGUO})["pastimes"]]


def test_known_facts_are_referenced(planet):
    planet.lives(MANNA, bond=8)
    feast(planet, MANNA, TIKA)
    book = neighbors.facts()["facts"]
    assert all(fact in book for card in planet.app.day().sections["neighbors"].cards for fact in card.facts)


def test_empty_records_mean_unknown_bag_not_a_missing_item(planet):
    planet.lives(YUNGUO)
    card = planet.card(f"gift:{YUNGUO}")
    assert "неизвестно" in card.blocked and card.needs == []
