"""Соседи: подарки, задания доверия, просьбы и совместные ужины глазами игрока."""

from __future__ import annotations

import json
import random
from collections import Counter
from datetime import UTC, datetime
from functools import cache
from itertools import product

import pytest

from petitka.app import App
from petitka.catalog import Catalog
from petitka.modules import neighbors
from petitka.modules.today import undo, undone
from petitka.stock import Cover
from petitka.web import UserError

MANNA, MEDOWLYN, REBELLA, YUNGUO, MSAFIRI, TIKA, HEYU = (f"neighbor.{n}" for n in (11, 12, 1008, 1010, 1013, 1018, 1019))
NEWCOMER = "neighbor.1020"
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

    def record(self, kind: str, key: str, **data) -> None:
        with self.app.store.change(kind) as change:
            change.put(kind, key, data)

    def update_catalog(self, edit) -> None:
        """Справочник обновился, пока приложение открыто."""
        data = json.loads(json.dumps(self.app.catalog.data))
        data["meta"]["built_at"] += "+"
        edit(data)
        self.app.catalog = Catalog(data, "updated")

    def card(self, card_id: str):
        return self.app.day().card(card_id)

    def page(self, person: str) -> dict:
        return neighbors.person_page(self.app, {"id": person})

    def qty(self, name: str) -> int | None:
        return self.app.store.data("stock", self.id(name)).get("qty")


@pytest.fixture(scope="module")
def catalog():
    return Catalog.load()


@pytest.fixture
def planet(tmp_path, catalog, monkeypatch):
    monkeypatch.setattr(Catalog, "load", lambda updated=None: catalog)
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


def best_total(catalog, people, free, dishes) -> float:
    """Полный перебор: каждому ничего, любой предмет сумки или любое блюдо из любых подходящих продуктов."""
    keys, options = list(free.counts), []
    for person in people:
        gifts = list(neighbors.bag_options(catalog, free.counts, person).values())
        for dish in dishes:
            verdict = neighbors.taste(catalog, person, dish)
            if verdict.mood in ("loved", "liked"):
                slots = neighbors.slots_of(catalog, dish)
                units = [[key for key in slot["fits"] if key in free.counts] for slot in slots for _ in range(slot["qty"])]
                for parts in {tuple(sorted(parts)) for parts in product(*units)}:
                    cover = Cover(Counter(parts), cost=sum(map(free.price, parts)))
                    gifts.append(neighbors.made_gift(catalog, dish, verdict, cover))
        options.append([gift for gift in gifts if not neighbors.treasure(catalog, gift.item, gift.taste.mood)])

    @cache
    def rest(index: int, left: tuple[int, ...]) -> float:
        if index == len(people):
            return 0
        best = rest(index + 1, left)
        for gift in options[index]:
            after = tuple(qty - gift.spend.get(key, 0) for key, qty in zip(keys, left, strict=True))
            if min(after) >= 0:
                best = max(best, gift.score + rest(index + 1, after))
        return best

    return rest(0, tuple(free.counts.values()))


@pytest.mark.parametrize("seed", range(3))
def test_handout_is_the_best_possible_and_promises_nothing_twice(planet, catalog, seed):
    """Маленькие случайные сумки, где подарки и блюда спорят за одни и те же продукты."""
    luck = random.Random(seed)
    simple = [key for key, item in catalog.dishes.items() if sum(slot["qty"] for slot in item["dish"]["slots"]) <= 3]
    food = sorted({part for key in simple for slot in catalog.dishes[key]["dish"]["slots"] for part in slot["fits"][:3]})
    for _ in range(25):
        people, known = luck.sample(neighbors.people(catalog), 3), luck.sample(simple, 3)
        bag = {key: luck.randint(1, 2) for key in luck.sample(food, 4)}
        with planet.app.store.change("случай") as change:
            for kind in ("stock", "recipe", "neighbor"):
                for key in planet.app.store.all(kind):
                    change.delete(kind, key)
            for key, qty in bag.items():
                change.put("stock", key, {"qty": qty})
            for key in known:
                change.put("recipe", key, {"known": True})
            for key in people:
                change.put("neighbor", key, {"home": True, "bond": 4, "memo": False})
        ctx = neighbors.Context(planet.app)
        section = neighbors.plan(ctx, ctx.stock())
        cards = [card for card in section.cards if card.kind == "gift" and not card.blocked]
        spent = sum((Counter(card.spend) for card in cards), Counter())
        assert all(spent[key] <= bag[key] for key in spent)
        assert all(neighbors.taste(catalog, card.person, card.data["item"]).mood in neighbors.MOODS for card in cards)
        best = best_total(catalog, people, neighbors.spare(ctx, ctx.stock()), known)
        assert sum(gift.score for gift in section.data["gifts"].values()) == pytest.approx(best)


