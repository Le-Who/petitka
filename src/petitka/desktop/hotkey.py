"""Горячая клавиша, которая работает поверх игры (RegisterHotKey в отдельном потоке)."""

from __future__ import annotations

import ctypes
import queue
import threading
from collections.abc import Callable
from ctypes import wintypes as wt
from dataclasses import dataclass

from ..web import UserError

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32")

MODIFIERS = {"ctrl": 0x2, "alt": 0x1, "shift": 0x4}
NO_REPEAT = 0x4000
KEYS = (
    {chr(code): code for code in (*range(ord("0"), ord("9") + 1),)}
    | {chr(code).lower(): code for code in range(ord("A"), ord("Z") + 1)}
    | {f"f{number}": 0x6F + number for number in range(1, 25)}
    | {
        "printscreen": 0x2C,
        "insert": 0x2D,
        "delete": 0x2E,
        "home": 0x24,
        "end": 0x23,
        "pageup": 0x21,
        "pagedown": 0x22,
        "pause": 0x13,
        "space": 0x20,
    }
)
RUSSIAN = dict(zip("йцукенгшщзфывапролдячсмить", "qwertyuiopasdfghjklzxcvbnm", strict=True))
WM_QUIT, WM_HOTKEY, WM_WAKE = 0x12, 0x312, 0x8001


@dataclass(frozen=True)
class Combination:
    modifiers: int
    key: int
    text: str


def parse(text: str) -> Combination:
    """«Ctrl+Shift+S» → сочетание. Буква в русской раскладке читается по той же клавише."""
    parts = [part.strip() for part in text.lower().replace("control", "ctrl").split("+") if part.strip()]
    names = [part for part in parts if part not in MODIFIERS]
    held = [name for name in MODIFIERS if name in parts]
    if len(names) != 1:
        raise UserError("Нужна одна клавиша вместе с Ctrl, Shift или Alt, например Ctrl+Shift+S.")
    name = RUSSIAN.get(names[0], names[0])
    if name not in KEYS:
        raise UserError(f"Клавиша «{names[0]}» не подходит. Выберите букву, цифру или F1–F12.")
    standalone = name in {"printscreen", "pause", "insert"} or (name[0] == "f" and len(name) > 1)
    if not standalone and len(held) < 2:
        raise UserError("Добавьте вторую клавишу из Ctrl, Shift и Alt, чтобы не мешать другим программам.")
    return Combination(sum(MODIFIERS[item] for item in held), KEYS[name], "+".join([*held, name]))


class Listener:
    """Поток с очередью сообщений Windows. Пока клавишу не нажали, он спит."""

    def __init__(self, pressed: Callable[[], None]):
        self._pressed = pressed
        self._requests: queue.SimpleQueue[tuple[Combination, queue.SimpleQueue[bool]]] = queue.SimpleQueue()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="hotkey", daemon=True)
        self._thread_id = 0
        self._current: tuple[int, Combination] | None = None

    @property
    def current(self) -> Combination | None:
        return self._current[1] if self._current else None

    def start(self) -> None:
        self._thread.start()
        self._ready.wait()

    def stop(self) -> None:
        user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        self._thread.join(3)

    def assign(self, combination: Combination) -> bool:
        """Меняет сочетание. False: новое занято другой программой, прежнее продолжает работать."""
        answer: queue.SimpleQueue[bool] = queue.SimpleQueue()
        self._requests.put((combination, answer))
        user32.PostThreadMessageW(self._thread_id, WM_WAKE, 0, 0)
        return answer.get(timeout=5)

    def _register(self, combination: Combination) -> bool:
        if self.current and (self.current.modifiers, self.current.key) == (combination.modifiers, combination.key):
            return True
        old = self._current[0] if self._current else 0
        number = 2 if old == 1 else 1
        if not user32.RegisterHotKey(None, number, combination.modifiers | NO_REPEAT, combination.key):
            return False
        if old:
            user32.UnregisterHotKey(None, old)
        self._current = (number, combination)
        return True

    def _loop(self) -> None:
        message = wt.MSG()
        self._thread_id = kernel32.GetCurrentThreadId()
        user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # создаёт очередь, чтобы сообщения не потерялись
        self._ready.set()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == WM_WAKE:
                combination, answer = self._requests.get()
                answer.put(self._register(combination))
            elif message.message == WM_HOTKEY:
                self._pressed()
        if self._current:
            user32.UnregisterHotKey(None, self._current[0])
            self._current = None
