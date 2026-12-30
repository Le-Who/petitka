"""Критерии приёмки из ТЗ, раздел 8. Каждый тест проходит путь игрока через те же команды, что и интерфейс."""

from __future__ import annotations

import json
import random
import socket
import time
from collections import Counter, namedtuple
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from PIL import Image

from petitka import catalog_build
from petitka.app import App
from petitka.modules import imports
from petitka.web import UserError

Seen = namedtuple("Seen", "kind key qty fields confidence box frame candidates text doubts")
Frame = namedtuple("Frame", "image")
FACTS = {
    fact["id"]
    for fact in json.loads((Path(imports.__file__).parents[1] / "data" / "mechanics.json").read_text(encoding="utf-8"))["facts"]
}


class Player:
    """Нажимает на кнопки: вызывает команды приложения по адресам, которыми пользуется интерфейс."""

    def __init__(self, app: App, monkeypatch: pytest.MonkeyPatch):
        self.app, self.screens = app, {}
        self.now = datetime.now(UTC) - timedelta(hours=1)
        monkeypatch.setattr(imports, "make_reader", lambda app: self)

    def get(self, path: str, **query: str) -> dict:
        module, _, rest = path.partition("/")
        return self.app.handler(module, "GET", f"/{rest}")(self.app, query)

    def post(self, path: str, **body: object) -> dict:
        module, _, rest = path.partition("/")
        return self.app.handler(module, "POST", f"/{rest}")(self.app, body)

    def key(self, name: str) -> str:
        found = self.app.catalog.by_name(name)
        assert found, name
        return found

    def qty(self, name: str) -> int | None:
        return self.app.store.data("stock", self.key(name)).get("qty")

    # Снимок сумки: цвет картинки говорит подставному распознавателю, что на ней.
    def read(self, images: list, hint: object, progress: object) -> tuple:
        return [Frame(images[0])], self.screens[images[0].getpixel((0, 0))]

    def close(self) -> None:
        pass

    def shoot(self, **seen: int) -> Image.Image:
        colour = (len(self.screens) + 1, 40, 40)
        self.screens[colour] = [
            Seen("stock", self.key(name.replace("_", " ")), qty, {}, 0.97, (0, 0, 20, 20), 0, [], "", [])
            for name, qty in seen.items()
        ]
        return Image.new("RGB", (40, 40), colour)

    def bring(self, *images: Image.Image) -> None:
        """Горячая клавиша, чтение, «Сохранить». Каждый раз проходит минута игры."""
        self.now += timedelta(minutes=1)
        for image in images:
            self.app.receive_capture(image, {"at": self.now.isoformat(), "source": "hotkey"})
        end = time.time() + 5
        while imports.desk_of(self.app).reading:
            assert time.time() < end, "чтение зависло"
            time.sleep(0.005)
        self.post("imports/apply")

    def card(self, card_id: str) -> dict:
        plan = self.get("today/plan", minutes="0")
        return next(card for card in plan["now"] + plan["blocked"] if card["id"] == card_id)

    def cards(self) -> dict[str, dict]:
        plan = self.get("today/plan", minutes="0")
        return {card["id"]: card for card in plan["now"] + plan["blocked"]}


@pytest.fixture
def player(app, monkeypatch) -> Player:
    return Player(app, monkeypatch)


def test_first_useful_scenario(player):
    """Снимок сумки и соседи → подарки и ужин → блюдо → список покупок → отметка → отмена."""
    player.bring(player.shoot(Яблоко=2, Помидор=6, Рис=8, Морковь=4, Бамбук=3), player.shoot(Слива=3, Пшеница=9, Белый_амур=1))
    for person in ("neighbor.1010", "neighbor.1009", "neighbor.1013"):
        player.post("neighbors/home", id=person, on=True)
        player.post("neighbors/bond", id=person, bond=4)
    gifts = {key: card for key, card in player.cards().items() if card["kind"] == "gift" and not card["blocked"]}
    assert gifts, "из полной сумки никому не нашлось подарка"

    dish = player.key("Томатный суп с рыбой")
    player.post("kitchen/known", id=dish, on=True)
    player.post("today/goal", type="dish", id=dish, qty=3)
    assert any(dish in card["gain"] or card["data"].get("dish") == dish or dish in card["id"] for card in player.cards().values())
    shopping = player.get("today/plan", minutes="0")["shopping"]
    assert any("Томатный суп с рыбой" in reason["text"] for row in shopping for reason in row["why"]), (
        "в списке покупок нет продуктов для цели"
    )

    card_id, gift = next((key, card) for key, card in gifts.items() if key in player.cards() and card["spend"])
    spent, before = next(iter(gift["spend"].items())), player.app.store.data("stock", next(iter(gift["spend"])))["qty"]
    change = player.post("today/done", id=card_id)["change_id"]
    assert player.app.store.data("stock", spent[0])["qty"] == before - spent[1]
    assert card_id not in player.cards()
    assert [row["id"] for row in player.get("today/plan")["done"]] == [card_id]
    player.app.store.undo(change)
    assert player.app.store.data("stock", spent[0])["qty"] == before
    assert card_id in player.cards()


def test_same_screens_again_change_nothing(player):
    first, second = player.shoot(Яблоко=5, Рис=7), player.shoot(Рис=7, Помидор=2)
    player.bring(first, second)
    once = {key: row.data for key, row in player.app.store.all("stock").items()}
    player.bring(first, second)
    player.bring(second)
    assert {key: row.data for key, row in player.app.store.all("stock").items()} == once
    assert (player.qty("Яблоко"), player.qty("Рис"), player.qty("Помидор")) == (5, 7, 2)


