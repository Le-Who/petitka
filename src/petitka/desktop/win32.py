"""Тонкий слой над Win32: окна, мониторы и копия экрана. Все координаты физические, в пикселях."""

from __future__ import annotations

import ctypes
import os
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes as wt
from dataclasses import dataclass
from typing import NamedTuple

from PIL import Image, ImageGrab

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32")
dwmapi = ctypes.WinDLL("dwmapi")
shcore = ctypes.WinDLL("shcore")

ENUM_WINDOWS = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
ENUM_MONITORS = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

SW_SHOWNOACTIVATE, SW_MINIMIZE, SW_SHOWNA, SW_RESTORE = 4, 6, 8, 9
RESTORE_TO_MAXIMIZED = 0x2
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x1, 0x2, 0x10
TOPMOST = wt.HWND(-1)
EXCLUDE_FROM_CAPTURE = 0x11
PER_MONITOR_V2 = ctypes.c_void_p(-4)


class MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
user32.EnumWindows.argtypes = [ENUM_WINDOWS, wt.LPARAM]
user32.EnumDisplayMonitors.argtypes = [wt.HDC, ctypes.c_void_p, ENUM_MONITORS, wt.LPARAM]
user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(MonitorInfo)]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
user32.GetForegroundWindow.restype = wt.HWND
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, *[ctypes.c_int] * 4, wt.UINT]
user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, wt.LONG]
user32.SetLayeredWindowAttributes.argtypes = [wt.HWND, wt.DWORD, wt.BYTE, wt.DWORD]
dwmapi.DwmSetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
user32.SetWindowDisplayAffinity.argtypes = [wt.HWND, wt.DWORD]
for _name in ("IsWindowVisible", "IsIconic", "IsHungAppWindow", "SetForegroundWindow"):
    getattr(user32, _name).argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowPlacement.argtypes = [wt.HWND, ctypes.c_void_p]
shcore.GetDpiForMonitor.argtypes = [wt.HMONITOR, ctypes.c_int, ctypes.POINTER(wt.UINT), ctypes.POINTER(wt.UINT)]


class Rect(NamedTuple):
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def overlap(self, other: Rect) -> int:
        """Площадь общей части."""
        width = min(self.right, other.right) - max(self.left, other.left)
        height = min(self.bottom, other.bottom) - max(self.top, other.top)
        return max(width, 0) * max(height, 0)

    def union(self, other: Rect) -> Rect:
        return Rect(
            min(self.left, other.left), min(self.top, other.top), max(self.right, other.right), max(self.bottom, other.bottom)
        )

    def shifted(self, x: int, y: int) -> Rect:
        return Rect(self.left + x, self.top + y, self.right + x, self.bottom + y)


@dataclass(frozen=True)
class Monitor:
    bounds: Rect
    work: Rect
    primary: bool
    scale: float


@dataclass(frozen=True)
class Window:
    handle: int
    title: str
    kind: str
    process: int

    @property
    def minimized(self) -> bool:
        return bool(user32.IsIconic(self.handle))

    @property
    def client(self) -> Rect:
        """Содержимое окна без рамки и заголовка."""
        rect, corner = wt.RECT(), wt.POINT()
        user32.GetClientRect(self.handle, ctypes.byref(rect))
        user32.ClientToScreen(self.handle, ctypes.byref(corner))
        return Rect(corner.x, corner.y, corner.x + rect.right, corner.y + rect.bottom)


def per_monitor_dpi() -> None:
    """Включает настоящие пиксели на каждом мониторе. Повторный вызов ничего не меняет."""
    user32.SetProcessDpiAwarenessContext(PER_MONITOR_V2)


def monitors() -> list[Monitor]:
    found = []

    def add(handle: int, _dc: int, _rect: object, _param: int) -> bool:
        info = MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
        dpi = wt.UINT(96)
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            shcore.GetDpiForMonitor(handle, 0, ctypes.byref(dpi), ctypes.byref(wt.UINT()))
            found.append(Monitor(_rect_of(info.rcMonitor), _rect_of(info.rcWork), bool(info.dwFlags & 1), dpi.value / 96))
        return True

    user32.EnumDisplayMonitors(None, None, ENUM_MONITORS(add), 0)
    return sorted(found, key=lambda monitor: not monitor.primary)


