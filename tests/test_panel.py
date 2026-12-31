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


def test_buttons_by_default_even_with_an_old_opacity_preference(app, desktop):
    with app.store.change("Настройки 1.1.0") as change:
        change.put("settings", "app", {"compact_opacity": 0.42, "theme": "night"})
    assert routes.status(app, {})["buttons"] is True
    assert app.settings()["theme"] == "night"
    assert not routes.compact(app, {"buttons": False})["compact"]
    assert app.settings()["compact_buttons"] is False
    app.enter_demo()
    assert desktop.status()["buttons"] is False
    routes.compact(app, {"buttons": True})
    app.leave_demo()
    assert desktop.status()["buttons"] is True


def test_view_change_notifies_both_windows(app, desktop, monkeypatch):
    events = []
    monkeypatch.setattr(app.events, "publish", lambda kind, **data: events.append((kind, data)))
    routes.compact(app, {"buttons": False})
    assert events == [("desktop", desktop.status())]
    assert events[0][1]["buttons"] is False


def test_panel_rejects_invalid_modes(app, desktop):
    for value in (0, "false", None, [], 0.5):
        with pytest.raises(UserError):
            routes.compact(app, {"buttons": value})
    assert desktop.status()["buttons"] is True


def test_old_slider_cannot_dim_the_buttons(app, desktop, monkeypatch):
    form = SimpleNamespace(Opacity=1.0)
    desktop._panel = SimpleNamespace(native=form)
    monkeypatch.setattr(desktop, "_in_window", lambda work: work())
    routes.compact(app, {"opacity": 0.58, "preview": True})
    assert form.Opacity == 1


def test_only_controls_belong_to_the_window_and_keep_their_full_color():
    from webview.platforms.edgechromium import WinForms

    from petitka.desktop.window import _shape_panel

    form = WinForms.Form()
    try:
        from System.Drawing import Size

        form.FormBorderStyle = getattr(WinForms.FormBorderStyle, "None")
        form.ClientSize = Size(360, 640)
        assert form.Handle and not form.Visible
        bounds = form.Bounds
        _shape_panel(form, [])
        assert not form.Region.IsVisible(20, 20)
        _shape_panel(form, [[10, 12, 72, 62, 16], [80, 12, 140, 62, 16]])
        assert form.Opacity == 1
        assert str(form.FormBorderStyle) == "None"
        assert form.Region.IsVisible(40, 35) and form.Region.IsVisible(110, 35)
        assert not form.Region.IsVisible(75, 35)  # просвет между кнопками
        assert not form.Region.IsVisible(10, 12)  # скруглённый угол
        assert not form.Region.IsVisible(62, 150)  # игра под кнопками
        _shape_panel(form, [[10, 12, 72, 62, 16], [10, 70, 180, 220, 12]])
        assert form.Region.IsVisible(62, 150)
        assert not form.Region.IsVisible(110, 35)
        _shape_panel(form, None)
        assert form.Region is None and str(form.FormBorderStyle) == "Sizable"
        assert form.Opacity == 1
        assert form.Bounds == bounds
        _shape_panel(form, [[10, 12, 72, 62, 16]])
        assert form.Bounds == bounds
    finally:
        form.Dispose()
