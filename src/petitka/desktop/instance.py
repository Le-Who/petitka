"""Одна копия приложения. Второй запуск не открывает новое окно, а показывает уже открытое."""

from __future__ import annotations

import ctypes
import threading
from collections.abc import Callable
from ctypes import wintypes as wt

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32")
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
kernel32.CreateMutexW.restype = wt.HANDLE
kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
kernel32.CreateEventW.restype = wt.HANDLE
kernel32.SetEvent.argtypes = [wt.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.CloseHandle.argtypes = [wt.HANDLE]

ALREADY_EXISTS = 183
FOREVER = 0xFFFFFFFF
ANY_PROCESS = 0xFFFFFFFF


class _First:
    """Метка первой копии. Живёт до конца процесса, Windows убирает её сама."""

    def __init__(self, mutex: int, call: int):
        self.mutex, self.call = mutex, call
        self.react: Callable[[], None] | None = None

    def listen(self) -> None:
        while kernel32.WaitForSingleObject(self.call, FOREVER) == 0:
            if self.react:
                self.react()


_first: _First | None = None


def single_instance(name: str = "Petitka") -> bool:
    """True, если это первая копия. Иначе просит первую показать окно и возвращает False."""
    global _first
    mutex = kernel32.CreateMutexW(None, False, f"Local\\{name}.Instance")
    second = ctypes.get_last_error() == ALREADY_EXISTS
    call = kernel32.CreateEventW(None, False, False, f"Local\\{name}.Show")
    if second:
        user32.AllowSetForegroundWindow(ANY_PROCESS)
        kernel32.SetEvent(call)
        kernel32.CloseHandle(call)
        kernel32.CloseHandle(mutex)
        return False
    _first = _First(mutex, call)
    return True


def on_second_launch(react: Callable[[], None]) -> None:
    """Что сделать, когда игрок запустил Петитку ещё раз. Новый обработчик заменяет прежний."""
    if _first is None:
        return
    waiting, _first.react = _first.react is not None, react
    if not waiting:
        threading.Thread(target=_first.listen, name="second-launch", daemon=True).start()
