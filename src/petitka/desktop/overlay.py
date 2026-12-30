"""Выбор области поверх застывшей картинки экрана. Обычное окно Win32, без браузера и tkinter."""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes as wt

from PIL import Image, ImageEnhance, ImageWin

from .win32 import Rect

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32")
kernel32 = ctypes.WinDLL("kernel32")

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class WindowClass(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


class PaintInfo(ctypes.Structure):
    _fields_ = [
        ("hdc", wt.HDC),
        ("fErase", wt.BOOL),
        ("rcPaint", wt.RECT),
        ("fRestore", wt.BOOL),
        ("fIncUpdate", wt.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


_int = ctypes.c_int
for _function, _result, _arguments in (
    (user32.DefWindowProcW, LRESULT, [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]),
    (
        user32.CreateWindowExW,
        wt.HWND,
        [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, _int, _int, _int, _int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID],
    ),
    (user32.RegisterClassW, wt.ATOM, [ctypes.POINTER(WindowClass)]),
    (user32.UnregisterClassW, wt.BOOL, [wt.LPCWSTR, wt.HINSTANCE]),
    (user32.LoadCursorW, wt.HANDLE, [wt.HINSTANCE, ctypes.c_void_p]),
    (user32.BeginPaint, wt.HDC, [wt.HWND, ctypes.POINTER(PaintInfo)]),
    (user32.EndPaint, wt.BOOL, [wt.HWND, ctypes.POINTER(PaintInfo)]),
    (user32.InvalidateRect, wt.BOOL, [wt.HWND, ctypes.c_void_p, wt.BOOL]),
    (user32.SetCapture, wt.HWND, [wt.HWND]),
    (user32.DestroyWindow, wt.BOOL, [wt.HWND]),
    (user32.ShowWindow, wt.BOOL, [wt.HWND, _int]),
    (user32.SetForegroundWindow, wt.BOOL, [wt.HWND]),
    (user32.GetDC, wt.HDC, [wt.HWND]),
    (user32.ReleaseDC, _int, [wt.HWND, wt.HDC]),
    (user32.GetDpiForWindow, wt.UINT, [wt.HWND]),
    (user32.FillRect, _int, [wt.HDC, ctypes.POINTER(wt.RECT), wt.HBRUSH]),
    (user32.DrawTextW, _int, [wt.HDC, wt.LPCWSTR, _int, ctypes.POINTER(wt.RECT), wt.UINT]),
    (gdi32.CreateCompatibleDC, wt.HDC, [wt.HDC]),
    (gdi32.CreateCompatibleBitmap, wt.HBITMAP, [wt.HDC, _int, _int]),
    (gdi32.SelectObject, wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]),
    (gdi32.DeleteObject, wt.BOOL, [wt.HGDIOBJ]),
    (gdi32.DeleteDC, wt.BOOL, [wt.HDC]),
    (gdi32.BitBlt, wt.BOOL, [wt.HDC, _int, _int, _int, _int, wt.HDC, _int, _int, wt.DWORD]),
    (gdi32.CreateSolidBrush, wt.HBRUSH, [wt.COLORREF]),
    (gdi32.SetBkMode, _int, [wt.HDC, _int]),
    (gdi32.SetTextColor, wt.COLORREF, [wt.HDC, wt.COLORREF]),
    (gdi32.CreateFontW, wt.HFONT, [_int] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR]),
    (kernel32.GetModuleHandleW, wt.HMODULE, [wt.LPCWSTR]),
):
    _function.restype, _function.argtypes = _result, _arguments

POPUP, TOPMOST_TOOL = 0x80000000, 0x8 | 0x80
CROSS = 32515
COPY = 0x00CC0020
WM_DESTROY, WM_PAINT, WM_ERASE, WM_KEY = 0x2, 0xF, 0x14, 0x100
WM_MOVE, WM_DOWN, WM_UP, WM_RIGHT = 0x200, 0x201, 0x202, 0x204
KEY_ENTER, KEY_ESCAPE = 0x0D, 0x1B
CENTERED_LINE, MEASURE = 0x1 | 0x4 | 0x20, 0x400
SMALLEST = 24
HINT = "Выделите нужную часть. Enter: взять целиком, Esc: отмена"


def _color(text: str) -> int:
    red, green, blue = bytes.fromhex(text)
    return red | green << 8 | blue << 16


class RegionOverlay:
    """Показывает `picture` на месте `place` и даёт выделить прямоугольник внутри `limit`."""

    def __init__(self, picture: Image.Image, place: Rect, limit: Rect):
        self.place, self.limit = place, limit.shifted(-place.left, -place.top)
        self._picture = picture.convert("RGB")
        self._start: tuple[int, int] | None = None
        self._cursor: tuple[int, int] | None = None
        self._result: Rect | None = None
        self._failure: Exception | None = None

    def choose(self) -> Rect | None:
        """Прямоугольник в координатах экрана, `limit` целиком по Enter или None при отмене."""
        thread = threading.Thread(target=self._run, name="region", daemon=True)
        thread.start()
        thread.join()
        if self._failure:
            raise self._failure
        return self._result.shifted(self.place.left, self.place.top) if self._result else None

    def _run(self) -> None:
        try:
            self._show()
        except Exception as error:
            self._failure = error

    def _show(self) -> None:
        self._procedure = WNDPROC(self._handle)
        module, name = kernel32.GetModuleHandleW(None), f"PetitkaRegion{id(self)}"
        cursor = user32.LoadCursorW(None, CROSS)
        kind = WindowClass(lpfnWndProc=self._procedure, hInstance=module, hCursor=cursor, lpszClassName=name)
        if not user32.RegisterClassW(ctypes.byref(kind)):
            raise ctypes.WinError(ctypes.get_last_error())
        window = user32.CreateWindowExW(
            TOPMOST_TOOL,
            name,
            "Выбор области",
            POPUP,
            self.place.left,
            self.place.top,
            self.place.width,
            self.place.height,
            None,
            None,
            module,
            None,
        )
        self._prepare(window)
        try:
            user32.ShowWindow(window, 5)
            user32.SetForegroundWindow(window)
            message = wt.MSG()
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(message))
                user32.DispatchMessageW(ctypes.byref(message))
        finally:
            for context, bitmap in self._layers:
                gdi32.DeleteDC(context)
                gdi32.DeleteObject(bitmap)
            for item in (self._font, self._accent, self._panel):
                gdi32.DeleteObject(item)
            user32.UnregisterClassW(name, module)

    def _prepare(self, window: int) -> None:
        """Рисует слои заранее, чтобы движение мыши только копировало готовые картинки."""
        dark = ImageEnhance.Brightness(self._picture).enhance(0.25)
        dark.paste(ImageEnhance.Brightness(self._picture.crop(self.limit)).enhance(0.55), self.limit[:2])
        self._layers: list[tuple[int, int]] = []
        screen = user32.GetDC(None)
        for picture in (self._picture, dark, None):
            context = gdi32.CreateCompatibleDC(screen)
            bitmap = gdi32.CreateCompatibleBitmap(screen, self.place.width, self.place.height)
            gdi32.SelectObject(context, bitmap)
            if picture:
                ImageWin.Dib(picture).expose(context)
            self._layers.append((context, bitmap))
        user32.ReleaseDC(None, screen)
        self._bright, self._dark, self._frame = (context for context, _ in self._layers)
        self._scale = user32.GetDpiForWindow(window) / 96
        self._font = gdi32.CreateFontW(-round(16 * self._scale), 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        gdi32.SelectObject(self._frame, self._font)
        gdi32.SetBkMode(self._frame, 1)
        gdi32.SetTextColor(self._frame, _color("fff6e0"))
        self._accent = gdi32.CreateSolidBrush(_color("ffd27a"))
        self._panel = gdi32.CreateSolidBrush(_color("1b2148"))

    def _inside(self, param: int) -> tuple[int, int]:
        x, y = ctypes.c_short(param & 0xFFFF).value, ctypes.c_short(param >> 16 & 0xFFFF).value
        return (min(max(x, self.limit.left), self.limit.right), min(max(y, self.limit.top), self.limit.bottom))

    @property
    def _selection(self) -> Rect | None:
        if not self._start or not self._cursor:
            return None
        (x1, y1), (x2, y2) = self._start, self._cursor
        return Rect(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))

    def _finish(self, window: int, result: Rect | None) -> None:
        self._result = result
        user32.DestroyWindow(window)

    def _handle(self, window: int, message: int, word: int, param: int) -> int:
        if message == WM_PAINT:
            self._paint(window)
        elif message == WM_MOVE:
            self._cursor = self._inside(param)
            user32.InvalidateRect(window, None, False)
        elif message == WM_DOWN:
            self._start = self._cursor = self._inside(param)
            user32.SetCapture(window)
        elif message == WM_UP and self._start:
            user32.ReleaseCapture()
            self._cursor = self._inside(param)
            chosen = self._selection
            if chosen and chosen.width >= SMALLEST and chosen.height >= SMALLEST:
                self._finish(window, chosen)
            else:
                self._start = None
                user32.InvalidateRect(window, None, False)
        elif message == WM_KEY and word == KEY_ENTER:
            self._finish(window, self.limit)
        elif (message == WM_KEY and word == KEY_ESCAPE) or message == WM_RIGHT:
            self._finish(window, None)
        elif message == WM_DESTROY:
            user32.PostQuitMessage(0)
        elif message != WM_ERASE:
            return user32.DefWindowProcW(window, message, word, param)
        return 0

    def _paint(self, window: int) -> None:
        info, (width, height) = PaintInfo(), (self.place.width, self.place.height)
        target = user32.BeginPaint(window, ctypes.byref(info))
        gdi32.BitBlt(self._frame, 0, 0, width, height, self._dark, 0, 0, COPY)
        line = max(round(2 * self._scale), 1)
        if chosen := self._selection:
            gdi32.BitBlt(
                self._frame, chosen.left, chosen.top, chosen.width, chosen.height, self._bright, chosen.left, chosen.top, COPY
            )
            for edge in (
                Rect(chosen.left, chosen.top - line, chosen.right, chosen.top),
                Rect(chosen.left, chosen.bottom, chosen.right, chosen.bottom + line),
                Rect(chosen.left - line, chosen.top - line, chosen.left, chosen.bottom + line),
                Rect(chosen.right, chosen.top - line, chosen.right + line, chosen.bottom + line),
            ):
                self._fill(edge, self._accent)
            self._label(f"{chosen.width} × {chosen.height}", chosen.right, chosen.bottom)
        elif self._cursor:
            x, y = self._cursor
            self._fill(Rect(self.limit.left, y, self.limit.right, y + 1), self._accent)
            self._fill(Rect(x, self.limit.top, x + 1, self.limit.bottom), self._accent)
        self._label(HINT, (self.limit.left + self.limit.right) // 2, self.limit.top, centered=True)
        gdi32.BitBlt(target, 0, 0, width, height, self._frame, 0, 0, COPY)
        user32.EndPaint(window, ctypes.byref(info))

    def _fill(self, rect: Rect, brush: int) -> None:
        user32.FillRect(self._frame, ctypes.byref(wt.RECT(*rect)), brush)

    def _label(self, text: str, x: int, y: int, centered: bool = False) -> None:
        """Подпись под точкой; у края экрана сдвигается, чтобы остаться видимой."""
        size = wt.RECT()
        user32.DrawTextW(self._frame, text, -1, ctypes.byref(size), CENTERED_LINE | MEASURE)
        gap, width, height = round(10 * self._scale), size.right + round(28 * self._scale), size.bottom + round(14 * self._scale)
        left = x - width // 2 if centered else x - width
        left = min(max(left, gap), self.place.width - width - gap)
        top = min(max(y + gap, gap), self.place.height - height - gap)
        box = Rect(left, top, left + width, top + height)
        self._fill(box, self._panel)
        user32.DrawTextW(self._frame, text, -1, ctypes.byref(wt.RECT(*box)), CENTERED_LINE)