@pytest.mark.parametrize(("full", "growing"), [(TIKA, YUNGUO), (YUNGUO, TIKA)])
def test_gift_goes_to_the_one_whose_trust_still_grows(planet, full, growing):
    planet.lives(full, bond=8)
    planet.lives(growing, bond=4)
    planet.bag(Капуста=1)
    assert planet.card(f"gift:{growing}").spend == {planet.id("Капуста"): 1}
    assert planet.card(f"gift:{full}").blocked


def test_rare_trophy_is_not_given_away_by_the_plan(planet, catalog):
    planet.lives(TIKA)
    royal = [key for key, item in catalog.items.items() if item["kind"] == "crop" and catalog.brief(key).get("rarity") == 5]
    trophy = next(key for key in royal if neighbors.taste(catalog, TIKA, key).mood == "liked")
    planet.record("stock", trophy, qty=2)
    assert planet.card(f"gift:{TIKA}").blocked
    row = next(row for row in planet.page(TIKA)["alternatives"] if row["item"]["id"] == trophy)
    assert "Редкая вещь" in row["why"], "сам игрок подарить может"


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


def test_fruit_from_trees_pleases_tika(planet, catalog):
    fruit = {name: neighbors.taste(catalog, TIKA, planet.id(name)).mood for name in ("Яблоко", "Слива", "Манго", "Авокадо")}
    assert fruit == {"Яблоко": "liked", "Слива": "liked", "Манго": "liked", "Авокадо": "loved"}
    assert neighbors.taste(catalog, TIKA, planet.id("Плод кактуса")).mood == "neutral"


def test_black_flower_is_not_offered_to_the_one_who_dislikes_black(planet, catalog):
    black = [key for key in catalog.flowers if "Black" in catalog.items[key]["en"]]
    assert black and {neighbors.taste(catalog, YUNGUO, key).mood for key in black} == {"unsure"}


def test_missing_gift_advice_starts_with_what_can_be_found_or_cooked(planet):
    """Кроссовки продаются в магазине, семена бывают только в сюрприз-боксе: такое не первый совет."""
    planet.lives(TIKA, MSAFIRI, HEYU)
    planet.bag(Помидор=0)
    assert planet.card(f"gift:{TIKA}").needs[0]["id"] == planet.id("Авокадо")
    assert "Кроссовки" in planet.card(f"gift:{MSAFIRI}").blocked
    assert planet.card(f"gift:{HEYU}").needs == []
    planet.knows("Аппетитные фруктовые шашлычки")
    assert "шашлычки" in planet.card(f"gift:{MSAFIRI}").blocked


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
    assert card.title.startswith("Приготовить и подарить") and "приготовьте" in card.why[0]
    assert card.spend == {planet.id("Слива"): 2} == {row["id"]: row["qty"] for row in card.items if row["role"] == "spend"}
    planet.app.complete(card.id)
    assert planet.qty("Слива") == 4


def test_products_of_the_planned_gift_can_become_a_dish_for_the_same_neighbor(planet):
    planet.lives(TIKA)
    planet.knows("Аппетитные фруктовые шашлычки")
    planet.bag(Слива=2)
    assert planet.card(f"gift:{TIKA}").spend == {planet.id("Слива"): 1}
    dish = planet.id("Аппетитные фруктовые шашлычки")
    assert next(row for row in planet.page(TIKA)["makes"] if row["item"]["id"] == dish)["ok"]
    neighbors.give(planet.app, {"id": TIKA, "item": dish, "made": True})
    assert planet.qty("Слива") == 0


