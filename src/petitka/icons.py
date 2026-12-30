"""Иконки предметов. Они принадлежат HoYoverse, поэтому в репозитории и релизе их нет.

Приложение скачивает их с открытого CDN Miracle Parade на компьютер игрока и дальше работает без интернета.
"""

from __future__ import annotations

import concurrent.futures as futures
import re
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path

import httpx

from .catalog_build import AGENT, CDN

SAFE = re.compile(r"^[A-Za-z0-9_\-./]+\.(?:webp|png|jpg|svg)$")
QUIET = 20.0  # секунд без попыток, если связи нет: иначе каждая картинка на экране по очереди ждёт отказа
PATIENCE = 16  # столько обрывов подряд терпит полная загрузка


class IconCache:
    def __init__(self, folder: Path, cdn: str = CDN):
        self.folder, self.cdn = folder, cdn
        self._client: httpx.Client | None = None
        self._lock = threading.Lock()
        self._busy: dict[str, threading.Lock] = {}
        self._absent = folder / "absent.txt"  # картинки, которых нет и на сайте: ждать их незачем
        self._missing = set(self._absent.read_text("utf-8").split()) if self._absent.is_file() else set()
        self._offline_until = 0.0

    def path(self, name: str) -> Path | None:
        """Место файла на диске, даже если он ещё не скачан. Подозрительное имя отклоняется."""
        if not SAFE.match(name) or ".." in name:
            return None
        return self.folder / name.replace("/", "__")

    def _http(self) -> httpx.Client:
        with self._lock:
            if self._client is None:
                self._client = httpx.Client(
                    headers={"User-Agent": AGENT}, timeout=10, follow_redirects=True, limits=httpx.Limits(max_connections=12)
                )
            return self._client

    def get(self, name: str) -> Path | None:
        """Файл с диска либо из сети. None: иконки нет или нет интернета, интерфейс покажет заглушку."""
        path = self.path(name)
        if path is None or name in self._missing:
            return None
        if not path.is_file() and time.monotonic() >= self._offline_until and not self._fetch(name, path):
            self._offline_until = time.monotonic() + QUIET
        return path if path.is_file() else None

    def _fetch(self, name: str, path: Path) -> bool:
        """Скачивает один файл. False: связи нет, и другие файлы сейчас тоже не скачаются."""
        with self._busy.setdefault(name, threading.Lock()):
            if path.is_file():
                return True
            try:
                response = self._http().get(self.cdn + name)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                return False
            except httpx.HTTPError:
                return True
            if response.status_code == 404:
                self._note_absent(name)
            if response.status_code == 200 and response.headers.get("content-type", "").startswith("image/"):
                path.parent.mkdir(parents=True, exist_ok=True)
                draft = path.with_name(f"{path.name}.tmp")
                draft.write_bytes(response.content)
                draft.replace(path)
            return True

    def _note_absent(self, name: str) -> None:
        with self._lock:
            self._missing.add(name)
            self.folder.mkdir(parents=True, exist_ok=True)
            self._absent.write_text("\n".join(sorted(self._missing)), "utf-8")

    def forget_absent(self) -> None:
        """Справочник обновился: недостающие картинки могли появиться."""
        with self._lock:
            self._missing.clear()
            self._absent.unlink(missing_ok=True)

    def missing(self, names: Iterable[str]) -> list[str]:
        """Что ещё стоит скачать."""
        have = {entry.name for entry in self.folder.iterdir()} if self.folder.is_dir() else set()
        return [name for name in dict.fromkeys(names) if name.replace("/", "__") not in have and name not in self._missing]

    def warm(self, names: Iterable[str], progress: Callable[[int, int], None] = lambda _done, _all: None) -> dict:
        """Скачивает недостающие иконки. Если приложение закрыть, в следующий раз докачаются остальные."""
        todo = self.missing(names)
        lost = 0

        def one(name: str) -> None:
            nonlocal lost
            if lost < PATIENCE and (path := self.path(name)):
                lost = 0 if self._fetch(name, path) else lost + 1

        with futures.ThreadPoolExecutor(8) as pool:
            for done, _ in enumerate(pool.map(one, todo), 1):
                if done % 20 == 0 or done == len(todo):
                    progress(done, len(todo))
        failed = len(self.missing(todo))
        return {"wanted": len(todo), "saved": len(todo) - failed, "failed": failed}
