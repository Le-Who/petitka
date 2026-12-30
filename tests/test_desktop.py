"""Окна Windows: место окон, снимок, горячая клавиша, один экземпляр, ярлык и ответы без окна."""

from __future__ import annotations

import ctypes
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

if sys.platform != "win32":
    pytest.skip("только Windows", allow_module_level=True)

from PIL import Image, ImageDraw

from petitka.desktop import capture, hotkey, instance, shortcut
from petitka.desktop.win32 import Monitor, Rect, Window
from petitka.desktop.window import Desktop, WindowMemory, fit
from petitka.modules import desktop as routes
from petitka.web import UserError

MAIN = Monitor(Rect(0, 0, 1920, 1080), Rect(0, 0, 1920, 1040), True, 1.0)
LEFT = Monitor(Rect(-2560, 0, 0, 1440), Rect(-2560, 0, 0, 1400), False, 1.5)


# Место окон ---------------------------------------------------------------------------


def test_window_returns_to_its_monitor_while_it_is_connected():
    saved = Rect(-2000, 100, -800, 900)
    assert fit(saved, (1280, 840), [MAIN, LEFT]) == saved


def test_window_moves_to_the_main_monitor_when_its_own_is_gone():
    place = fit(Rect(-2000, 100, -800, 900), (1280, 840), [MAIN])
    assert place == Rect(320, 100, 1600, 940)


def test_window_never_exceeds_a_small_scaled_screen():
    small = Monitor(Rect(0, 0, 1920, 1080), Rect(0, 0, 1920, 1020), True, 1.5)
    assert fit(None, (1280, 840), [small]) == Rect(0, 0, 1920, 1020)


def test_window_partly_outside_the_screen_is_pulled_back():
    assert fit(Rect(1700, 900, 2700, 1600), (1280, 840), [MAIN]) == Rect(920, 340, 1920, 1040)


def test_panel_opens_at_the_right_edge():
    assert fit(None, (360, 640), [MAIN], right_edge=True) == Rect(1560, 200, 1920, 840)


@pytest.mark.parametrize("content", ["{broken", "[]", '{"main": [1, 2]}', '{"main": [500, 500, 100, 100]}'])
def test_damaged_window_file_is_forgotten(tmp_path: Path, content: str):
    (tmp_path / "window.json").write_text(content, "utf-8")
    assert WindowMemory(tmp_path / "window.json").rect("main") is None


# Снимок -----------------------------------------------------------------------------------


def test_region_survives_a_resolution_change():
    region = capture.normalized(Rect(-1900, 200, -1400, 500), Rect(-2000, 100, -1000, 700))
    assert region == {"x": 0.1, "y": 0.16667, "w": 0.5, "h": 0.5}
    assert capture.crop_box(region, 2000, 1200) == Rect(200, 200, 1200, 800)


def test_whole_window_means_no_region():
    assert capture.normalized(Rect(0, 0, 800, 600), Rect(0, 0, 800, 600)) is None
    assert capture.crop_box(None, 800, 600) == Rect(0, 0, 800, 600)


def _window(title: str, kind: str = "UnityWndClass", process: int = 1) -> Window:
    return Window(1, title, kind, process)


def test_game_is_not_confused_with_a_browser_tab_about_it():
    tab, launcher, game = _window("Petit Planet guide - Browser", "Chrome_WidgetWin_1"), _window("Petit Planet Launcher"), \
        _window("Petit Planet")
    assert capture.find_game([tab, launcher, game]) is game
    assert capture.find_game([tab]) is None


def test_player_can_point_at_another_window():
    cloud = _window("Облачная игра", "Chrome_WidgetWin_1")
    assert capture.find_game([_window("Petit Planet"), cloud], "облачная") is cloud


def test_black_picture_is_recognised_despite_light_window_corners():
    picture = Image.new("RGB", (600, 400))
    picture.putpixel((0, 0), (200, 200, 200))
    assert capture.is_black(picture)
    ImageDraw.Draw(picture).rectangle((10, 10, 90, 40), fill="white")
    assert not capture.is_black(picture)


