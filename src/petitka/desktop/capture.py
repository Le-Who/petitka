"""Снимок игры по горячей клавише. Приложение видит только картинку экрана и не вмешивается в игру."""

from __future__ import annotations

import logging
import os
import threading
import winsound
from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image, ImageGrab

from ..store import utc_now
from ..web import UserError
from . import hotkey, win32
from .overlay import RegionOverlay
from .win32 import Rect

GAME_TITLES = ("petit planet", "маленькая планета")
# Браузеры, мессенджеры и проводник: у вкладки или папки про игру похожий заголовок, но это не игра.
OTHER_PROGRAMS = {"Chrome_WidgetWin_1", "MozillaWindowClass", "CabinetWClass", "Notepad"}
BLACK, LIGHT_SHARE = 8, 0.001
BLACK_HINT = "Снимок получился чёрным. Переключите игру в настройках графики на оконный режим без рамки и попробуйте ещё раз."
log = logging.getLogger("petitka")


@dataclass(frozen=True)
class Target:
    """Что снимаем: окно игры или, если его нет, монитор под курсором."""

    window: win32.Window | None
    rect: Rect


def find_game(windows: list[win32.Window], chosen: str | None = None) -> win32.Window | None:
    """Окно с заголовком из настроек важнее. Точное название игры важнее похожего."""
    others = [window for window in windows if window.process != os.getpid()]
    if chosen:
        wanted = chosen.casefold()
        if found := next((window for window in others if wanted in window.title.casefold()), None):
            return found
    games = [
        window
        for window in others
        if window.kind not in OTHER_PROGRAMS and any(title in window.title.casefold() for title in GAME_TITLES)
    ]
    return min(games, key=lambda window: window.title.strip().casefold() not in GAME_TITLES, default=None)


def crop_box(region: dict | None, width: int, height: int) -> Rect:
    """Доли от размера окна → пиксели этого снимка."""
    if not region:
        return Rect(0, 0, width, height)
    left, top = min(round(region["x"] * width), width - 1), min(round(region["y"] * height), height - 1)
    return Rect(
        left,
        top,
        min(max(round((region["x"] + region["w"]) * width), left + 1), width),
        min(max(round((region["y"] + region["h"]) * height), top + 1), height),
    )


def normalized(chosen: Rect, limit: Rect) -> dict | None:
    """Пиксели экрана → доли окна. None означает окно целиком."""
    if chosen == limit:
        return None
    return {
        "x": round((chosen.left - limit.left) / limit.width, 5),
        "y": round((chosen.top - limit.top) / limit.height, 5),
        "w": round(chosen.width / limit.width, 5),
        "h": round(chosen.height / limit.height, 5),
    }


def is_black(picture: Image.Image) -> bool:
    """Чёрный целиком. Скруглённые углы окна в Windows 11 дают несколько светлых точек, их не считаем."""
    light = sum(picture.convert("L").histogram()[BLACK + 1 :])
    return light < picture.width * picture.height * LIGHT_SHARE


