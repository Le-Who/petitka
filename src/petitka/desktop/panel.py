"""Форма видимых кнопок и отдельный, пропускающий нажатия фон панели."""

from __future__ import annotations

import ctypes
from typing import Any

from . import win32
from .win32 import user32

EXTENDED_STYLE = -20
NO_ACTIVATE = 0x08000000
LAYERED, TRANSPARENT, TOOL_WINDOW = 0x80000, 0x20, 0x80
LWA_ALPHA = 2
SWP_SHOWWINDOW = 0x40
DWMWA_NCRENDERING_POLICY = 2
DWMWA_WINDOW_CORNER_PREFERENCE = 33


def _corners(form: Any, floating: bool) -> None:
    for attribute, value in ((DWMWA_NCRENDERING_POLICY, 1), (DWMWA_WINDOW_CORNER_PREFERENCE, 1)):
        setting = ctypes.c_int(value if floating else 0)
        win32.dwmapi.DwmSetWindowAttribute(form.Handle.ToInt64(), attribute, ctypes.byref(setting), ctypes.sizeof(setting))


def _region(islands: list[list[int]]) -> Any:
    from System.Drawing import Rectangle, Region
    from System.Drawing.Drawing2D import FillMode, GraphicsPath

    if not islands:
        return Region(Rectangle.Empty)
    path = GraphicsPath(FillMode.Winding)
    try:
        for left, top, right, bottom, radius in islands:
            width, height = right - left, bottom - top
            if min(width, height) <= 0:
                continue
            diameter = min(2 * radius, width, height)
            if diameter <= 0:
                path.AddRectangle(Rectangle(left, top, width, height))
                continue
            x, y = right - diameter, bottom - diameter
            path.AddArc(left, top, diameter, diameter, 180, 90)
            path.AddArc(x, top, diameter, diameter, 270, 90)
            path.AddArc(x, y, diameter, diameter, 0, 90)
            path.AddArc(left, y, diameter, diameter, 90, 90)
            path.CloseFigure()
        return Region(path)
    finally:
        path.Dispose()


def shape_panel(form: Any, islands: list[list[int]] | None) -> None:
    """Применяем контур к самому WebView2 и окну Windows, включая момент первой загрузки."""
    from System.Drawing import Color
    from System.Windows.Forms import FormBorderStyle

    floating = islands is not None
    style = getattr(FormBorderStyle, "None") if floating else FormBorderStyle.Sizable
    if form.FormBorderStyle != style:
        bounds = form.Bounds
        form.FormBorderStyle = style
        form.Bounds = bounds
    _corners(form, floating)
    region = _region(islands) if floating else None
    if hasattr(form, "webview"):
        # У WebView2 собственный непрозрачный фон даже при прозрачных html и body.
        background = Color.Transparent if floating else form.BackColor
        if form.webview.DefaultBackgroundColor != background:
            form.webview.DefaultBackgroundColor = background
        form.webview.Region = region.Clone() if floating else None
    form.Region = region
    form.Invalidate(True)


class Backdrop:
    """Независимая подложка под кнопками. Пустая часть окна всегда остаётся игрой."""

    def __init__(self, front: Any, opacity: float):
        self._front = front
        self._opacity = opacity
        self._back: Any = None
        self._deck: list[int] | None = None
        front.LocationChanged += self._align
        front.VisibleChanged += self._align
        front.Activated += self._align
        front.FormClosed += self._dispose

    def _create(self) -> None:
        from System.Drawing import Color
        from System.Windows.Forms import Form, FormBorderStyle

        back = self._back = Form()
        back.FormBorderStyle = getattr(FormBorderStyle, "None")
        back.ShowInTaskbar = False
        back.TopMost = True
        back.BackColor = Color.FromArgb(21, 28, 54)
        handle = back.Handle.ToInt64()
        ex = user32.GetWindowLongW(handle, EXTENDED_STYLE)
        user32.SetWindowLongW(handle, EXTENDED_STYLE, ex | LAYERED | TRANSPARENT | TOOL_WINDOW | NO_ACTIVATE)
        _corners(back, True)

    def set_opacity(self, value: float) -> None:
        self._opacity = value
        self._paint()

    def set_deck(self, deck: list[int] | None) -> None:
        self._deck = deck
        self._paint()

    def _paint(self) -> None:
        if self._opacity and self._deck:
            if self._back is None:
                self._create()
            left, top, right, bottom, radius = self._deck
            self._back.Region = _region([[0, 0, right - left, bottom - top, radius]])
            user32.SetLayeredWindowAttributes(self._back.Handle.ToInt64(), 0, round(255 * self._opacity), LWA_ALPHA)
        self._align()

    def _align(self, *_: Any) -> None:
        if self._back is None:
            return
        front = self._front
        handle = self._back.Handle.ToInt64()
        if not (self._deck and self._opacity and front.Visible) or str(front.WindowState) == "Minimized":
            user32.ShowWindow(handle, 0)
            return
        left, top, right, bottom, _ = self._deck
        user32.SetWindowPos(
            handle,
            front.Handle.ToInt64(),
            front.Left + left,
            front.Top + top,
            right - left,
            bottom - top,
            win32.SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )

    def _dispose(self, *_: Any) -> None:
        if self._back is not None:
            self._back.Dispose()
            self._back = None
