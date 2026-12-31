"""Проверка релиза форка, подготовка обновления Windows и резервной копии по кнопке игрока."""

from __future__ import annotations

import hashlib
import logging
import ntpath
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from . import __version__, _install
from .catalog_build import AGENT
from .web import UserError

if TYPE_CHECKING:
    from .app import App

Progress = Callable[[str, float], None]
log = logging.getLogger("petitka")
REPOSITORY = "pupa-jupa/dunitka"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
CDNS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com", "github-releases.githubusercontent.com"}
MB = 1024 * 1024
MAX_ARCHIVE, MAX_UNPACKED = 512 * MB, 1536 * MB
INVALID = "Не удалось проверить выпуск на GitHub. Текущая версия останется на месте."
BAD_ZIP = "В архиве обновления есть ошибка. Программа не изменена."


def latest() -> dict:
    try:
        response = httpx.get(API, headers={"User-Agent": AGENT}, timeout=15, follow_redirects=False)
        if response.status_code == 404:
            return {"current": __version__, "newer": False}
        response.raise_for_status()
        release = response.json()
    except (httpx.HTTPError, ValueError) as error:
        raise UserError("Не удалось узнать о новой версии. Проверьте интернет и повторите позже.") from error
    if not isinstance(release, dict) or release.get("draft") is not False or release.get("prerelease") is not False:
        raise UserError(INVALID)
    tag = release.get("tag_name")
    if not isinstance(tag, str) or not re.fullmatch(r"v\d{1,5}\.\d{1,5}\.\d{1,5}", tag, re.ASCII):
        raise UserError(INVALID)
    version = tag[1:]
    return {
        "current": __version__,
        "latest": version,
        "newer": tuple(map(int, version.split("."))) > tuple(map(int, __version__.split("."))),
        "url": f"{RELEASES}/tag/{tag}",
        "assets": release.get("assets"),
    }


def _download(release: dict, path: Path, progress: Progress) -> None:
    version = release["latest"]
    name = f"Petitka-{version}-windows-x64.zip"
    url = f"{RELEASES}/download/v{version}/{name}"
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise UserError(INVALID)
    matches = [a for a in assets if isinstance(a, dict) and a.get("name") == name]
    if len(matches) != 1 or matches[0].get("state") != "uploaded" or matches[0].get("browser_download_url") != url:
        raise UserError("Для этого выпуска ещё нет готовой сборки Windows. Повторите позже.")
    size, digest = matches[0].get("size"), matches[0].get("digest")
    if type(size) is not int or not 0 < size <= MAX_ARCHIVE or not re.fullmatch("sha256:[0-9a-f]{64}", str(digest)):
        raise UserError(INVALID)
    if shutil.disk_usage(path.parent).free < size + 16 * MB:
        raise UserError("Для загрузки обновления не хватает места на диске.")

    checksum, received = hashlib.sha256(), 0
    with httpx.Client(headers={"User-Agent": AGENT, "Accept-Encoding": "identity"}, timeout=30) as client:
        for _ in range(3):
            with client.stream("GET", url, follow_redirects=False) as response:
                if response.next_request is not None:
                    target = response.next_request.url
                    if target.scheme != "https" or target.host not in CDNS or target.userinfo or target.port:
                        raise UserError(INVALID)
                    url = str(target)
                    continue
                response.raise_for_status()
                with path.open("xb") as file:
                    for chunk in response.iter_bytes(MB):
                        received += len(chunk)
                        if received > size:
                            raise UserError(INVALID)
                        file.write(chunk)
                        checksum.update(chunk)
                        progress(f"Версия {version} · {received / MB:.0f} из {size / MB:.0f} МБ", 0.05 + 0.6 * received / size)
                break
    if received != size or f"sha256:{checksum.hexdigest()}" != digest:
        raise UserError("Размер или SHA-256 архива не совпадает с GitHub. Файл отклонён, попробуйте ещё раз.")


def _entries(archive: zipfile.ZipFile) -> list[tuple[zipfile.ZipInfo, Path]]:
    """Сборка содержит только обычные файлы под «Петитка/». Проверяем все пути ещё до записи."""
    entries, seen = [], set()
    for info in archive.infolist():
        parts = info.orig_filename.split("/")
        if (
            len(parts) < 2
            or parts[0] != "Петитка"
            or (parts[1] == "app" and len(parts) < 3)
            or (parts[1] != "app" and (len(parts) != 2 or parts[1] not in _install.FILES))
            or any(not part or part in (".", "..") or "\\" in part or ":" in part or ntpath.isreserved(part) for part in parts)
            or info.orig_filename != info.filename
            or info.filename.casefold() in seen
            or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)
            or info.external_attr & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DIRECTORY)
            or info.flag_bits & 1
            or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
        ):
            raise UserError(BAD_ZIP)
        seen.add(info.filename.casefold())
        entries.append((info, Path(*parts[1:])))
    required = set(_install.FILES) - {"app"} | {"app/python.exe", "app/pythonw.exe", "app/Lib/site-packages/petitka/__init__.py"}
    if not required.issubset({path.as_posix() for _, path in entries}):
        raise UserError(BAD_ZIP)
    return entries