def test_thing_without_a_recipe_cannot_be_made(planet):
    planet.lives(TIKA)
    with pytest.raises(UserError, match="Рецепта"):
        neighbors.give(planet.app, {"id": TIKA, "item": planet.id("Авокадо"), "made": True})


def test_items_saved_for_a_goal_are_not_given_away(planet):
    planet.lives(YUNGUO)
    planet.bag(Яблоко=2)
    with planet.app.store.change("цель") as change:
        change.put("goal", "g", {"type": "item", "id": planet.id("Яблоко"), "qty": 2})
    assert planet.card(f"gift:{YUNGUO}").blocked


def test_goal_is_named_even_when_part_of_the_stock_is_protected(planet):
    planet.lives(YUNGUO)
    planet.bag(Яблоко=3)
    planet.record("keep", planet.id("Яблоко"), qty=2)
    planet.record("goal", "g", type="item", id=planet.id("Яблоко"), qty=1)
    assert planet.page(YUNGUO)["alternatives"][0]["why"] == "Отложено для вашей цели"


def test_request_takes_items_from_the_bag_or_lists_what_is_missing(planet):
    planet.lives(TIKA)
    planet.bag(Манго=1)
    neighbors.ask(planet.app, {"id": TIKA, "request": "2 Mangoes"})
    card = planet.card(f"request:{TIKA}")
    assert card.blocked and card.needs == [{"id": planet.id("Манго"), "qty": 1, "why": card.title}]
    planet.bag(Манго=2)
    planet.app.complete(card.id)
    assert planet.qty("Манго") == 0


def test_request_for_things_knows_its_items_and_a_chore_asks_for_none(planet, catalog):
    known = {key: row for person in neighbors.people(catalog) for key, row in neighbors.requests_of(catalog, person).items()}
    for key, request in known.items():
        assert bool(request["qty"]) == bool(neighbors.request_fits(catalog, request["row"])), key
    assert known["two saltwater fish"]["qty"] == 2
    chores = [known[key] for key in ("2 crops", "1 Apple Tree", "Dance", "Islet", "soak in the bathtub once")]
    assert not any(row["qty"] for row in chores)
    assert chores[0]["label"] == "Посадить: 2 культурных растения"


def test_planting_request_leaves_the_harvest_alone(planet):
    planet.lives(YUNGUO)
    planet.bag(Помидор=5)
    neighbors.ask(planet.app, {"id": YUNGUO, "request": "2 crops"})
    card = planet.card(f"request:{YUNGUO}")
    assert not card.spend and not any("в сумке" in why for why in card.why)


@pytest.mark.parametrize("state", [{"bond": 8}, {"bond": 4, "memo": True}])
def test_request_promises_no_trust_when_the_scale_is_full(planet, state):
    planet.lives(TIKA, **state)
    neighbors.ask(planet.app, {"id": TIKA, "request": "2 Mangoes"})
    assert "Выполненная просьба повышает доверие" not in planet.card(f"request:{TIKA}").why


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


def test_corrected_week_still_counts_new_dinners(planet):
    """Неделя в игре началась заново раньше понедельника, старую отметку сняли, а новый ужин настоящий."""
    feast(planet, MANNA, TIKA)
    neighbors.meal(planet.app, {"id": MANNA})
    neighbors.meal_count(planet.app, {"count": 0})
    neighbors.unmark(planet.app, {"id": MANNA, "what": "dinner"})
    assert neighbors.dinner(planet.app, {})["used"] == 0
    neighbors.meal(planet.app, {"id": TIKA})
    assert neighbors.dinner(planet.app, {})["used"] == 1


def test_dinner_is_offered_with_the_one_who_can_come_now(planet):
    """Ребелле блюда без мяса, возможно, не по вкусу, поэтому к чаю зовём следующего."""
    feast(planet, MANNA)
    planet.lives(REBELLA, bond=3)
    assert planet.card(f"dinner:{MANNA}") and planet.card(f"dinner:{REBELLA}") is None
    assert neighbors.dinner(planet.app, {})["guest"] == MANNA
    assert neighbors.dinner(planet.app, {"guest": REBELLA})["guest"] == REBELLA


