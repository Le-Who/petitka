"""Главное окно и оверлей (компактная панель поверх игры) на pywebview (WebView2)."""

from __future__ import annotations

import json
import logging
import os
import threading
import webbrowser
import winreg
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from ..app import PANEL_FIELDS, SETTINGS
from ..reminders import Reminders
from ..web import WEB, UserError
from . import hotkey, shortcut, win32
from .instance import on_second_launch
from .panel import EXTENDED_STYLE, NO_ACTIVATE, Backdrop
from .panel import shape_panel as _shape_panel
from .win32 import Monitor, Rect

if TYPE_CHECKING:
    from webview import Window

    from ..app import App

TITLE = "Петитка"
ICON = WEB / "img" / "app.ico"
MAIN_SIZE, MAIN_SMALLEST = (1280, 840), (980, 640)
PANEL_SIZE, PANEL_SMALLEST = (360, 640), (300, 360)
LAYOUT = ("panel_tabs", "panel_tools", "panel_size", "panel_labels")
BACKGROUND = {"night": "#1b2148", "day": "#e6f1ee"}
log = logging.getLogger("petitka")


class DesktopUnavailable(Exception):
    """Окно открыть нельзя (нет WebView2). Приложение продолжит работу в обычном браузере."""


def fit(saved: Rect | None, size: tuple[int, int], screens: list[Monitor], *, right_edge: bool = False) -> Rect:
    """Место окна: прежнее, если его монитор на месте, иначе на главном. Окно всегда видно целиком."""
    screen = max(screens, key=lambda item: item.work.overlap(saved)) if saved else screens[0]
    if saved and not screen.work.overlap(saved):
        saved, screen = None, screens[0]
    work = screen.work
    width, height = (saved.width, saved.height) if saved else (round(side * screen.scale) for side in size)
    width, height = min(width, work.width), min(height, work.height)
    if saved:
        left, top = saved.left, saved.top
    else:
        left = work.right - width if right_edge else work.left + (work.width - width) // 2
        top = work.top + (work.height - height) // 2
    left = min(max(left, work.left), work.right - width)
    top = min(max(top, work.top), work.bottom - height)
    return Rect(left, top, left + width, top + height)


class WindowMemory:
    """Размер и место окон в window.json. Испорченный файл просто забывается."""

    def __init__(self, path: Path):
        self._path = path
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            data = {}
        self._data: dict = data if isinstance(data, dict) else {}

    def rect(self, name: str) -> Rect | None:
        value = self._data.get(name)
        if not isinstance(value, list) or len(value) != 4 or not all(isinstance(side, int) for side in value):
            return None
        rect = Rect(*value)
        return rect if rect.width > 0 and rect.height > 0 else None

    def flag(self, name: str) -> bool:
        return self._data.get(name) is True

    def keep(self, **values: Any) -> None:
        self._data.update(values)
        try:
            self._path.write_text(json.dumps(self._data), "utf-8")
        except OSError as error:
            log.warning("window.json: %s", error)


class Shortcut:
    """Сочетание клавиш, которое работает и в игре. Если оно занято, причина остаётся в error."""

    def __init__(self, setting: str, pressed: Callable[[], None]):
        self.setting = setting
        self.listener = hotkey.Listener(lambda: threading.Thread(target=pressed, name=setting, daemon=True).start())
        self.error: str | None = None