def _unpack(path: Path, target: Path, progress: Progress) -> None:
    with zipfile.ZipFile(path) as archive:
        total = sum(info.file_size for info in archive.infolist())
        if total > MAX_UNPACKED or len(archive.infolist()) > 25_000:
            raise UserError(BAD_ZIP)
        if shutil.disk_usage(path.parent).free < total + 32 * MB:
            raise UserError("Не хватает места для распаковки новой версии. Освободите место и повторите.")
        entries = _entries(archive)
        target.mkdir()
        for index, (info, relative) in enumerate(entries):
            if index % 100 == 0:
                progress("Распаковываю в отдельную папку…", 0.65 + 0.2 * index / len(entries))
            destination = target / relative
            destination.parent.mkdir(exist_ok=True, parents=True)
            with archive.open(info) as source, destination.open("xb") as out:
                shutil.copyfileobj(source, out, MB)


def install_home(app: App) -> Path | None:
    """Только штатная оконная сборка. Адрес установки и папка данных не приходят с веб-страницы."""
    launcher = Path(os.environ.get("PETITKA_LAUNCHER", ""))
    if sys.platform != "win32" or not callable(getattr(app.desktop, "close_for_update", None)):
        return None
    if not launcher.is_absolute() or launcher.name != _install.EXE:
        return None
    home = launcher.parent.resolve()
    if Path(sys.executable).resolve() != home / "app" / "pythonw.exe":
        return None
    try:
        _install.check_layout(home, app.folder)
    except (ValueError, OSError):
        return None
    return home


def _preflight(new: Path, version: str) -> None:
    # Проверяем запуск именно нового встроенного интерпретатора без открытия окна и базы данных.
    code = "from petitka import __version__; from petitka.app import App; from petitka.desktop import Desktop; print(__version__)"
    result = subprocess.run(
        [new / "app" / "python.exe", "-I", "-B", "-c", code],
        cwd=new,
        capture_output=True,
        timeout=60,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode or result.stdout.strip() != version.encode("ascii"):
        raise UserError("Новая версия не прошла пробный запуск. Оставляю текущую.")


def _handoff(app: App, saved: Path) -> None:
    # Загруженные DLL Windows нельзя заменить на ходу. Помощник не зависит от старой и новой папки app.
    helper = saved / "update"
    helper.mkdir()
    runtime = saved.parent / "app"
    for name in ("python.exe", "python313.dll", "python313.zip", "python313._pth", "vcruntime140.dll", "vcruntime140_1.dll"):
        shutil.copyfile(runtime / name, helper / name)
    shutil.copyfile(Path(_install.__file__), helper / "_install.py")
    with (helper / "install.log").open("xb") as log_file:
        child = subprocess.Popen(
            [helper / "python.exe", "-I", "-B", "_install.py", app.folder.resolve()],
            cwd=helper,
            stdin=subprocess.PIPE,
            stdout=log_file,
            stderr=log_file,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    try:
        deadline = time.monotonic() + 15
        while not (helper / "ready").exists():
            if child.poll() is not None or time.monotonic() > deadline:
                raise UserError("Не удалось запустить помощник обновления. Текущая версия сохранена.")
            time.sleep(0.05)
        child.stdin.write(b"install\n")
        child.stdin.close()
        app.desktop.close_for_update()
    except Exception:
        if child.poll() is None:  # ждёт выхода этого процесса, к установленным файлам ещё не приступал
            child.terminate()
            child.wait(timeout=10)
        raise
    finally:
        child.stdin.close()


def _backup(app: App, version: str) -> None:
    name = f"перед обновлением до {version} от {datetime.now():%Y-%m-%d %H-%M-%S-%f}.petitka"
    try:
        path = app.own_store.backup(app.folder / "backups" / name)
        with zipfile.ZipFile(path) as archive:
            if archive.getinfo("petitka.json").file_size > 64 * MB or archive.testzip() is not None:
                raise ValueError("Повреждена резервная копия.")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as error:
        raise UserError("Не удалось сохранить резервную копию. Обновление отменено.") from error


def install(app: App, progress: Progress) -> dict:
    home = install_home(app)
    if not home or app.is_demo:
        raise UserError("Откройте свою планету в распакованной версии Петитки для Windows.")
    progress("Проверяю последнюю версию на GitHub…", 0.02)
    release = latest()
    if not release["newer"]:
        return {"newer": False}
    version = release["latest"]
    saved = None
    try:
        saved = Path(tempfile.mkdtemp(prefix=f"Петитка {__version__} {datetime.now():%Y-%m-%d %H-%M-%S} ", dir=home))
        archive, new = saved / "release.zip", saved / "Петитка"
        _download(release, archive, progress)
        _unpack(archive, new, progress)
        archive.unlink()
        progress("Проверяю запуск новой версии…", 0.86)
        _preflight(new, version)
        with app.changing:
            if app.is_demo or install_home(app) != home:
                raise UserError("Планета или папка программы изменилась. Запустите обновление заново.")
            progress("Сохраняю резервную копию…", 0.94)
            _backup(app, version)
            progress("Перезапускаю Петитку…", 0.99)
            _handoff(app, saved)
            saved = None  # папкой теперь владеет помощник
        return {"newer": True}
    except httpx.HTTPError as error:
        raise UserError("Не удалось скачать версию с GitHub. Проверьте интернет.") from error
    except zipfile.BadZipFile as error:
        raise UserError(BAD_ZIP) from error
    except (OSError, subprocess.SubprocessError) as error:
        log.exception("update")
        raise UserError("Не удалось подготовить обновление. Проверьте место на диске и право записи в папку Петитки.") from error
    finally:
        if saved is not None:
            shutil.rmtree(saved, ignore_errors=True)
