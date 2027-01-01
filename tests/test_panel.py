"""Настройка панели без открытия окна поверх рабочего стола."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

if sys.platform != "win32":
    pytest.skip("только Windows", allow_module_level=True)

from petitka.desktop import window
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


def test_webview_pixels_are_transparent_even_before_the_first_frame():
    from webview.platforms.edgechromium import WinForms

    from petitka.desktop.panel import shape_panel

    class TestWindow(WinForms.Form):
        pass

    form = TestWindow()
    try:
        from System.Drawing import Color

        form.webview = SimpleNamespace(Region=None, DefaultBackgroundColor=Color.Black)
        shape_panel(form, [])
        assert form.webview.DefaultBackgroundColor.A == 0
        assert not form.webview.Region.IsVisible(20, 20)
        shape_panel(form, [[10, 10, 80, 60, 12]])
        assert form.webview.Region.IsVisible(30, 30)
        assert not form.webview.Region.IsVisible(120, 100)
        assert form.Opacity == 1
        shape_panel(form, None)
        assert form.webview.DefaultBackgroundColor == form.BackColor
        assert form.webview.Region is None
    finally:
        form.Dispose()


def test_background_only_follows_slider_and_survives_restart(app, desktop, monkeypatch):
    values = []
    desktop._backdrop = SimpleNamespace(set_opacity=values.append)
    monkeypatch.setattr(desktop, "_in_window", lambda work: work())
    assert desktop.status()["opacity"] == 0
    routes.compact(app, {"opacity": 0.73, "preview": True})
    assert values == [0.73] and desktop.status()["opacity"] == 0
    for value in (1, 0, 0.37):
        assert routes.compact(app, {"opacity": value})["opacity"] == value
        assert values[-1] == value
    assert Desktop(app, "").status()["opacity"] == 0.37
    for value in (-1, 1.5, "21", True, None, float("nan")):
        with pytest.raises(UserError):
            routes.compact(app, {"opacity": value, "preview": True})


def test_panel_layout_is_a_device_setting(app, desktop):
    layout = {"tabs": ["codes", "today"], "tools": ["voice"], "size": "large", "labels": False}
    app.enter_demo()
    assert routes.compact(app, layout)["tabs"] == ["codes", "today"]
    app.leave_demo()
    assert {key: desktop.status()[key] for key in layout} == layout
    for key, value in [
        ("tabs", []),
        ("tabs", ["oops"]),
        ("tabs", [None]),
        ("tabs", ["today", "today"]),
        ("tabs", ["today", "shopping", "catch", "tasks", "market", "codes"]),
        ("tools", ["close"]),
        ("size", 48),
        ("labels", "true"),
    ]:
        with pytest.raises(UserError):
            routes.compact(app, {"size": "small", key: value})
    assert desktop.status()["size"] == "large"
    assert routes.compact(app, {"tools": []})["tools"] == []
    assert routes.compact(app, {"tabs": ["today", "shopping", "tasks", "market", "codes"]})["tabs"][-1] == "codes"  # ряд из 1.2.0
    fresh = routes.compact(app, {"reset": True})
    assert (fresh["size"], fresh["labels"], fresh["tools"]) == ("normal", True, ["find", "voice", "shot"])
    assert "catch" in fresh["tabs"]


def test_overlay_shortcuts_are_independent_and_survive_a_busy_key(app, desktop):
    from petitka.desktop import hotkey

    taken = hotkey.Listener(lambda: None)
    taken.start()
    app.save_settings(panel_hotkey="ctrl+alt+shift+f18", swap_hotkey="ctrl+alt+shift+f20")
    try:
        assert taken.assign(hotkey.parse("ctrl+alt+shift+f20"))
        desktop._start_shortcuts()
        assert desktop.status()["panel_registered"] and not desktop.status()["panel_error"]
        assert not desktop.status()["swap_registered"] and "F20" in desktop.status()["swap_error"]
        swapped = routes.hotkey(app, {"target": "swap", "hotkey": "Ctrl+Alt+Shift+F17"})
        assert swapped["swap_registered"] and swapped["swap_error"] is None
        assert routes.hotkey(app, {"target": "panel", "hotkey": "Ctrl+Alt+Shift+F19"})["panel_hotkey"] == "ctrl+alt+shift+f19"
        for text in ("Ctrl+Alt+Shift+F20", "Ctrl+Alt+Shift+F17", "None", "ctrl+shift+s", "alt+a"):
            with pytest.raises(UserError):
                routes.hotkey(app, {"target": "panel", "hotkey": text})
        assert desktop.status()["panel_hotkey"] == app.settings()["panel_hotkey"] == "ctrl+alt+shift+f19"
        assert app.settings()["hotkey"] == "ctrl+shift+s"
    finally:
        desktop._stop_shortcuts()
        taken.stop()


def test_saved_shortcut_of_the_overlay_wins_over_the_new_one(app, desktop):
    app.save_settings(panel_hotkey="ctrl+alt+shift+f16", swap_hotkey="ctrl+alt+shift+f16")
    try:
        desktop._start_shortcuts()
        status = desktop.status()
        assert status["panel_registered"] and not status["panel_error"]
        assert not status["swap_registered"] and "уже управляет" in status["swap_error"]
    finally:
        desktop._stop_shortcuts()


class FakeWindow:
    """Окно pywebview в том объёме, который нужен для обмена."""

    def __init__(self, handle: int, route: str):
        self.events = SimpleNamespace(shown=SimpleNamespace(wait=lambda _seconds: True))
        webview = SimpleNamespace(Source=SimpleNamespace(Fragment=route and "#" + route))
        self.native = SimpleNamespace(Handle=SimpleNamespace(ToInt64=lambda: handle), webview=webview)


@pytest.fixture
def windows(desktop, monkeypatch):
    """Журнал обмена: что свернули, показали и какой раздел куда передали."""
    log = []
    desktop._main = FakeWindow(1, "/market/racks")
    monkeypatch.setattr(desktop, "_in_window", lambda work: work())
    monkeypatch.setattr(window.win32, "minimize", lambda handle: log.append(("minimize", handle)))
    monkeypatch.setattr(window.win32, "bring_to_front", lambda handle: log.append(("front", handle)))
    monkeypatch.setattr(window.win32, "is_active", lambda handle: handle == desktop.active)
    desktop.active = 1

    def open_panel(route=""):
        desktop._panel, desktop._panel_hidden = FakeWindow(2, route), False
        log.append(("open", route))

    def set_visible(show):
        desktop._panel_hidden = not show
        log.append(("visible", show))

    def publish(kind, **data):
        if kind == "route":
            log.append((data["view"], data["route"]))

    monkeypatch.setattr(desktop, "_open_panel", open_panel)
    monkeypatch.setattr(desktop, "_set_visible", set_visible)
    monkeypatch.setattr(desktop._app.events, "publish", publish)
    return log


def test_window_turns_into_the_overlay_and_back_with_the_same_section(app, desktop, windows):
    assert routes.swap(app, {"overlay": True})["compact"] is True
    assert windows == [("minimize", 1), ("open", "/market/racks")]
    windows.clear()
    desktop._panel.native.webview.Source.Fragment = "#/catch"
    assert routes.swap(app, {"overlay": False})["compact"] is False
    assert windows == [("main", "/catch"), ("visible", False), ("front", 1)]


def test_swap_key_leaves_the_window_the_player_is_using(desktop, windows):
    desktop.swap()
    desktop.active = 7  # игра
    windows.clear()
    desktop.swap()
    assert ("front", 1) in windows
    desktop.active = 1
    windows.clear()
    desktop.swap()
    assert windows == [("minimize", 1), ("compact", "/market/racks"), ("visible", True)]


def test_empty_address_of_the_window_is_the_today_page(desktop, windows):
    desktop._main = FakeWindow(1, "")
    desktop.swap(True)
    assert windows[-1] == ("open", "/today")
