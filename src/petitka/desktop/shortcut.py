"""Ярлыки .lnk через IShellLink: кириллица в путях не зависит от языка Windows."""

from __future__ import annotations

import ctypes
import os
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes as wt
from dataclasses import dataclass
from pathlib import Path

ole32 = ctypes.OleDLL("ole32")
shell32 = ctypes.OleDLL("shell32")
ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
ole32.CoTaskMemFree.restype = None
ole32.CoUninitialize.restype = None

FOLDERS = {"desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "start": "{A77F5D77-2E2B-44C3-A6A2-ABA601054A51}"}
SHELL_LINK = "{00021401-0000-0000-C000-000000000046}"
I_SHELL_LINK = "{000214F9-0000-0000-C000-000000000046}"
I_PERSIST_FILE = "{0000010B-0000-0000-C000-000000000046}"
# Номера методов в таблицах интерфейсов IUnknown, IShellLinkW и IPersistFile.
QUERY, RELEASE = 0, 2
DESCRIPTION, WORK_FOLDER, ARGUMENTS, ICON, TARGET = 7, 9, 11, 17, 20
SAVE = 6
APARTMENT = 2


@dataclass(frozen=True)
class Launch:
    """Как запустить Петитку этой же сборки."""

    target: Path
    arguments: str
    folder: Path


def launch_command() -> Launch:
    if launcher := os.environ.get("PETITKA_LAUNCHER"):
        return Launch(Path(launcher), "", Path(launcher).parent)
    windowless = Path(sys.executable).with_name("pythonw.exe")
    return Launch(windowless if windowless.is_file() else Path(sys.executable), "-m petitka", Path(__file__).parents[2])


def create(place: str, icon: Path) -> Path:
    return write(_known_folder(FOLDERS[place]) / "Петитка.lnk", launch_command(), icon)


def write(path: Path, launch: Launch, icon: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _com(), _object(SHELL_LINK, I_SHELL_LINK) as link:
        _call(link, TARGET, wt.LPCWSTR(str(launch.target)))
        _call(link, ARGUMENTS, wt.LPCWSTR(launch.arguments))
        _call(link, WORK_FOLDER, wt.LPCWSTR(str(launch.folder)))
        _call(link, DESCRIPTION, wt.LPCWSTR("Личный помощник для Petit Planet"))
        if icon.is_file():
            _call(link, ICON, wt.LPCWSTR(str(icon)), ctypes.c_int(0))
        file = ctypes.c_void_p()
        _call(link, QUERY, ctypes.byref(_guid(I_PERSIST_FILE)), ctypes.byref(file))
        try:
            _call(file, SAVE, wt.LPCWSTR(str(path)), wt.BOOL(True))
        finally:
            _release(file)
    return path


@contextmanager
def _com() -> Iterator[None]:
    try:
        ole32.CoInitializeEx(None, APARTMENT)
    except OSError:  # поток уже работает с COM в другом режиме, это не мешает
        yield
        return
    try:
        yield
    finally:
        ole32.CoUninitialize()


@contextmanager
def _object(kind: str, interface: str) -> Iterator[ctypes.c_void_p]:
    pointer = ctypes.c_void_p()
    ole32.CoCreateInstance(ctypes.byref(_guid(kind)), None, 1, ctypes.byref(_guid(interface)), ctypes.byref(pointer))
    try:
        yield pointer
    finally:
        _release(pointer)


def _method(pointer: ctypes.c_void_p, number: int) -> int:
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))
    return table[0][number]


def _call(pointer: ctypes.c_void_p, number: int, *args: object) -> None:
    ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *[type(arg) if isinstance(arg, ctypes._SimpleCData) else ctypes.c_void_p
                                                       for arg in args])(_method(pointer, number))(pointer, *args)


def _release(pointer: ctypes.c_void_p) -> None:
    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(_method(pointer, RELEASE))(pointer)


def _guid(text: str) -> ctypes.Array:
    return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _known_folder(identifier: str) -> Path:
    found = ctypes.c_wchar_p()
    shell32.SHGetKnownFolderPath(ctypes.byref(_guid(identifier)), 0, None, ctypes.byref(found))
    try:
        return Path(found.value)
    finally:
        ole32.CoTaskMemFree(found)
