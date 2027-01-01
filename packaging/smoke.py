"""Проверяет готовый архив так, как его увидит игрок: `python packaging/smoke.py dist/Petitka-...zip`.

Распаковывает в папку с кириллицей и пробелом, запускает, открывает страницу, закрывает. Код выхода 1, если что-то не так.
"""

from __future__ import annotations

import ctypes
import json
import marshal
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from contextlib import contextmanager
from ctypes import wintypes as wt
from hashlib import sha256
from pathlib import Path

TITLE = "Петитка"
DIALOG_CLASS = "#32770"
WM_CLOSE = 0x0010
START_LIMIT = 90
SECTIONS = (
    "/today/state",
    "/today/plan",
    "/today/news",
    "/tasks/list",
    "/market/regions",
    "/voice/status",
    "/neighbors/list",
    "/kitchen/dishes",
    "/kitchen/market",
    "/bag/list",
    "/travel/board",
    "/travel/collection",
    "/travel/now",
    "/flowers/list",
    "/flowers/plots",
    "/farm/state",
    "/farm/rare",
    "/imports/draft",
    "/settings/all",
    "/desktop/status",
)
IMPORTS = """
import importlib, pkgutil, petitka
names = [m.name for m in pkgutil.walk_packages(petitka.__path__, "petitka.") if m.name != "petitka.__main__"]
names += ["petit_mcp.gift_finder"]
names += ["starlette.applications", "uvicorn", "httpx", "webview.platforms.winforms", "cv2", "PIL.Image"]
for name in names:
    importlib.import_module(name)
import numpy
from PIL import Image, ImageDraw, ImageFont
from petitka.vision.ocr import Ocr
picture = Image.new("RGB", (120, 48), "white")
ImageDraw.Draw(picture).text((10, 4), "137", "black", ImageFont.load_default(36))
text, _ = Ocr().texts([numpy.asarray(picture)])[0]
assert text.strip() == "137", f"вместо 137 прочитано {text!r}"
print(len(names))
"""
user32 = ctypes.WinDLL("user32")
WindowVisitor = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]


class Failed(Exception):
    """Проверка не прошла."""


def check(good: object, message: str) -> None:
    if not good:
        raise Failed(message)


def wait_for[T](get: Callable[[], T], what: str, limit: float = START_LIMIT) -> T:
    """Ждёт первого непустого ответа."""
    until = time.monotonic() + limit
    while time.monotonic() < until:
        if value := get():
            return value
        time.sleep(0.05)
    raise Failed(f"Не дождались за {limit:.0f} с: {what}")


def text_of(window: int) -> str:
    buffer = ctypes.create_unicode_buffer(4096)
    user32.GetWindowTextW(wt.HWND(window), buffer, 4096)
    return buffer.value


def class_of(window: int) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(wt.HWND(window), buffer, 256)
    return buffer.value


def tree(root: int) -> set[int]:
    """Процесс и все его потомки."""
    command = 'Get-CimInstance Win32_Process | ForEach-Object { "$($_.ProcessId) $($_.ParentProcessId)" }'
    listing = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True, check=True).stdout
    parents = [tuple(map(int, line.split())) for line in listing.splitlines() if line.strip()]
    found = {root}
    while more := {child for child, parent in parents if parent in found} - found:
        found |= more
    return found


def windows(process_ids: set[int]) -> list[int]:
    """Видимые окна Петитки, которые принадлежат этим процессам."""
    found: list[int] = []

    def visit(window: int, _: int) -> bool:
        owner = wt.DWORD()
        user32.GetWindowThreadProcessId(wt.HWND(window), ctypes.byref(owner))
        if owner.value in process_ids and user32.IsWindowVisible(wt.HWND(window)) and text_of(window) == TITLE:
            found.append(window)
        return True

    user32.EnumWindows(WindowVisitor(visit), 0)
    return found


