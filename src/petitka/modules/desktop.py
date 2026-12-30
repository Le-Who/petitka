"""Команды окна: панель рядом с игрой, снимок, ярлык, выбор файлов."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..web import Router, UserError

if TYPE_CHECKING:
    from ..app import App
    from ..desktop import Desktop
    from ..desktop.capture import Capture

router = Router("desktop")


def _desktop(app: App) -> Desktop:
    if app.desktop is None:
        raise UserError("Это работает только в окне Петитки, а сейчас она открыта в браузере.")
    return app.desktop


def _capture(app: App) -> Capture:
    if app.capture is None:
        raise UserError("Снимок по клавише работает только в окне Петитки. Здесь можно вставить картинку через Ctrl+V.")
    return app.capture


@router.get("/status")
def status(app: App, query: dict) -> dict:
    """Состояние окон и снимка в одном словаре. "window" описывает найденное окно игры."""
    window = app.desktop.status() if app.desktop else {"available": False}
    return {**window, **(app.capture.status() if app.capture else {})}


@router.post("/compact", waits=True)
def compact(app: App, body: dict) -> dict:
    """{"show": bool} и/или {"opacity": 0.35..1}."""
    desktop = _desktop(app)
    if "opacity" in body:
        if not isinstance(body["opacity"], int | float):
            raise UserError("Прозрачность задаётся числом.")
        desktop.compact_opacity(body["opacity"])
    if "show" in body:
        desktop.compact(bool(body["show"]))
    return desktop.status()


@router.post("/on_top", waits=True)
def on_top(app: App, body: dict) -> dict:
    desktop = _desktop(app)
    desktop.on_top(bool(body.get("on")))
    return desktop.status()


@router.post("/hotkey", waits=True)
def hotkey(app: App, body: dict) -> dict:
    return _capture(app).set_hotkey(str(body.get("hotkey", "")))


@router.post("/region", waits=True)
def region(app: App, body: dict) -> dict:
    """{"action": "select" | "clear"}. Выбор мышью отвечает, когда игрок закончил: {"selected": bool, "region": ...}."""
    capture = _capture(app)
    return capture.clear_region() if body.get("action") == "clear" else capture.select_region()


@router.post("/grab", waits=True)
def grab(app: App, body: dict) -> dict:
    return _capture(app).grab()


@router.post("/shortcut", waits=True)
def shortcut(app: App, body: dict) -> dict:
    """{"place": "desktop" | "start"}."""
    return {"path": str(_desktop(app).create_shortcut(str(body.get("place", "desktop"))))}


@router.post("/open", waits=True)
def open_link(app: App, body: dict) -> dict:
    _desktop(app).open_external(str(body.get("url", "")))
    return {}


@router.post("/pick", waits=True)
def pick(app: App, body: dict) -> dict:
    """{"kind": "images" | "video" | "backup"}. Пустой список, если игрок закрыл окно выбора."""
    return {"files": [str(path) for path in _desktop(app).pick_files(str(body.get("kind", "")))]}
