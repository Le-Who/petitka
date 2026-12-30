"""Иконки предметов. Они принадлежат HoYoverse, поэтому в репозитории и релизе их нет.

Приложение скачивает их с открытого CDN Miracle Parade на компьютер игрока и дальше работает без интернета.
"""

from __future__ import annotations

import concurrent.futures as futures
import re
import threading
from collections.abc import Callable, Iterable
from pathlib import Path

import httpx

from .catalog_build import AGENT, CDN

SAFE = re.compile(r"^[A-Za-z0-9_\-./]+\.(?:webp|png|jpg|svg)$")


class IconCache:
    def __init__(self, folder: Path, cdn: str = CDN):
        self.folder, self.cdn = folder, cdn
        self._client: httpx.Client | None = None
        self._lock = threading.Lock()
        self._busy: dict[str, threading.Lock] = {}
        self._missing: set[str] = set()

    def path(self, name: str) -> Path | None:
        """Место файла на диске, даже если он ещё не скачан. Подозрительное имя отклоняется."""
        if not SAFE.match(name) or ".." in name:
            return None
        return self.folder / name.replace("/", "__")

    def _http(self) -> httpx.Client:
        with self._lock:
            if self._client is None:
                self._client = httpx.Client(headers={"User-Agent": AGENT}, timeout=10, follow_redirects=True,
                                            limits=httpx.Limits(max_connections=12))
            return self._client

    def get(self, name: str) -> Path | None:
        """Файл с диска либо из сети. None: иконки нет или нет интернета, интерфейс покажет заглушку."""
        path = self.path(name)
        if path is None or name in self._missing:
            return None
        if path.is_file():
            return path
        with self._busy.setdefault(name, threading.Lock()):
            if not path.is_file():
                self._download(name, path)
        return path if path.is_file() else None

    def _download(self, name: str, path: Path) -> None:
        try:
            response = self._http().get(self.cdn + name)
        except httpx.HTTPError:
            return
        if response.status_code == 404:
            self._missing.add(name)
        if response.status_code != 200 or not response.headers.get("content-type", "").startswith("image/"):
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        draft = path.with_name(f"{path.name}.tmp")
        draft.write_bytes(response.content)
        draft.replace(path)

    def missing(self, names: Iterable[str]) -> list[str]:
        have = {entry.name for entry in self.folder.iterdir()} if self.folder.is_dir() else set()
        return [name for name in dict.fromkeys(names) if name.replace("/", "__") not in have]

    def warm(self, names: Iterable[str], progress: Callable[[int, int], None] = lambda _done, _all: None,
             stop: threading.Event | None = None) -> dict:
        """Скачивает недостающие иконки. Можно прервать и продолжить позже."""
        todo = self.missing(names)
        done = failed = 0
        with futures.ThreadPoolExecutor(8) as pool:
            for path in pool.map(lambda name: None if stop and stop.is_set() else self.get(name), todo):
                done += 1
                failed += path is None
                if done % 20 == 0 or done == len(todo):
                    progress(done, len(todo))
        return {"wanted": len(todo), "saved": len(todo) - failed, "failed": failed}