def test_partial_screen_keeps_the_rest_and_unknown_is_not_zero(player):
    player.bring(player.shoot(Яблоко=5, Рис=7, Помидор=0))
    player.bring(player.shoot(Рис=3))
    assert (player.qty("Яблоко"), player.qty("Рис"), player.qty("Помидор"), player.qty("Слива")) == (5, 3, 0, None)
    stock = player.app.day().stock
    assert stock.have(player.key("Помидор")) == 0
    assert stock.have(player.key("Слива")) is None


def random_planet(app: App, seed: int) -> None:
    """Любая планета, какая только может быть у игрока: от пустой сумки до полной, с целями и неприкосновенными вещами."""
    dice, catalog = random.Random(seed), app.catalog
    things = sorted(key for key, item in catalog.items.items() if item["kind"] in ("item", "crop", "critter", "forage", "recipe"))
    with app.store.change("Случайная планета") as change:
        change.merge("settings", "app", onboarded=True, chef_level=dice.randint(1, 10), farm_level=dice.randint(1, 10))
        for key in dice.sample(things, dice.choice((15, 120, 900))):
            change.put("stock", key, {"qty": dice.choice((0, 1, 1, 2, 3, 5, 12, 60))})
        for key in dice.sample(sorted(catalog.neighbors), dice.randint(1, len(catalog.neighbors))):
            change.put(
                "neighbor",
                key,
                {"home": dice.random() < 0.8, "bond": dice.choice((None, *range(1, 9))), "memo": dice.random() < 0.15},
            )
        for zone in dice.sample(("season-of-snowfall-h84", "hexia-h83"), dice.randint(0, 2)):
            change.put("zone", zone, {"open": True})
        for key in dice.sample(sorted(catalog.dishes), 60):
            change.put("recipe", key, {"known": True})
        for number, key in enumerate(dice.sample(sorted(catalog.dishes), 4) + dice.sample(sorted(app.store.all("stock")), 3)):
            change.put(
                "goal",
                f"goal{number}",
                {"type": "dish" if key in catalog.dishes else "item", "id": key, "qty": dice.randint(1, 4)},
            )
        for key in dice.sample(sorted(app.store.all("stock")), 8):
            change.put("keep", key, {"qty": dice.choice((None, 1, 2))})


@pytest.mark.parametrize("seed", range(12))
def test_nothing_is_promised_twice(app, seed):
    random_planet(app, seed)
    day = app.day()
    assert day.broken == []
    spent = Counter()
    for card in day.cards:
        if not card.blocked and not card.done:
            spent.update(card.spend)
    for item, qty in spent.items():
        have, keep = app.store.data("stock", item), app.store.data("keep", item)
        name = app.catalog.name(item)
        assert have, f"{name}: количество неизвестно, а план его тратит"
        assert qty <= have["qty"], f"{name}: обещано {qty}, есть {have['qty']}"
        if keep:
            assert keep["qty"] is not None, f"{name}: просили не тратить"
            assert qty <= max(0, have["qty"] - keep["qty"]), f"{name}: не осталось отложенного"


@pytest.mark.parametrize("seed", range(12))
def test_every_advice_explains_itself(app, seed):
    random_planet(app, seed)
    cards = app.day().cards
    assert len({card.id for card in cards}) == len(cards)
    for card in cards:
        assert card.why, card.title
        assert all(isinstance(text, str) and text.strip() for text in card.why), card.title
        assert card.minutes > 0, card.title
        assert 0 <= card.value <= 100, (card.title, card.value)
        assert set(card.facts) <= FACTS, (card.title, card.facts)


def test_sample_planet_covers_every_kind_of_advice(app):
    app.enter_demo()
    kinds = {card.kind for card in app.day().cards}
    assert {"talk", "gift", "dinner", "cook", "sell", "trip", "donate", "plant", "water", "harvest", "breed"} <= kinds
    assert app.day().broken == []


def test_advice_changes_right_after_the_bag_changes(player):
    apple = player.key("Яблоко")
    player.post("neighbors/home", id="neighbor.1010", on=True)
    assert "gift:neighbor.1010" not in player.cards() or player.card("gift:neighbor.1010")["blocked"]
    player.post("bag/set", id=apple, qty=1)
    assert player.card("gift:neighbor.1010")["spend"] == {apple: 1}
    player.post("bag/keep", id=apple, qty=None)
    left = player.cards().get("gift:neighbor.1010")
    assert left is None or apple not in left["spend"]


def test_works_without_internet_and_account(tmp_path, monkeypatch):
    real = socket.socket.connect

    def offline(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ("127.0.0.1", "::1"):
            raise OSError("сети нет")
        return real(self, address)

    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("сети нет")))
    core = App(tmp_path)
    try:
        random_planet(core, 3)
        assert core.day().cards
        with pytest.raises(UserError):
            core.update_catalog(lambda text, part: None)
        assert core.day().cards
    finally:
        core.close()


def test_catalogue_update_keeps_progress(app, monkeypatch):
    random_planet(app, 5)
    before = {kind: app.store.all(kind) for kind in ("stock", "neighbor", "recipe", "goal", "keep")}
    fresh = json.loads(json.dumps(app.catalog.data))
    gone = next(iter(before["stock"]))
    fresh["meta"]["built_at"] = "2027-02-01"
    fresh["items"].pop(gone)
    monkeypatch.setattr(catalog_build, "build", lambda progress: fresh)
    app.update_catalog(lambda text, part: None)
    assert app.catalog.version == "2027-02-01"
    assert {kind: app.store.all(kind) for kind in before} == before
    assert app.day().broken == [], "предмет исчез из справочника, а план из-за этого сломался"
    app.close()
    reopened = App(app.folder)
    assert reopened.catalog.version == "2027-02-01"
    reopened.close()
