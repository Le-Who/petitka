"""«Сегодня», сумка и настройки: отметки, выбор под время, защита запаса, копии, очистка."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from petitka import news
from petitka.modules import bag, settings, today
from petitka.plan import Card, adjust, pick
from petitka.web import UserError


def card(name: str, value: float, minutes: float, **more) -> Card:
    return Card(name, "kitchen", more.pop("kind", "cook"), name, ["причина"], minutes, value, "/kitchen", **more)


def test_short_time_takes_the_best_per_minute():
    now, later = pick([card("долго", 90, 15), card("быстро", 40, 2), card("средне", 50, 5)], 10)
    assert {row.id for row in now} == {"быстро", "средне"}
    assert [row.id for row in later] == ["долго"]


def test_daily_chance_goes_before_an_equal_one():
    now, later = pick([card("когда угодно", 50, 6), card("сгорит", 50, 6, daily=True)], 10)
    assert [row.id for row in now] == ["сгорит"]
    assert [row.id for row in later] == ["когда угодно"]


def test_talk_and_gift_of_one_person_stay_together():
    rows = [card("разговор", 50, 1, kind="talk", person="neighbor.11"), card("подарок", 80, 9, kind="gift", person="neighbor.11"),
            card("суп", 60, 4)]
    now, later = pick(rows, 5)
    assert [row.id for row in now] == ["суп"]
    assert {row.id for row in later} == {"разговор", "подарок"}


def test_free_play_shows_everything_that_can_be_done():
    now, later = pick([card("есть", 10, 60), card("нечем", 99, 1, blocked="Не хватает риса"), card("сделано", 99, 1, done=True)], None)
    assert [row.id for row in now] == ["есть"]
    assert later == []


def first_gift(app):
    gift = next(row for row in app.day().cards if row.kind == "gift" and row.spend and not row.blocked)
    item, qty = next(iter(gift.spend.items()))
    return gift, item, qty, app.store.data("stock", item)["qty"]


def test_unticking_returns_what_was_spent_even_after_other_actions(app):
    app.enter_demo()
    gift, item, qty, before = first_gift(app)
    change_id = today.done(app, {"id": gift.id})["change_id"]
    with app.store.change("Ещё одно дело", "action") as change:
        adjust(app, change, {}, {item: 4})
    today.undone(app, {"id": gift.id})
    assert app.store.data("stock", item)["qty"] == before + 4
    assert not app.day().ctx.is_done(gift.id)
    assert app.store.undo(change_id)["status"] == "already", "вторая отмена того же дела вернула бы предмет дважды"


def test_a_fresh_count_is_trusted_more_than_an_undo(app):
    app.enter_demo()
    gift, item, qty, before = first_gift(app)
    today.done(app, {"id": gift.id})
    with app.store.change("Пересчёт", observed_at="2026-12-30T12:00:00+00:00") as change:
        change.put("stock", item, {"qty": 7})
    today.undone(app, {"id": gift.id})
    assert app.store.data("stock", item)["qty"] == 7
    assert not app.day().ctx.is_done(gift.id)


def test_an_action_does_not_make_an_old_count_fresh(app):
    app.enter_demo()
    gift, item, qty, before = first_gift(app)
    seen = app.store.get("stock", item)
    today.done(app, {"id": gift.id})
    after = app.store.get("stock", item)
    assert (after.observed_at, after.source, after.data["qty"]) == (seen.observed_at, seen.source, before - qty)


def test_unticking_after_a_restored_backup_keeps_everything_else(app):
    """Отметка из копии принадлежит изменению «Восстановление». Отменять его целиком нельзя."""
    apple = app.catalog.by_name("Яблоко")
    for body in ({"id": "neighbor.1010", "home": True},):
        today.resident(app, body)
    bag.set_count(app, {"id": apple, "qty": 3})
    today.done(app, {"id": "gift:neighbor.1010"})
    content = settings.backup(app, {}).content
    settings.wipe(app, {})
    settings._restore(app, content)
    today.undone(app, {"id": "gift:neighbor.1010"})
    assert app.store.data("stock", apple)["qty"] == 3
    assert app.store.data("neighbor", "neighbor.1010")["home"] is True


def test_sample_planet_cannot_wipe_or_replace_real_data(app):
    bag.set_count(app, {"id": app.catalog.by_name("Яблоко"), "qty": 5})
    content = settings.backup(app, {}).content
    app.enter_demo()
    with pytest.raises(UserError):
        settings.wipe(app, {})
    with pytest.raises(UserError):
        settings._restore(app, content)
    app.leave_demo()
    assert app.store.data("stock", app.catalog.by_name("Яблоко"))["qty"] == 5


def test_same_card_cannot_be_ticked_twice(app):
    app.enter_demo()
    gift = next(row for row in app.day().cards if row.kind == "talk")
    today.done(app, {"id": gift.id})
    with pytest.raises(UserError):
        today.done(app, {"id": gift.id})


def test_shopping_tick_lasts_until_the_next_day(app):
    app.enter_demo()
    row = today.shopping_view(app)[0]
    today.got(app, {"key": row["key"], "on": True})
    assert next(other for other in today.shopping_view(app) if other["key"] == row["key"])["got"]
    today.got(app, {"key": row["key"], "on": False})
    assert not any(other["got"] for other in today.shopping_view(app))


def test_one_broken_section_leaves_the_rest_of_the_plan(app, monkeypatch):
    app.enter_demo()

    def broken(ctx, stock):
        raise RuntimeError("ошибка в расчёте")

    monkeypatch.setattr(app.modules["kitchen"], "plan", broken)
    app._day = None
    answer = today.plan(app, {"minutes": "0"})
    assert answer["broken"] == ["kitchen"]
    assert {row["module"] for row in answer["now"]} >= {"neighbors", "travel", "farm"}


def test_protected_stock_is_visible_on_the_item_card(app):
    apple = app.catalog.by_name("Яблоко")
    bag.set_count(app, {"id": apple, "qty": 5})
    bag.keep(app, {"id": apple, "qty": 2})
    assert app.day().stock.free(apple) == 3
    bag.keep(app, {"id": apple, "qty": None})
    assert app.day().stock.free(apple) == 0
    bag.keep(app, {"id": apple, "qty": 0})
    assert app.day().stock.free(apple) == 5


def test_every_catalogue_item_has_a_card(app):
    for key in app.catalog.items:
        assert bag.item_card(app, {"id": key})["item"]["ru"]


def test_start_over_clears_progress_but_keeps_settings_and_can_be_undone(app):
    app.save_settings(chef_level=7)
    bag.set_count(app, {"id": app.catalog.by_name("Яблоко"), "qty": 5})
    today.use_code(app, {"code": "PETIT", "used": True})
    with app.store.change("Новый вид записи") as change:
        change.put("что-то новое", "ключ", {"поле": 1})
    change_id = settings.wipe(app, {})["change_id"]
    assert app.store.kinds() == ["settings"] or all(not app.store.all(kind) for kind in app.store.kinds() if kind != "settings")
    assert app.settings()["chef_level"] == 7
    assert list((app.folder / "backups").glob("перед очисткой*.petitka"))
    app.store.undo(change_id)
    assert app.store.data("stock", app.catalog.by_name("Яблоко"))["qty"] == 5


def test_backup_moves_to_another_computer(app, tmp_path):
    from petitka.app import App
    bag.set_count(app, {"id": app.catalog.by_name("Яблоко"), "qty": 5})
    copy = settings.backup(app, {})
    other = App(tmp_path / "другой")
    file = tmp_path / copy.name
    file.write_bytes(copy.content)
    settings.restore(other, file, {})
    assert other.store.data("stock", other.catalog.by_name("Яблоко"))["qty"] == 5
    other.close()


def test_sample_planet_never_touches_real_data(app):
    bag.set_count(app, {"id": app.catalog.by_name("Яблоко"), "qty": 5})
    before = app.own_store.export()["records"]
    settings.switch_demo(app, {"on": True})
    for row in [row for row in app.day().cards if not row.blocked and not row.done][:6]:
        if not app.day().card(row.id) or app.day().card(row.id).done:
            continue
        today.done(app, {"id": row.id})
    settings.switch_demo(app, {"on": False})
    assert app.own_store.export()["records"] == before


def test_timers_are_in_the_future_and_events_are_not_over(app):
    app.enter_demo()
    answer = today.game_now(app, {})
    assert answer["timers"] == sorted(answer["timers"], key=lambda row: row["at"])
    now = app.clock().now
    assert all(datetime.fromisoformat(row["at"]) > now for row in answer["timers"])
    assert all(row["until"] is None or datetime.fromisoformat(row["until"]) > now for row in news.events(app))
    assert now == datetime(2026, 12, 30, 11, 0, tzinfo=UTC)