class Desktop:
    def __init__(self, app: App, url: str):
        win32.per_monitor_dpi()
        self._app, self._url = app, url
        self._memory = WindowMemory(app.folder / "window.json")
        self._main: Window | None = None
        self._panel: Window | None = None
        self._panel_lock = threading.Lock()
        self._panel_hidden = False
        self._backdrop: Backdrop | None = None
        self._shortcuts = {"panel": Shortcut("panel_hotkey", self._toggle), "swap": Shortcut("swap_hotkey", self._swap_pressed)}
        self._tray: Any = None
        self._failure: str | None = None

    def run(self) -> None:
        """Открывает главное окно и ждёт, пока его закроют. Вызывать из главного потока."""
        try:
            import webview
            from webview.platforms import winforms
        except Exception as error:  # pythonnet сообщает об отсутствии .NET разными исключениями
            raise DesktopUnavailable(f"pywebview: {error}") from error
        if not winforms.is_chromium:
            raise DesktopUnavailable("WebView2 не установлен")
        # Все ссылки проходят через _guard: своё остаётся в окне, чужое уходит в браузер.
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
        webview.settings["ALLOW_DOWNLOADS"] = True
        self._main = webview.create_window(
            TITLE,
            self._url,
            width=MAIN_SIZE[0],
            height=MAIN_SIZE[1],
            min_size=MAIN_SMALLEST,
            text_select=True,
            maximized=self._memory.flag("maximized"),
            background_color=self._background(),
        )
        self._main.events.before_show += self._prepare_main
        reminders = Reminders(self._app)
        self._main.events.shown += reminders.start
        self._main.events.closing += self._remember_main
        self._main.events.closed += self._close_rest
        on_second_launch(self.show)
        self._start_shortcuts()
        try:
            webview.start(
                private_mode=False, storage_path=str(_engine_folder(self._app.folder)), icon=str(ICON) if ICON.is_file() else None
            )
        except webview.errors.WebViewException as error:
            raise DesktopUnavailable(str(error)) from error
        finally:
            reminders.stop()
            self._stop_shortcuts()
            self._main = None
        if self._failure:
            raise DesktopUnavailable(self._failure)

    def _background(self) -> str:
        theme = self._app.settings()["theme"]
        return BACKGROUND.get(theme) or BACKGROUND["night" if _windows_is_dark() else "day"]

    # Главное окно ------------------------------------------------------------------

    def _prepare_main(self) -> None:
        form = self._main.native
        self._place(form, fit(self._memory.rect("main"), MAIN_SIZE, win32.monitors()))
        self._guard(form)
        form.webview.CoreWebView2InitializationCompleted += self._check_engine

    def _check_engine(self, _sender: Any, args: Any) -> None:
        if not args.IsSuccess:
            self._failure = f"WebView2: {args.InitializationException.Message}"
            self._main.native.Close()

    def _remember_main(self) -> None:
        if not self._failure:
            form = self._main.native
            state = str(form.WindowState)
            maximized = state == "Maximized" or state == "Minimized" and win32.restores_maximized(form.Handle.ToInt64())
            self._memory.keep(main=_bounds(form), maximized=maximized)

    def _close_rest(self) -> None:
        self.compact(False)
        if self._tray:
            self._tray.Dispose()
            self._tray = None

    def show(self) -> None:
        """Выводит главное окно на передний план."""
        if self._main and self._main.events.shown.wait(20):
            self._in_window(lambda: win32.bring_to_front(_handle(self._main)))

    def close_for_update(self) -> None:
        window = self._opened()
        self._in_window(lambda: window.native.Close())

    # Оверлей ---------------------------------------------------------------------------

    def compact(self, show: bool) -> None:
        with self._panel_lock:
            if show and self._panel is None:
                self._open_panel()
            elif show and self._panel_hidden:
                self._set_visible(True)
            elif not show and self._panel is not None:
                self._panel.destroy()
        self._announce()

    def swap(self, overlay: bool | None = None) -> None:
        """Превращает окно в оверлей или обратно. Открытый раздел переходит вместе с игроком.
        Без направления: из окна, с которым сейчас работают, в другое."""
        with self._panel_lock:
            main = self._opened()
            shown = self._panel is not None and not self._panel_hidden
            if overlay is None:
                overlay = not shown or self._in_window(lambda: win32.is_active(_handle(main)))
            if overlay:
                route = self._in_window(lambda: _route(main)) or "/today"
                # Сначала сворачиваем: тогда фокус получает игра, а не оверлей.
                self._in_window(lambda: win32.minimize(_handle(main)))
                if self._panel is None:
                    self._open_panel(route)
                else:
                    self._app.events.publish("route", view="compact", route=route)
                    self._set_visible(True)
            else:
                if panel := self._panel:
                    self._app.events.publish("route", view="main", route=self._in_window(lambda: _route(panel)))
                    self._set_visible(False)
                self._in_window(lambda: win32.bring_to_front(_handle(main)))
        self._announce()

    def _swap_pressed(self) -> None:
        if self._main:
            self.swap()

    def _start_shortcuts(self) -> None:
        earlier: list[Shortcut] = []  # при совпадении работает первое: новое сочетание не отключит привычное
        for item in self._shortcuts.values():
            item.listener.start()
            try:
                self._assign(item, self._app.settings()[item.setting], earlier)
            except UserError as error:
                item.error = str(error)
            earlier.append(item)

    def _stop_shortcuts(self) -> None:
        for item in self._shortcuts.values():
            item.listener.stop()

    def _assign(self, target: Shortcut, text: str, others: list[Shortcut]) -> str:
        key, settings = hotkey.parse(text), self._app.settings()
        if key.text == settings["hotkey"]:
            raise UserError("Это сочетание уже делает снимок. Выберите другое.")
        if any(key.text == settings[other.setting] for other in others):
            raise UserError("Это сочетание уже управляет оверлеем. Выберите другое.")
        if not target.listener.assign(key):
            raise UserError(f"Сочетание {key.text.upper()} занято другой программой. Выберите другое.")
        return key.text

    def set_hotkey(self, name: str, text: str) -> dict:
        target = self._shortcuts[name]
        others = [item for item in self._shortcuts.values() if item is not target]
        self._app.save_settings(**{target.setting: self._assign(target, text, others)})
        target.error = None
        self._announce()
        return self.status()

    def _toggle(self) -> None:
        with self._panel_lock:
            if self._main is None:
                return
            if self._panel is None:
                self._open_panel()
            else:
                self._set_visible(self._panel_hidden)
        self._announce()

    def _set_visible(self, show: bool) -> None:
        panel = self._panel

        def toggle() -> None:
            if panel is not self._panel:
                return
            form = panel.native
            if show:
                handle = form.Handle.ToInt64()
                style = win32.user32.GetWindowLongW(handle, EXTENDED_STYLE)
                win32.user32.SetWindowLongW(handle, EXTENDED_STYLE, style | NO_ACTIVATE)
                win32.show_quietly(handle)  # form.Show() забрал бы фокус у игры
                win32.keep_on_top(handle)
                _allow_typing(form)
            else:
                form.Hide()
            self._panel_hidden = not show

        self._in_window(toggle)

    def _open_panel(self, route: str = "") -> None:
        import webview

        self._opened()
        panel = webview.create_window(
            TITLE,
            f"{self._url}&view=compact#{route}",
            width=PANEL_SIZE[0],
            height=PANEL_SIZE[1],
            min_size=PANEL_SMALLEST,
            on_top=True,
            focus=False,
            frameless=self._app.settings()["compact_buttons"],
            easy_drag=False,
            shadow=False,
            text_select=True,
            background_color=self._background(),
            hidden=True,
        )
        self._panel = panel
        panel.events.closing += self._remember_panel
        form = panel.native

        def panel_shape(islands: list[list[int]] | None, deck: list[int] | None = None) -> None:
            def paint() -> None:
                if self._panel is panel:
                    _shape_panel(form, islands)
                    if self._backdrop:
                        self._backdrop.set_deck(deck if islands else None)

            if self._panel is panel:
                self._in_window(paint)

        panel.expose(panel_shape)
        self._in_window(lambda: self._reveal_panel(form))
        panel.focus = True  # иначе pywebview после каждого нажатия снова запрещает панели получать фокус

    def _reveal_panel(self, form: Any) -> None:
        """Показывает оверлей без фокуса, чтобы игра не потеряла управление."""
        self._guard(form)
        form.MinimizeBox = False  # свёрнутый оверлей не отличить от показанного, прячет его клавиша
        self._place(form, fit(self._memory.rect("panel"), PANEL_SIZE, win32.monitors(), right_edge=True))
        settings = self._app.settings()
        self._backdrop = Backdrop(form, settings["panel_opacity"])
        if settings["compact_buttons"]:
            _shape_panel(form, [])  # До первой отрисовки кнопок не перекрываем игру прямоугольником.
        form.Show()
        win32.keep_on_top(form.Handle.ToInt64())
        _allow_typing(form)

    def _remember_panel(self) -> None:
        self._memory.keep(panel=_bounds(self._panel.native))
        self._panel = None
        self._panel_hidden = False
        self._backdrop = None
        self._announce()

    def configure_panel(self, body: dict) -> None:
        fields = {name: SETTINGS[name] for name in LAYOUT} if body.get("reset") is True else {}
        fields |= {name: body[key] for key, name in PANEL_FIELDS.items() if key in body}
        if not fields:
            return
        preview = body.get("preview") is True
        if preview:
            self._app.check_settings(**fields)
        else:
            self._app.save_settings(**fields)
        backdrop = self._backdrop
        if backdrop and "opacity" in body:
            self._in_window(lambda: backdrop.set_opacity(body["opacity"]) if backdrop is self._backdrop else None)
        if not preview:
            self._announce()

    # Ссылки, ярлыки, уведомления --------------------------------------------------

    def open_external(self, url: str) -> None:
        if urlsplit(url).scheme != "https" or not urlsplit(url).hostname:
            raise UserError("Открываю только обычные ссылки https.")
        webbrowser.open(url)

    def create_shortcut(self, place: str) -> Path:
        if place not in shortcut.FOLDERS:
            raise UserError("Ярлык можно создать на рабочем столе или в меню «Пуск».")
        try:
            return shortcut.create(place, ICON)
        except OSError as error:
            raise UserError("Windows не дала создать ярлык. Проверьте доступ к папке и попробуйте ещё раз.") from error

    def notify(self, title: str, text: str) -> None:
        """Уведомление Windows. Нажатие открывает главное окно."""
        if self._main:
            self._in_window(lambda: self._balloon(title, text))

    def _balloon(self, title: str, text: str) -> None:
        import System.Windows.Forms as Forms

        if self._tray is None:
            self._tray = Forms.NotifyIcon()
            self._tray.Icon, self._tray.Text = self._main.native.Icon, TITLE
            self._tray.BalloonTipClicked += lambda *_: self.show()
            self._tray.Click += lambda *_: self.show()
            self._tray.BalloonTipClosed += lambda *_: self._hide_tray()
        self._tray.Visible = True
        self._tray.ShowBalloonTip(5000, title, text, getattr(Forms.ToolTipIcon, "None"))

    def _hide_tray(self) -> None:
        self._tray.Visible = False

    def status(self) -> dict:
        settings = self._app.settings()
        return {
            "available": True,
            "compact": self._panel is not None and not self._panel_hidden,
            **{key: settings[name] for key, name in PANEL_FIELDS.items()},
            **{
                key: value
                for name, item in self._shortcuts.items()
                for key, value in {
                    item.setting: settings[item.setting],
                    f"{name}_registered": item.listener.current is not None,
                    f"{name}_error": item.error,
                }.items()
            },
            "portable": bool(os.environ.get("PETITKA_LAUNCHER")),
        }

    # Общее ------------------------------------------------------------------------------

    def _announce(self) -> None:
        self._app.events.publish("desktop", **self.status())

    def _opened(self) -> Window:
        if self._main is None or not self._main.events.shown.wait(20):
            raise UserError("Окно Петитки закрыто.")
        return self._main

    def _in_window(self, work: Callable[[], Any]) -> Any:
        """Выполняет работу в потоке окон: диалоги и свойства окна безопасны только там."""
        from System import Action

        result: list[Any] = []
        self._main.native.Invoke(Action(lambda: result.append(work())))
        return result[0]

    def _guard(self, form: Any) -> None:
        own = "{0.scheme}://{0.netloc}/".format(urlsplit(self._url))

        def check(_sender: Any, args: Any) -> None:
            target = str(args.Uri)
            if target.startswith(own):
                return
            args.Cancel = True
            if target.startswith("https://"):
                self.open_external(target)

        form.webview.NavigationStarting += check

    @staticmethod
    def _place(form: Any, rect: Rect) -> None:
        import System.Windows.Forms as Forms
        from System.Drawing import Rectangle

        form.StartPosition = Forms.FormStartPosition.Manual
        form.Bounds = Rectangle(rect.left, rect.top, rect.width, rect.height)


