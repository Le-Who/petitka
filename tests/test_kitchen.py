"""Кухня и рынок: общий запас на несколько блюд, защита редкого, честные цены."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from petitka.app import App
from petitka.cooking import base_slots, coins, wanted_crops
from petitka.modules import kitchen, today
from petitka.web import UserError

NOON = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)  # 10:00 на сервере, рынок сменится в 12:00


class Kitchen:
    """Планета с заданной сумкой. Предметы и блюда называются по-русски, как в игре."""

    def __init__(self, folder):
        self.now = NOON
        self.app = App(folder, now=lambda: self.now)
        self.put("collect", {name: {"caught": True, "donated": True, "stars": None} for name in ("Белый амур", "Сардина")})

    def id(self, name: str) -> str:
        key = self.app.catalog.by_name(name)
        assert key, name
        return key

    def put(self, kind: str, rows: dict[str, dict]) -> None:
        with self.app.store.change("тест") as change:
            for name, data in rows.items():
                change.put(kind, self.id(name), data)

    def bag(self, **rows: int) -> None:
        self.put("stock", {name.replace("_", " "): {"qty": qty} for name, qty in rows.items()})

    def want(self, name: str, qty: int = 1) -> None:
        with self.app.store.change("цель") as change:
            change.put("goal", name, {"type": "dish", "id": self.id(name), "qty": qty})

    def have(self, name: str) -> int | None:
        record = self.app.store.get("stock", self.id(name))
        return record.data["qty"] if record else None

    def dish(self, name: str, **query) -> dict:
        return kitchen.dish_card(self.app, {"id": self.id(name), **query})

    def card(self, start: str):
        return next((card for card in self.app.day().cards if card.id.startswith(start)), None)


@pytest.fixture
def planet(tmp_path, monkeypatch):
    monkeypatch.setenv("PETITKA_DEV", "1")
    return Kitchen(tmp_path)


def test_cooking_spends_ingredients_and_adds_the_dish(planet):
    planet.bag(Помидор=3, Белый_амур=2)
    answer = kitchen.cook(planet.app, {"id": planet.id("Томатный суп с рыбой"), "portions": 2})
    assert (planet.have("Помидор"), planet.have("Белый амур"), planet.have("Томатный суп с рыбой")) == (1, 0, 2)
    planet.app.store.undo(answer["change_id"])
    assert (planet.have("Помидор"), planet.have("Белый амур"), planet.have("Томатный суп с рыбой")) == (3, 2, None)


def test_cooking_without_ingredients_is_refused(planet):
    planet.bag(Помидор=3)
    with pytest.raises(UserError, match="пресноводная рыба"):
        kitchen.cook(planet.app, {"id": planet.id("Томатный суп с рыбой")})
    assert planet.have("Помидор") == 3


def test_rare_crops_wait_for_the_player_to_choose_them(planet):
    planet.bag(Удивительный_помидор=2, Белый_амур=1)
    slot = planet.dish("Томатный суп с рыбой")["slots"][0]
    assert slot["missing"] == 1 and slot["saved"][0]["note"] == "Удивительный сорт"

    kitchen.set_pick(planet.app, {"id": planet.id("Томатный суп с рыбой"), "slot": 0, "item": planet.id("Удивительный помидор")})
    assert planet.dish("Томатный суп с рыбой")["can_cook"]
    kitchen.cook(planet.app, {"id": planet.id("Томатный суп с рыбой")})
    assert planet.have("Удивительный помидор") == 1
    assert not planet.dish("Томатный суп с рыбой")["picked"], "выбор редкого продукта действует один раз"


def test_locked_items_are_never_offered(planet):
    planet.bag(Помидор=5, Белый_амур=5)
    planet.put("keep", {"Помидор": {"qty": None}})
    slot = planet.dish("Томатный суп с рыбой")["slots"][0]
    assert slot["missing"] == 1
    assert next(row for row in slot["options"] if row["ru"] == "Помидор")["note"] == "Вы просили не тратить"


def test_first_specimen_is_left_for_the_collection(planet):
    planet.bag(Помидор=5, Тиляпия=1)
    assert planet.dish("Томатный суп с рыбой")["slots"][1]["missing"] == 1
    planet.put("collect", {"Тиляпия": {"caught": True, "donated": True, "stars": None}})
    assert planet.dish("Томатный суп с рыбой")["can_cook"]


def test_unknown_stock_is_not_reported_as_zero(planet):
    planet.bag(Помидор=1)
    states = [slot["state"] for slot in planet.dish("Томатный суп с рыбой")["slots"]]
    assert states == ["ok", "unknown"]
    planet.bag(Белый_амур=0)
    assert planet.dish("Томатный суп с рыбой")["slots"][1]["state"] == "short"


def test_wanted_dishes_share_one_stock(planet):
    """Овощам подходит всё, супу только помидор: единственный помидор достаётся супу."""
    planet.bag(Помидор=1, Капуста=2, Белый_амур=1)
    planet.want("Жареные овощи")
    planet.want("Томатный суп с рыбой")
    orders = {row["item"]["ru"]: row for row in kitchen.session(planet.app, {})["orders"]}
    assert orders["Жареные овощи"]["ready"] == orders["Томатный суп с рыбой"]["ready"] == 1
    assert [row["item"]["ru"] for row in orders["Жареные овощи"]["use"]] == ["Капуста"]


def test_one_item_is_not_promised_twice(planet):
    planet.bag(Помидор=1, Белый_амур=4)
    planet.want("Томатный суп с рыбой", 2)
    card = planet.card("cook:")
    assert card.spend[planet.id("Помидор")] == 1 and card.gain == {planet.id("Томатный суп с рыбой"): 1}
    assert card.needs == [
        {
            "qty": 1,
            "why": "Для блюда «Томатный суп с рыбой»",
            "group": "Помидор",
            "fits": base_slots(planet.app.catalog)[planet.id("Томатный суп с рыбой")][0]["fits"],
        }
    ]


def test_finished_card_reduces_the_wish_and_the_rest_gets_a_new_card(planet):
    planet.bag(Помидор=1, Белый_амур=4)
    planet.want("Томатный суп с рыбой", 2)
    planet.app.complete(planet.card("cook:").id)
    planet.bag(Помидор=1)
    rest = planet.card("cook:")
    assert not rest.done and rest.gain == {planet.id("Томатный суп с рыбой"): 1}
    planet.app.complete(rest.id)
    assert planet.card("cook:") is None and planet.have("Томатный суп с рыбой") == 2


def test_missing_pieces_block_the_card_and_reach_the_shopping_list(planet):
    planet.bag(Помидор=1)
    planet.want("Томатный суп с рыбой")
    assert planet.card("cook:").blocked == "Не хватает: пресноводная рыба"
    assert [(row["group"], row["qty"]) for row in planet.app.day().shopping()] == [("Пресноводная рыба", 1)]


def test_mastery_makes_the_profit_exact(planet):
    planet.bag(Помидор=1, Белый_амур=1)
    assert planet.dish("Томатный суп с рыбой")["deal"] == {"raw": (38, 38), "price": (38, 45), "profit": (0, 7)}
    kitchen.set_skill(planet.app, {"id": planet.id("Томатный суп с рыбой"), "level": 3})
    assert planet.dish("Томатный суп с рыбой")["deal"] == {"raw": (38, 38), "price": (43, 43), "profit": (5, 5)}


def test_typed_market_price_counts_until_the_market_changes(planet):
    planet.bag(Рис=2)
    porridge = "Злаковая каша"
    assert planet.dish(porridge)["deal"]["raw"] == (12, 48), "рис в спросе, цена ещё не введена"
    kitchen.set_price(planet.app, {"id": planet.id("Рис"), "price": 20})
    assert planet.dish(porridge)["deal"]["raw"] == (40, 40)
    planet.now = datetime(2026, 12, 30, 11, 0, tzinfo=UTC)
    assert planet.dish(porridge)["deal"]["raw"] == (12, 48)


def test_impossible_market_price_is_refused(planet):
    with pytest.raises(UserError, match="от 6 до 24"):
        kitchen.set_price(planet.app, {"id": planet.id("Рис"), "price": 210})


def test_surplus_sells_only_spare_known_and_unclaimed_items(planet):
    planet.bag(Сардина=12, Пшеница=30, Сказочный_рис=20)
    planet.put("keep", {"Пшеница": {"qty": 25}})
    with planet.app.store.change("сомнительный снимок") as change:
        change.put("stock", planet.id("Анчоус"), {"qty": 40}, confidence=0.6)
    card = planet.card("sell:glenn")
    assert card.spend == {planet.id("Сардина"): 11}, "запас и защищённое остаются, редкое и неточное не продаётся"
    assert "Выйдет примерно 165 монеток" in card.why


def test_market_is_used_when_it_pays_more_and_waits_when_it_pays_less(planet):
    planet.bag(Рис=40)
    assert planet.card("sell:price").kind == "check" and planet.card("sell:market") is None
    kitchen.set_price(planet.app, {"id": planet.id("Рис"), "price": 20})
    assert planet.card("sell:market").spend == {planet.id("Рис"): 30}
    kitchen.set_price(planet.app, {"id": planet.id("Рис"), "price": 8})
    assert planet.card("sell:market") is None
    assert kitchen.market(planet.app, {})["hold"][0]["why"] == "Рынок даёт 8, обычно 12. Лучше подождать"


def test_dish_for_sale_is_suggested_only_with_known_mastery_and_plenty(planet):
    planet.bag(Помидор=20, Белый_амур=20)
    assert planet.card("cook:") is None
    kitchen.set_skill(planet.app, {"id": planet.id("Томатный суп с рыбой"), "level": 4})
    card = planet.card("cook:")
    assert card.gain == {planet.id("Томатный суп с рыбой"): 12}
    assert max(card.spend.values()) == 12


def test_items_kept_for_sale_can_still_be_cooked(planet):
    planet.bag(Сардина=12)
    assert planet.card("sell:glenn")
    assert planet.dish("Рыбная солянка")["most"] == 6


def test_dish_with_no_published_list_takes_only_the_players_choice(planet):
    planet.bag(Помидор=4, Белый_амур=4)
    name = "Домашнее ассорти в горшочке"
    assert [slot["state"] for slot in planet.dish(name)["slots"]] == ["open", "open"]
    for slot, item in enumerate(("Помидор", "Белый амур")):
        kitchen.set_pick(planet.app, {"id": planet.id(name), "slot": slot, "item": planet.id(item)})
    assert planet.dish(name)["can_cook"]
    with pytest.raises(UserError):
        kitchen.set_pick(planet.app, {"id": planet.id(name), "slot": 0, "item": planet.id("Кварц")})


def test_recipes_are_marked_up_to_a_level_at_once(planet):
    kitchen.known_level(planet.app, {"level": 2})
    rows = {row["ru"]: row for row in kitchen.dishes(planet.app, {})["rows"]}
    assert rows["Томатный суп с рыбой"]["known"] is True and rows["Рамен с морепродуктами"]["known"] is False
    assert sum(row["known"] for row in rows.values()) == 14


def test_catalogue_names_only_residents_as_fans(planet):
    with planet.app.store.change("сосед") as change:
        change.put("neighbor", "neighbor.12", {"home": True, "bond": 2, "memo": False})
    rows = {row["ru"]: row for row in kitchen.dishes(planet.app, {})["rows"]}
    assert [(fan["ru"], fan["mood"]) for fan in rows["Томатный суп с рыбой"]["fans"]] == [("Мэдоулин", "liked")]


def test_kitchen_and_neighbours_agree_on_tastes(planet):
    """Ребелла любит мясные блюда. В справочнике такой метки у блюда может не быть, но в рецепте есть мясо."""
    catalog = planet.app.catalog
    stew = catalog.by_name("Тушёное мясо с морковью")
    assert "dish:meat-dish" not in catalog.items[stew]["tags"]
    card = kitchen.dish_card(planet.app, {"id": stew})
    assert "Ребелла" in {fan["ru"] for fan in card["fans"]}


def test_whole_list_is_cooked_and_undone_at_once(planet):
    planet.bag(Помидор=3, Белый_амур=2, Капуста=4)
    planet.want("Томатный суп с рыбой", 2)
    planet.want("Жареные овощи")
    answer = kitchen.cook_all(planet.app, {})
    assert planet.have("Томатный суп с рыбой") == 2 and planet.have("Жареные овощи") == 1
    assert not planet.app.store.all("goal")
    planet.app.store.undo(answer["change_id"])
    assert planet.have("Помидор") == 3 and len(planet.app.store.all("goal")) == 2


def test_selling_more_than_recorded_is_refused(planet):
    planet.bag(Помидор=2)
    with pytest.raises(UserError, match="В сумке записано 2"):
        kitchen.sell(planet.app, {"id": planet.id("Помидор"), "qty": 3})
    kitchen.sell(planet.app, {"id": planet.id("Помидор"), "qty": 2})
    assert planet.have("Помидор") == 0


def test_reports_of_other_players_expire_with_the_market(planet):
    offer = {"starCode": "EUR-TEST", "savedAt": "2026-12-30T08:00:00+00:00", "until": "2026-12-30T11:00:00+00:00"}
    board = {
        "now": "2026-12-30T09:00:00+00:00",
        "cropsUntil": "2026-12-30T11:00:00+00:00",
        "planets": 2,
        "crops": [
            {
                "entity": {"id": planet.id("Рис")},
                "offers": [offer | {"price": 14}, offer | {"price": 19}, offer | {"price": None}],
            }
        ],
    }
    with planet.app.store.change("отчёт") as change:
        change.put("day", "2026-12-30|market", kitchen.read_board(board, planet.app.catalog, "europe"))
    rice = next(row for row in kitchen.market(planet.app, {})["crops"] if row["item"]["ru"] == "Рис")
    assert rice["report"]["price"] == 19 and rice["price"] is None, "чужая цена не становится своей"
    planet.now = datetime(2026, 12, 30, 11, 30, tzinfo=UTC)
    assert kitchen.market(planet.app, {})["reports"] is None


def test_wanted_crops_follow_the_calendar(planet):
    names = {planet.app.catalog.name(key) for key in wanted_crops(planet.app.day().ctx)}
    assert names == {"Ананас", "Баклажан", "Рис"}


SOUP = "Томатный суп с рыбой"


def test_everything_cooked_or_sold_by_hand_can_be_unticked_today(planet):
    """Готовка со страницы рецепта, по списку и продажа видны в «Сделано сегодня» так же, как карточки плана."""
    planet.bag(Помидор=9, Белый_амур=9, Капуста=4)
    planet.want(SOUP, 3)
    planet.want("Жареные овощи")
    before = planet.app.store.export()["records"]
    for act, body, title in (
        (kitchen.cook, {"id": planet.id(SOUP), "portions": 2}, "Приготовить «Томатный суп с рыбой» × 2"),
        (kitchen.cook_all, {}, "Приготовить «Томатный суп с рыбой» × 3, «Жареные овощи»"),
        (kitchen.sell, {"id": planet.id("Капуста"), "qty": 3}, "Продать «Капуста» × 3"),
    ):
        act(planet.app, body)
        mark = today.done_view(planet.app)[0]
        assert (mark["title"], mark["module"]) == (title, "kitchen")
        today.undone(planet.app, {"id": mark["id"]})
        assert planet.app.store.export()["records"] == before and not today.done_view(planet.app)


def test_unticking_an_earlier_portion_brings_its_card_back(planet):
    planet.bag(Помидор=5, Белый_амур=5)
    planet.want(SOUP, 3)
    for _ in range(2):
        kitchen.cook(planet.app, {"id": planet.id(SOUP)})
    today.undone(planet.app, {"id": f"cook:{planet.id(SOUP)}"})
    card = planet.card("cook:")
    assert not card.done, "номер оставшейся отметки не достаётся новой карточке"


def test_partly_cooked_dish_keeps_its_place_in_the_list(planet):
    planet.bag(Помидор=2, Белый_амур=5)
    planet.want(SOUP, 3)
    planet.want("Жареные овощи")
    kitchen.cook(planet.app, {"id": planet.id(SOUP)})
    orders = kitchen.session(planet.app, {})["orders"]
    assert [(row["item"]["ru"], row["qty"], row["ready"]) for row in orders] == [(SOUP, 2, 1), ("Жареные овощи", 1, 0)]


@pytest.mark.parametrize(
    ("kind", "name", "have", "goal", "spare"),
    [
        ("crop", "Пшеница", 60, 35, 15),
        ("critter", "Сардина", 12, 6, 5),
        ("item", "Сардина", 12, 6, 5),
        ("dish", "Рыбная солянка", 9, 1, 0),
    ],
)
def test_what_a_goal_needs_is_not_sold(planet, kind, name, have, goal, spare):
    planet.put("stock", {name: {"qty": have}})
    with planet.app.store.change("цель") as change:
        change.put("goal", "goal", {"type": kind, "id": planet.id(name), "qty": goal})
    assert sum(row["qty"] for row in kitchen.market(planet.app, {})["sell"]) == spare


def test_doubtful_and_rare_products_are_not_cooked_for_sale(planet):
    barbecue = "Вегетарианское барбекю-ассорти из сезонных овощей"
    kitchen.set_skill(planet.app, {"id": planet.id(SOUP), "level": 4})
    kitchen.set_skill(planet.app, {"id": planet.id(barbecue), "level": 4})
    with planet.app.store.change("сомнительный снимок") as change:
        for name in ("Помидор", "Белый амур"):
            change.put("stock", planet.id(name), {"qty": 20}, confidence=0.6)
        for slot in base_slots(planet.app.catalog)[planet.id(barbecue)]:
            change.put("stock", slot["fits"][0], {"qty": 20})
    assert planet.card("cook:") is None


def test_price_reminder_stays_ticked_until_prices_change(planet):
    planet.bag(Рис=40)
    planet.app.complete(planet.card("sell:price").id)
    assert planet.card("sell:price").done
    planet.now = datetime(2026, 12, 30, 11, 30, tzinfo=UTC)
    assert not planet.card("sell:price").done


def test_page_shows_no_more_portions_than_one_press_cooks(planet):
    planet.bag(Помидор=60, Белый_амур=60)
    planet.want(SOUP, 50)
    page = planet.dish(SOUP)
    kitchen.cook(planet.app, {"id": planet.id(SOUP), "portions": page["portions"]})
    assert page["portions"] == planet.have(SOUP) == 30


def test_nothing_is_spent_when_the_page_is_out_of_date(planet):
    planet.bag(Помидор=5, Белый_амур=5)
    planet.want(SOUP)
    page, listed = planet.dish(SOUP), kitchen.session(planet.app, {})
    planet.bag(Белый_амур=0, Тиляпия=5)
    planet.put("collect", {"Тиляпия": {"caught": True, "donated": True, "stars": None}})
    with pytest.raises(UserError, match="Запасы уже изменились"):
        kitchen.cook(planet.app, {"id": planet.id(SOUP), "seen": page["seen"]})
    with pytest.raises(UserError, match="Запасы уже изменились"):
        kitchen.cook_all(planet.app, {"seen": listed["seen"]})
    kitchen.cook(planet.app, {"id": planet.id(SOUP), "seen": planet.dish(SOUP)["seen"]})
    assert (planet.have("Тиляпия"), planet.have(SOUP)) == (4, 1)


def test_market_takes_no_more_than_its_limit_in_a_day(planet):
    planet.bag(Рис=200)
    kitchen.set_price(planet.app, {"id": planet.id("Рис"), "price": 20})
    planet.app.complete(planet.card("sell:market").id)
    assert planet.have("Рис") == 150 and planet.card("sell:market") is None


def test_dish_put_aside_for_sale_is_not_called_needed(planet):
    planet.put("stock", {"Рыбная солянка": {"qty": 9}})
    assert planet.card("sell:glenn") and planet.dish("Рыбная солянка")["promised"] is None
    planet.put("keep", {"Рыбная солянка": {"qty": 4}})
    assert planet.dish("Рыбная солянка")["promised"] == "Вы просили не тратить"


def test_stunted_crop_is_not_advised_as_a_source(planet):
    assert [row["item"]["ru"] for row in planet.dish(SOUP)["slots"][0]["sources"]] == ["Помидор"]


def test_market_page_knows_that_the_bag_is_still_unknown(planet):
    assert kitchen.market(planet.app, {})["stocked"] is False
    planet.bag(Помидор=1)
    assert kitchen.market(planet.app, {})["stocked"] is True


def test_sums_are_declined(planet):
    assert [coins(span) for span in ((21, 21), (5, 41), (5, 12))] == ["21 монетка", "от 5 до 41 монетки", "от 5 до 12 монеток"]