def test_dinner_waits_for_the_fifth_chef_level(planet):
    feast(planet, MANNA)
    planet.app.save_settings(chef_level=4)
    assert planet.card(f"dinner:{MANNA}") is None
    assert neighbors.dinner(planet.app, {})["open"] is False
    planet.app.save_settings(chef_level=None)
    assert neighbors.dinner(planet.app, {})["open"] is None
    neighbors.set_meals_open(planet.app, {"on": False})
    assert neighbors.dinner(planet.app, {})["open"] is False
    planet.app.save_settings(chef_level=5)
    assert neighbors.dinner(planet.app, {})["open"] is True, "ответ «Ещё нет» не держит ужины закрытыми навсегда"


def test_talking_to_everyone_can_be_undone_at_once_or_one_by_one(planet):
    planet.lives(MANNA, TIKA)
    planet.lives(YUNGUO, memo=True)
    talks = [f"talk:{person}" for person in (MANNA, TIKA)]
    undo(planet.app, {"change_id": neighbors.talk_all(planet.app, {})["change_id"]})
    assert all(planet.card(card_id) for card_id in talks)
    neighbors.talk_all(planet.app, {})
    assert set(planet.app.day().ctx.done) == set(talks), "у кого шкала полна, с тем разговор отмечают отдельно"
    undone(planet.app, {"id": talks[1]})
    assert planet.card(talks[1]) and planet.card(talks[0]) is None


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


def test_update_that_removes_items_breaks_nothing(planet):
    planet.lives(YUNGUO)
    planet.app.save_settings(chef_level=5)
    planet.knows("Бамбуково-яблочная гранита")
    planet.bag(Яблоко=2, Помидор=3)
    apple, slushie, tomato = (planet.id(name) for name in ("Яблоко", "Бамбуково-яблочная гранита", "Помидор"))
    planet.record("goal", "g", type="item", id=apple, qty=1)
    planet.update_catalog(lambda data: [data["items"].pop(key) for key in (apple, slushie)])
    assert "neighbors" not in planet.app.day().broken
    assert planet.card(f"gift:{YUNGUO}").spend == {tomato: 1}
    assert not {apple, slushie} & {row["item"]["id"] for row in planet.page(YUNGUO)["loved"]}


def test_newcomer_from_an_update_opens_before_the_tables_describe_them(planet):
    """О новом соседе справочник сначала знает мало, а непереведённые ячейки хранит одной строкой."""

    def arrive(data):
        person = next(row for row in data["neighbors"] if row["id"] == TIKA)
        data["neighbors"].append({**person, "id": NEWCOMER, "slug": "newcomer", "ru": "Новосёл", "en": "Newcomer", "loved": []})
        rows = next(part["rows"] for part in data["tables"]["neighbor-requests"]["sections"] if part["id"] == "all")
        rows.append({"request": "2 Apples", "details": "Apple", "neighbor": [{"ref": NEWCOMER}]})

    planet.update_catalog(arrive)
    page = planet.page(NEWCOMER)
    assert "не указано" in page["meeting"]["steps"][0]["text"] and "None" not in str(page["meeting"])
    assert page["requests"] == [{"key": "2 Apples", "label": "2 Apples", "fits": True}]
    neighbors.set_home(planet.app, {"id": NEWCOMER, "on": True})
    assert neighbors.listing(planet.app, {})["residents"][0]["id"] == NEWCOMER
    assert neighbors.dinner(planet.app, {})["gifts"] == []


def test_snow_neighbors_are_not_promised_after_the_season(planet):
    def rebella():
        return next(row for row in neighbors.listing(planet.app, {})["others"] if row["id"] == REBELLA)

    planet.now = datetime(2027, 2, 21, 20, tzinfo=UTC)
    assert neighbors.listing(planet.app, {})["snow_until"] == "2027-02-22" and rebella()["seasonal"]
    planet.now = datetime(2027, 2, 22, 6, tzinfo=UTC)
    assert neighbors.listing(planet.app, {})["snow_until"] is None and not rebella()["seasonal"]
    assert "Снежный сезон закончился" in rebella()["steps"][0]["text"]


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
    assert planet.page(YUNGUO)["bag_known"] is False