# Горячая клавиша ------------------------------------------------------------------------


@pytest.mark.parametrize(("typed", "saved"), [("Ctrl+Shift+S", "ctrl+shift+s"), ("shift + ctrl + ы", "ctrl+shift+s"),
                                              ("F9", "f9"), ("alt+control+1", "ctrl+alt+1")])
def test_hotkey_is_understood(typed: str, saved: str):
    assert hotkey.parse(typed).text == saved


@pytest.mark.parametrize("typed", ["", "s", "ctrl+c", "ctrl+shift", "ctrl+shift+a+b", "ctrl+shift+ё"])
def test_unsuitable_hotkey_is_explained(typed: str):
    with pytest.raises(UserError):
        hotkey.parse(typed)


def test_taken_hotkey_is_reported_and_the_old_one_stays():
    settings = {"hotkey": "ctrl+alt+shift+f22", "region": None, "window_title": None}
    shots = capture.Capture(lambda *_: None, lambda: settings, settings.update)
    register = ctypes.windll.user32
    assert register.RegisterHotKey(None, 77, 0x7, 0x86)  # Ctrl+Alt+Shift+F23 занята «другой программой»
    shots.start()
    try:
        with pytest.raises(UserError, match="занято"):
            shots.set_hotkey("ctrl+alt+shift+f23")
        assert (shots.status()["hotkey"], shots.status()["registered"]) == ("ctrl+alt+shift+f22", True)
        assert settings["hotkey"] == "ctrl+alt+shift+f22"
        assert shots.set_hotkey("ctrl+alt+shift+f24")["hotkey"] == settings["hotkey"] == "ctrl+alt+shift+f24"
    finally:
        shots.stop()
        register.UnregisterHotKey(None, 77)
    assert shots.status()["registered"] is False


# Второй запуск, ярлык, ссылки ---------------------------------------------------------------


def test_second_launch_wakes_the_first_copy():
    import threading
    called, name = threading.Event(), "PetitkaTests"
    assert instance.single_instance(name)
    instance.on_second_launch(called.set)
    second = f"from petitka.desktop.instance import single_instance as one; print(one({name!r}))"
    result = subprocess.run([sys.executable, "-c", second], capture_output=True, text=True, timeout=30,
                            cwd=Path(instance.__file__).parents[2])
    assert result.stdout.strip() == "False", result.stderr
    assert called.wait(3)


def test_shortcut_starts_the_portable_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    launcher = tmp_path / "Мои игры" / "Петитка.exe"
    launcher.parent.mkdir()
    launcher.touch()
    monkeypatch.setenv("PETITKA_LAUNCHER", str(launcher))
    link = shortcut.write(tmp_path / "Петитка.lnk", shortcut.launch_command(), tmp_path / "нет.ico")
    content = link.read_bytes()
    assert all(name.encode("utf-16-le") in content for name in ("Мои игры", "Петитка.exe"))
    assert "-m petitka".encode("utf-16-le") not in content


@pytest.fixture
def app(tmp_path: Path) -> SimpleNamespace:
    settings = {"theme": "night", "compact_opacity": 1.0}
    return SimpleNamespace(folder=tmp_path, settings=lambda: settings, desktop=None, capture=None)


@pytest.mark.parametrize("url", ["http://example.com", "file:///C:/Windows", "javascript:alert(1)", "https://", ""])
def test_only_https_links_open_outside(app: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, url: str):
    opened: list[str] = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    desktop = Desktop(app, "http://127.0.0.1:1/?t=x")
    with pytest.raises(UserError):
        desktop.open_external(url)
    desktop.open_external("https://example.com/a")
    assert opened == ["https://example.com/a"]


def test_routes_explain_themselves_without_a_window(app: SimpleNamespace):
    assert routes.status(app, {}) == {"available": False}
    for (method, _path), handler in routes.router.handlers.items():
        if method == "POST":
            with pytest.raises(UserError):
                handler(app, {})
