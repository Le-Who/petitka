"""Одна закреплённая цель на планету. Ручная отметка не меняет сумку."""

import pytest

from petitka.modules import bag, settings, today
from petitka.web import UserError

SHELLS = {"name": "Собрать ракушки", "current": 7, "target": 15}


def test_manual_pin_updates_both_windows_and_respects_the_planet(app):
    assert today.plan(app, {})["pinned"] is None
    pin = today.pin(app, SHELLS)["pinned"]
    assert pin["name"] == SHELLS["name"] and pin["current"] == 7
    tick = today.pin_step(app, {"id": pin["id"], "step": 1})
    assert today.plan(app, {})["pinned"]["current"] == 8
    assert not app.store.all("stock")
    today.undo(app, tick)
    assert today.pinned(app)["current"] == 7
    app.enter_demo()
    assert today.pinned(app) is None
    today.pin(app, dict(SHELLS, current=0))
    app.leave_demo()
    assert today.pinned(app)["current"] == 7
    backup = settings.backup(app, {}).content
    today.unpin(app, {"id": pin["id"]})
    assert today.pinned(app) is None
    settings._restore(app, backup)
    assert today.pinned(app) == pin


def test_linked_pin_tracks_bag_and_goal_removal_is_undoable(app):
    item = app.catalog.by_name("Яблоко")
    today.add_goal(app, {"type": "item", "id": item, "qty": 9})
    key = today.goals(app)[0]["goal"]
    pin = today.pin(app, {"goal": key})["pinned"]
    assert pin["goal"] == key and pin["current"] == 0
    bag.set_count(app, {"id": item, "qty": 6})
    assert today.pinned(app)["current"] == 6
    today.add_goal(app, {"type": "item", "id": item, "qty": 5})
    assert today.pinned(app)["target"] == 5
    with pytest.raises(UserError):
        today.pin_step(app, {"id": pin["id"], "step": -1})
    result = today.remove_goal(app, {"goal": key})
    assert today.pinned(app) is None
    today.undo(app, result)
    assert today.pinned(app)["goal"] == key


def test_pin_rejects_bad_input_and_stale_actions(app):
    pin = today.pin(app, SHELLS)["pinned"]
    for fields in ({"current": True}, {"name": " "}, {"goal": "?"}, {"target": 0}, {"current": 18}, {"target": 1.5}):
        with pytest.raises(UserError):
            today.pin(app, {**SHELLS, **fields})
    next_pin = today.pin(app, {**SHELLS, "current": 15})["pinned"]
    with pytest.raises(UserError):
        today.pin_step(app, {"id": pin["id"], "step": -1})
    with pytest.raises(UserError):
        today.unpin(app, {"id": pin["id"]})
    with pytest.raises(UserError):
        today.pin_step(app, {"id": next_pin["id"], "step": 2})
    today.pin_step(app, {"id": next_pin["id"], "step": 1})
    assert today.pinned(app)["current"] == next_pin["current"] == 15