class Capture:
    def __init__(
        self,
        deliver: Callable[[Image.Image, dict], None],
        settings: Callable[[], dict],
        save: Callable[[dict], None],
        fail: Callable[[str], None] = lambda _text: None,
    ):
        """`deliver` получает снимок и сведения о нём, `fail` получает причину, если снимок по клавише не вышел."""
        win32.per_monitor_dpi()
        self._deliver, self._settings, self._save, self._fail = deliver, settings, save, fail
        self._listener: hotkey.Listener | None = None
        self._picture_lock, self._select_lock = threading.Lock(), threading.Lock()
        self._error: str | None = None

    def start(self) -> None:
        """Включает сочетание из настроек. Если оно занято, причина останется в `status()`."""
        if self._listener:
            return
        self._listener = hotkey.Listener(self._on_hotkey)
        self._listener.start()
        try:
            self._assign(hotkey.parse(self._settings()["hotkey"]))
        except UserError as error:
            self._error = str(error)
            log.warning("hotkey: %s", error)

    def stop(self) -> None:
        if self._listener:
            self._listener.stop()
            self._listener = None

    def set_hotkey(self, text: str) -> dict:
        """Меняет сочетание и запоминает его. Если новое занято, прежнее продолжает работать."""
        combination = hotkey.parse(text)
        if self._listener is None:
            raise UserError("Горячая клавиша работает только в окне Петитки.")
        self._assign(combination)
        self._error = None
        self._save({"hotkey": combination.text})
        return self.status()

    def _assign(self, combination: hotkey.Combination) -> None:
        if not self._listener.assign(combination):
            shown = "+".join(part.capitalize() for part in combination.text.split("+"))
            raise UserError(f"Сочетание {shown} уже занято другой программой. Выберите другое.")

    def _on_hotkey(self) -> None:
        threading.Thread(target=self._grab_quietly, name="grab", daemon=True).start()

    def _grab_quietly(self) -> None:
        try:
            self.grab()
        except UserError as error:
            winsound.MessageBeep(winsound.MB_ICONHAND)
            self._fail(str(error))
        except Exception:
            log.exception("grab")
            self._fail("Не получилось сделать снимок. Подробности записаны в журнал.")

    def grab(self) -> dict:
        """Снимает игру и передаёт снимок на разбор. При неудаче объясняет причину через UserError."""
        try:
            with self._picture_lock:
                target = self._target()
                picture = self._shoot(target)
        except UserError as error:
            self._error = str(error)
            raise
        self._error = None
        region = self._settings().get("region")
        picture = picture.crop(crop_box(region, *picture.size))
        winsound.PlaySound("SystemNotification", winsound.SND_ALIAS | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        info = {
            "source": "window" if target.window else "monitor",
            "title": target.window.title if target.window else None,
            "region": region,
            "width": picture.width,
            "height": picture.height,
            "at": utc_now(),
        }
        self._deliver(picture, info)
        return info

    def _target(self) -> Target:
        game = find_game(win32.windows(), self._settings().get("window_title"))
        if game is None:
            return Target(None, win32.cursor_monitor().bounds)
        if game.minimized:
            raise UserError("Игра свёрнута. Разверните её и сделайте снимок ещё раз.")
        if win32.user32.IsHungAppWindow(game.handle):
            raise UserError("Игра сейчас не отвечает. Подождите немного и попробуйте ещё раз.")
        if game.client.width < 1 or game.client.height < 1:
            raise UserError("Окно игры пустое. Подождите, пока она загрузится.")
        return Target(game, game.client)

    def _shoot(self, target: Target) -> Image.Image:
        try:
            if target.window:
                picture = self._window_picture(target.window)
                if picture and not is_black(picture):
                    return picture
                if win32.foreground_process() not in (target.window.process, os.getpid()):
                    raise UserError("Не получается снять игру из-под других окон. Откройте её и попробуйте ещё раз.")
            picture = win32.screen_picture(target.rect)
        except OSError as error:
            raise UserError("Windows не дала сделать снимок. Проверьте, что экран не заблокирован.") from error
        if is_black(picture):
            raise UserError(BLACK_HINT)
        return picture

    @staticmethod
    def _window_picture(window: win32.Window) -> Image.Image | None:
        """Содержимое окна, даже если его закрывают другие окна. None: игра не отдаёт картинку напрямую."""
        try:
            return ImageGrab.grab(window=window.handle).convert("RGB")
        except OSError:
            return None

    def select_region(self) -> dict:
        """Даёт выделить часть игры мышью и ждёт выбора. Возвращает {"selected", "region"}."""
        if not self._select_lock.acquire(blocking=False):
            raise UserError("Выбор области уже открыт.")
        before = win32.user32.GetForegroundWindow()
        try:
            target = self._target()
            picture = self._shoot(target)
            place = win32.monitor_for(target.rect).bounds.union(target.rect)
            backdrop = win32.screen_picture(place).convert("RGB")
            backdrop.paste(picture, (target.rect.left - place.left, target.rect.top - place.top))
            chosen = RegionOverlay(backdrop, place, target.rect).choose()
        finally:
            self._select_lock.release()
            if before:
                win32.user32.SetForegroundWindow(before)
        if chosen is None:
            return {"selected": False, "region": self._settings().get("region")}
        region = normalized(chosen, target.rect)
        self._save({"region": region})
        return {"selected": True, "region": region}

    def clear_region(self) -> dict:
        self._save({"region": None})
        return {"selected": True, "region": None}

    def status(self) -> dict:
        settings = self._settings()
        game = find_game(win32.windows(), settings.get("window_title"))
        current = self._listener.current if self._listener else None
        return {
            "hotkey": current.text if current else settings["hotkey"],
            "registered": current is not None,
            "error": self._error,
            "region": settings.get("region"),
            "window": {"title": game.title, "minimized": game.minimized, "width": game.client.width, "height": game.client.height}
            if game
            else None,
        }
