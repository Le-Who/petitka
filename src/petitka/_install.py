"""Автономный помощник обновления. Работает из копии встроенного Python, только со стандартной библиотекой."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

EXE = "Петитка.exe"
# При закрытии в папке программы могут оставаться «Данные», снимки и любые другие файлы игрока.
# Переносим только эти части сборки. Старый exe убираем первым, новый устанавливаем последним.
FILES = (EXE, "app", "LICENSE", "Прочти меня.txt", "Исходный код.txt", "Лицензии библиотек.txt")


def check_layout(home: Path, data: Path) -> None:
    if data.resolve().is_relative_to((home / "app").resolve()):
        raise ValueError("Папка данных находится внутри app.")
    for name in FILES:
        path = home / name
        if path.is_symlink() or path.is_junction() or (path.exists() and path.is_dir() != (name == "app")):
            raise ValueError("Нестандартная папка программы.")
    if not (home / EXE).is_file() or not (home / "app" / "pythonw.exe").is_file():
        raise ValueError("Нет программы для обновления.")


def _move(source: Path, target: Path) -> None:
    # Запускающий exe и антивирус могут ещё кратко удерживать файлы после выхода из приложения.
    deadline = time.monotonic() + 8
    while True:
        try:
            source.rename(target)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.2)


def _launch(home: Path, data: Path) -> None:
    process = subprocess.Popen([home / EXE, "--data", data], cwd=home, close_fds=True)
    try:
        if process.wait(timeout=65) != 0:
            raise OSError("Петитка не запустилась.")
    except subprocess.TimeoutExpired:
        pass


def activate(saved: Path, data: Path) -> None:
    """Замена на одном диске. При ошибке возвращаем уже передвинутые файлы в обратном порядке."""
    home, new = saved.parent, saved / "Петитка"
    check_layout(home, data)
    moves = []
    try:
        check_layout(new, data)
        for source, target in ((home, saved), (new, home)):
            for name in FILES if source == home else reversed(FILES):
                if source == home and not (source / name).exists():
                    continue
                _move(source / name, target / name)
                moves.append((target / name, source / name))
        _launch(home, data)
    except (OSError, ValueError):
        with suppress(OSError):
            (saved / "update" / "failed").touch()
        for source, target in reversed(moves):
            _move(source, target)
        _launch(home, data)
        raise


def main() -> None:
    import _winapi

    helper = Path(__file__).resolve().parent
    saved = helper.parent
    data = Path(sys.argv[1])
    if helper.name != "update" or not saved.name.startswith("Петитка ") or not data.is_absolute():
        raise ValueError("Неизвестная папка обновления.")
    query_limited_information = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION для GetExitCodeProcess
    parent = _winapi.OpenProcess(_winapi.SYNCHRONIZE | query_limited_information, False, os.getppid())
    try:
        check_layout(saved.parent, data)
        check_layout(saved / "Петитка", data)
        (helper / "ready").touch(exist_ok=False)
        if sys.stdin.buffer.readline() != b"install\n":
            return
        if _winapi.WaitForSingleObject(parent, 90_000) != _winapi.WAIT_OBJECT_0 or _winapi.GetExitCodeProcess(parent):
            (helper / "failed").touch()
            return
    finally:
        _winapi.CloseHandle(parent)
    activate(saved, data)


if __name__ == "__main__":
    main()
