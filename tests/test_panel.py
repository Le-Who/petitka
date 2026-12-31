"""Настройка панели без открытия окна поверх рабочего стола."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

if sys.platform != "win32":
    pytest.skip("только Windows", allow_module_level=True)

from petitka.desktop.window import Desktop
from petitka.modules import desktop as routes
from petitka.web import UserError


@pytest.fixture
def desktop(app):
    app.desktop = Desktop(app, "http://127.0.0.1:1/?t=x")
    return app.desktop


def test_translucent_default_and_saved_preference_with_panel_closed(app, desktop):
    assert routes.status(app, {})["opacity"] == 0.84
    assert not routes.compact(app, {"opacity": 1})["compact"]
    assert app.settings()["compact_opacity"] == 1
    app.enter_demo()
    assert desktop.status()["opacity"] == 1
    routes.compact(app, {"opacity": 0.57})
    app.leave_demo()
    assert desktop.status()["opacity"] == 0.57


def test_drag_previews_the_window_without_changing_the_plan(app, desktop, monkeypatch):
    form = SimpleNamespace(Opacity=desktop.status()["opacity"])
    desktop._panel = SimpleNamespace(native=form)
    monkeypatch.setattr(desktop, "_in_window", lambda work: work())
    events = []
    monkeypatch.setattr(app.events, "publish", lambda kind, **data: events.append((kind, data)))
    before = app.store.version
    routes.compact(app, {"opacity": 0.68, "preview": True})
    assert form.Opacity == 0.68
    assert app.store.version == before
    assert not events

    routes.compact(app, {"opacity": 0.6})
    assert form.Opacity == desktop.status()["opacity"] == 0.6
    assert events == [("desktop", desktop.status())]


def test_panel_stays_readable_and_rejects_bad_values(app, desktop):
    assert routes.compact(app, {"opacity": 0})["opacity"] == 0.35
    for value in (False, "1", float("nan"), float("inf")):
        with pytest.raises(UserError):
            routes.compact(app, {"opacity": value})
    assert desktop.status()["opacity"] == 0.35