def _engine_folder(folder: Path) -> Path:
    """Папка WebView2. Если прошлый запуск оборвался и его процесс ещё держит папку, берёт соседнюю."""
    names = ("webview", "webview-2", "webview-3")
    for name in names:
        try:
            (folder / name / "EBWebView" / "lockfile").unlink(missing_ok=True)
        except OSError:
            continue
        return folder / name
    return folder / names[0]


def _handle(window: Window) -> int:
    return window.native.Handle.ToInt64()


def _route(window: Window) -> str:
    """Раздел, открытый в окне: «/market/racks»."""
    source = window.native.webview.Source
    return str(source.Fragment).removeprefix("#") if source else ""


def _bounds(form: Any) -> list[int]:
    """Обычный размер окна, даже если сейчас оно свёрнуто или развёрнуто на весь экран."""
    area = form.Bounds if str(form.WindowState) == "Normal" else form.RestoreBounds
    return [area.Left, area.Top, area.Right, area.Bottom]


def _allow_typing(form: Any) -> None:
    """Оверлей открылся без фокуса. Дальше игрок может сам нажать на неё и печатать в поиске."""
    handle = form.Handle.ToInt64()
    style = win32.user32.GetWindowLongW(handle, EXTENDED_STYLE)
    win32.user32.SetWindowLongW(handle, EXTENDED_STYLE, style & ~NO_ACTIVATE)


def _windows_is_dark() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False