def monitor_for(rect: Rect) -> Monitor:
    """Монитор, на котором лежит большая часть прямоугольника, иначе главный."""
    return max(monitors(), key=lambda monitor: monitor.bounds.overlap(rect))


def cursor_monitor() -> Monitor:
    point = wt.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return monitor_for(Rect(point.x, point.y, point.x + 1, point.y + 1))


def windows() -> list[Window]:
    """Видимые окна верхнего уровня с заголовком, сверху вниз."""
    found = []

    def add(handle: int, _param: int) -> bool:
        if user32.IsWindowVisible(handle):
            title, kind, process = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(128), wt.DWORD()
            user32.GetWindowTextW(handle, title, 256)
            if title.value:
                user32.GetClassNameW(handle, kind, 128)
                user32.GetWindowThreadProcessId(handle, ctypes.byref(process))
                found.append(Window(handle, title.value, kind.value, process.value))
        return True

    user32.EnumWindows(ENUM_WINDOWS(add), 0)
    return found


def foreground_process() -> int:
    process = wt.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(process))
    return process.value


def bring_to_front(handle: int) -> None:
    """Показывает окно поверх остальных и передаёт ему фокус. Вызывать из потока окон."""
    if user32.IsIconic(handle):
        user32.ShowWindow(handle, SW_RESTORE)
    with _shared_input():
        user32.SetForegroundWindow(handle)


def minimize(handle: int) -> None:
    """Сворачивает окно. Фокус получает следующее за ним, обычно игра. Вызывать из потока окон."""
    user32.ShowWindow(handle, SW_MINIMIZE)


def show_quietly(handle: int) -> None:
    """Показывает окно, не забирая фокус у игры. Вызывать из потока окон."""
    user32.ShowWindow(handle, SW_SHOWNOACTIVATE if user32.IsIconic(handle) else SW_SHOWNA)


def is_active(handle: int) -> bool:
    return user32.GetForegroundWindow() == handle


def restores_maximized(handle: int) -> bool:
    """Было ли свёрнутое окно развёрнуто на весь экран."""
    placement = (wt.UINT * 11)(44)  # WINDOWPLACEMENT: размер структуры, затем флаги
    return bool(user32.GetWindowPlacement(handle, placement)) and bool(placement[1] & RESTORE_TO_MAXIMIZED)


def keep_on_top(handle: int) -> None:
    """Закрепляет окно поверх остальных, не забирая фокус. Вызывать из потока окон."""
    with _shared_input():
        user32.SetWindowPos(handle, TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


@contextmanager
def _shared_input() -> Iterator[None]:
    """Пока активна другая программа, Windows молча отклоняет смену порядка окон. Общая очередь ввода это снимает."""
    active = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    own = kernel32.GetCurrentThreadId()
    attached = active not in (0, own) and user32.AttachThreadInput(own, active, True)
    try:
        yield
    finally:
        if attached:
            user32.AttachThreadInput(own, active, False)


@contextmanager
def own_windows_unseen() -> Iterator[None]:
    """Убирает окна Петитки из копии экрана. На самом экране они остаются на месте."""
    own = [window.handle for window in windows() if window.process == os.getpid()]
    hidden = [handle for handle in own if user32.SetWindowDisplayAffinity(handle, EXCLUDE_FROM_CAPTURE)]
    if hidden:
        dwmapi.DwmFlush()
        dwmapi.DwmFlush()
    try:
        yield
    finally:
        for handle in hidden:
            user32.SetWindowDisplayAffinity(handle, 0)


def screen_picture(rect: Rect) -> Image.Image:
    with own_windows_unseen():
        return ImageGrab.grab(tuple(rect), all_screens=True)


def _rect_of(rect: wt.RECT) -> Rect:
    return Rect(rect.left, rect.top, rect.right, rect.bottom)