def dialog_text(window: int) -> str:
    parts: list[str] = []

    def visit(child: int, _: int) -> bool:
        parts.append(text_of(child))
        return True

    user32.EnumChildWindows(wt.HWND(window), WindowVisitor(visit), 0)
    return "\n".join(parts)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def answers(port: int) -> bool:
    """Приложение отвечает по HTTP. Отказ без ключа доступа тоже ответ."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as response:
            return response.status == 200
    except urllib.error.HTTPError as error:
        return error.code in {401, 403}
    except OSError:
        return False


class Package:
    """Распакованная программа с отдельной папкой вместо %LOCALAPPDATA%."""

    def __init__(self, folder: Path, local: Path):
        self.folder, self.local = folder, local
        self.exe = folder / f"{TITLE}.exe"
        self.site = folder / "app" / "Lib" / "site-packages"
        self.env = {**os.environ, "LOCALAPPDATA": str(local)}

    @contextmanager
    def started(self, *arguments: str):
        """Запускает программу и в конце убирает всё, что от неё осталось."""
        process = subprocess.Popen([str(self.exe), *arguments], env=self.env, cwd=self.folder.parent)
        try:
            yield process
        finally:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
            process.wait(10)

    def mark_downloaded(self) -> None:
        """Ставит на файлы ту же метку, что и Проводник после скачивания из интернета."""
        for path in [self.exe, *self.site.rglob("*.dll")]:
            Path(f"{path}:Zone.Identifier").write_text("[ZoneTransfer]\nZoneId=3\n", encoding="ascii")


def check_checksum(archive: Path) -> None:
    note = archive.with_name(f"{archive.name}.sha256")
    check(note.is_file(), "Рядом с архивом нет файла с контрольной суммой")
    check(note.read_text("ascii").split()[0] == sha256(archive.read_bytes()).hexdigest(), "Контрольная сумма не совпала")


def names_builder(path: Path) -> bool:
    """Есть ли в файле путь компьютера сборки. В .pyc смотрим только имя исходника: numpy хранит в тексте путь своей сборки."""
    home, data = str(Path.home()).lower(), path.read_bytes()
    if path.suffix == ".pyc":
        return home in marshal.loads(data[16:]).co_filename.lower()
    return home.encode() in data.lower()


def check_contents(package: Package) -> None:
    for name in ("Прочти меня.txt", "LICENSE", "Исходный код.txt", "Лицензии библиотек.txt"):
        check((package.folder / name).is_file(), f"В архиве нет файла {name}")
    ours = [package.exe, *(p for kind in ("petitka/**/*", "**/*.pyc", "**/*.json") for p in package.site.glob(kind))]
    leaks = [p.name for p in ours if p.is_file() and names_builder(p)]
    check(not leaks, f"В файлах остались пути компьютера сборки: {leaks[:5]}")


def check_imports(package: Package) -> None:
    result = subprocess.run(
        [package.folder / "app" / "python.exe", "-X", "utf8", "-c", IMPORTS],
        env=package.env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    check(result.returncode == 0, f"Не загрузились модули:\n{result.stderr[-3000:]}")


def check_server(package: Package) -> float:
    """Запуск без окна. Возвращает время от старта до первого ответа."""
    port, begin = free_port(), time.monotonic()
    with package.started("--no-window", "--port", str(port)) as process:
        wait_for(lambda: process.poll() is not None or answers(port), "ответ страницы")
        check(process.poll() is None, "Программа закрылась сразу после запуска")
        spent = time.monotonic() - begin
    wait_for(lambda: not answers(port), "остановка сервера", 10)
    return spent


def check_sections(package: Package) -> None:
    """Каждый раздел отвечает данными примера планеты. Режим разработчика выключен, как у игрока."""
    env = {key: value for key, value in package.env.items() if key != "PETITKA_DEV"}
    command = [
        package.folder / "app" / "python.exe",
        "-X",
        "utf8",
        "-m",
        "petitka",
        "--no-window",
        "--demo",
        "--data",
        package.local / "Проверка разделов",
    ]
    process = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
    try:
        url = process.stdout.readline().strip()
        check(url, "Программа не запустилась с примером планеты")
        base, _, token = url.partition("/?t=")
        for path in SECTIONS:
            request = urllib.request.Request(f"{base}/api{path}", headers={"X-Petitka": token})
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    answer = json.load(response)
            except urllib.error.HTTPError as error:
                raise Failed(f"{path}: код {error.code}, {error.read()[:300].decode('utf-8', 'replace')}") from None
            check(answer, f"{path}: пустой ответ")
            if path == "/voice/status":
                check(answer["ready"], "В сборке отсутствуют модели для диктовки")
            if path == "/today/plan":
                check(answer["now"] and not answer["broken"], f"План дня не посчитался: {answer['broken']}")
    finally:
        process.kill()
        process.communicate()


def check_data_places(package: Package) -> None:
    usual, portable = package.local / "Petitka", package.folder / "Данные"
    check_server(package)
    check(any(usual.rglob("*")), "Данные не появились в %LOCALAPPDATA%")
    before = {p: p.stat().st_mtime_ns for p in usual.rglob("*")}
    portable.mkdir()
    check_server(package)
    check((portable / "petitka.log").exists(), "Папка «Данные» рядом с программой не используется")
    check(before == {p: p.stat().st_mtime_ns for p in usual.rglob("*")}, "Переносной режим изменил обычную папку с данными")


def check_window(package: Package) -> float:
    """Обычный двойной щелчок: окно открывается, работает на WebView2 и закрывается."""
    begin = time.monotonic()
    with package.started() as process:
        wait_for(lambda: process.poll() is not None or len(tree(process.pid)) > 1, "запуск Python")
        family = tree(process.pid)
        window = wait_for(lambda: windows(family) or ([0] if process.poll() is not None else []), "окно программы")[0]
        check(window, "Программа закрылась, не показав окна. Возможно, Петитка уже запущена на этом компьютере")
        check(class_of(window) != DIALOG_CLASS, f"Вместо окна показана ошибка:\n{dialog_text(window)}")
        spent = time.monotonic() - begin
        engine = package.folder / "Данные" / "webview" / "EBWebView"
        wait_for(engine.is_dir, "запуск WebView2", 30)
        time.sleep(2)
        user32.PostMessageW(window, WM_CLOSE, 0, 0)
        wait_for(lambda: process.poll() is not None, "закрытие программы", 30)
        check(process.returncode == 0, f"После закрытия окна код выхода {process.returncode}")
    return spent


def check_failure_message(package: Package) -> None:
    """Сломанная установка: игрок видит причину и адрес журнала."""
    entry = package.site / "petitka" / "__main__.py"
    entry.write_text("raise SystemExit('Проверка сообщения об ошибке')\n", encoding="utf-8")
    for cached in entry.parent.glob("__pycache__/__main__.*.pyc"):
        cached.unlink()
    with package.started() as process:
        window = wait_for(lambda: windows({process.pid}), "сообщение об ошибке", 30)[0]
        text = dialog_text(window)
        check("Проверка сообщения об ошибке" in text and "start.log" in text, f"В сообщении нет причины или журнала:\n{text}")
        user32.PostMessageW(window, WM_CLOSE, 0, 0)
        wait_for(lambda: process.poll() is not None, "закрытие сообщения", 10)
        check(process.returncode == 1, f"Код выхода {process.returncode} вместо 1")


def smoke(archive: Path) -> None:
    check_checksum(archive)
    with tempfile.TemporaryDirectory(prefix="Проверка Петитки ", ignore_cleanup_errors=True) as temporary:
        root = Path(temporary).resolve()
        with zipfile.ZipFile(archive) as source:
            source.extractall(root)
        package = Package(root / TITLE, root / "Локальные данные")
        package.local.mkdir()
        files = [p for p in package.folder.rglob("*") if p.is_file()]
        print(
            f"архив {archive.stat().st_size / 1e6:.0f} МБ, на диске {sum(p.stat().st_size for p in files) / 1e6:.0f} МБ, "
            f"файлов {len(files)}"
        )
        package.mark_downloaded()
        check_contents(package)
        print(f"первый запуск: страница за {check_server(package):.1f} с")
        check_sections(package)
        check_data_places(package)
        check_imports(package)
        print(f"окно за {check_window(package):.1f} с")
        check_failure_message(package)
    print("Всё в порядке")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Укажите архив: python packaging/smoke.py dist/Petitka-<версия>-windows-x64.zip")
    try:
        smoke(Path(sys.argv[1]).resolve())
    except Failed as error:
        raise SystemExit(f"ПРОВЕРКА НЕ ПРОШЛА: {error}") from None
