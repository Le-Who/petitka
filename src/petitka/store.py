"""Локальное хранилище игрока.

Всё, что приложение знает об игроке, лежит в одной таблице записей «вид + ключ → данные». У каждой записи есть
время наблюдения, источник и уверенность. Любое изменение проходит через `change()`, поэтому любое изменение,
включая импорт целиком, можно отменить одной кнопкой.

Правило, на котором держатся расчёты: нет записи — неизвестно; количество 0 — игрок проверил, предмета нет.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

FORMAT = 1
SOURCES = {
    "manual": "вручную",
    "screenshot": "со снимка",
    "video": "с записи экрана",
    "action": "отметка действия",
    "demo": "пример",
    "restore": "из копии",
    "import": "импорт файла",
}


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class Record:
    kind: str
    key: str
    data: dict
    observed_at: str
    source: str
    confidence: float
    updated_at: str

    @property
    def age_hours(self) -> float:
        return (datetime.now(UTC) - datetime.fromisoformat(self.observed_at)).total_seconds() / 3600


def _check(row: Record) -> None:
    """Запись из чужого файла. С неверным количеством план дня не посчитается, поэтому такую копию лучше не принимать."""
    texts = (row.kind, row.key, row.source, row.updated_at)
    if not all(isinstance(text, str) for text in texts) or not isinstance(row.data, dict):
        raise TypeError
    if not 0 <= float(row.confidence) <= 1 or datetime.fromisoformat(row.observed_at).tzinfo is None:
        raise ValueError
    if row.kind in ("stock", "keep"):
        qty = row.data["qty"]
        if not (type(qty) is int and qty >= 0 or qty is None and row.kind == "keep"):
            raise ValueError


def _shifted_back(now: dict | None, step: dict) -> int | None:
    """Сколько станет предмета, если вернуть одно действие, а более поздние оставить. None: игрок пересчитал запас сам."""
    before, after = step["before"], step["after"]
    if step["kind"] != "stock" or not (now and before and after) or now["observed_at"] != after["observed_at"]:
        return None
    return now["data"]["qty"] + before["data"]["qty"] - after["data"]["qty"]


class BackupError(ValueError):
    """Файл копии нельзя восстановить. Текущие данные не изменены."""


class StoreBusy(Exception):
    """Папку с данными уже открыла другая копия приложения."""


class Change:
    """Набор правок, который сохраняется и отменяется целиком."""

    def __init__(self, store: Store, label: str, source: str, observed_at: str | None):
        self.store, self.label, self.source = store, label, source
        self.id = uuid.uuid4().hex[:12]
        self.observed_at = observed_at or utc_now()
        self.steps: dict[tuple[str, str], list[dict | None]] = {}

    def _step(self, kind: str, key: str, after: dict | None) -> None:
        current = self.store._cache.get(kind, {}).get(key)
        before = asdict(current) if current else None
        step = self.steps.setdefault((kind, key), [before, None])
        step[1] = after
        self.store._write(kind, key, after)

    def put(
        self,
        kind: str,
        key: str,
        data: dict,
        *,
        observed_at: str | None = None,
        source: str | None = None,
        confidence: float = 1.0,
    ) -> None:
        self._step(
            kind,
            key,
            {
                "kind": kind,
                "key": key,
                "data": data,
                "observed_at": observed_at or self.observed_at,
                "source": source or self.source,
                "confidence": round(float(confidence), 3),
                "updated_at": utc_now(),
            },
        )

    def merge(self, kind: str, key: str, **fields: Any) -> dict:
        """Меняет отдельные поля записи, остальные оставляет."""
        current = self.store.get(kind, key)
        data = {**(current.data if current else {}), **fields}
        self.put(kind, key, data)
        return data

    def delete(self, kind: str, key: str) -> None:
        if self.store.get(kind, key):
            self._step(kind, key, None)


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path) if str(path) != ":memory:" else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None, timeout=3)
        try:
            self._prepare()
        except sqlite3.OperationalError as error:
            self._db.close()
            if "locked" in str(error):
                raise StoreBusy from error
            raise
        self._cache: dict[str, dict[str, Record]] = {}
        self._read_all()
        self.version = 1

    def _prepare(self) -> None:
        """Файл открывает только одна копия приложения: записи живут в памяти, и вторая затёрла бы правки первой."""
        self._db.executescript("""
            PRAGMA locking_mode=EXCLUSIVE; PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;
            CREATE TABLE IF NOT EXISTS records(kind TEXT NOT NULL, key TEXT NOT NULL, data TEXT NOT NULL,
                observed_at TEXT NOT NULL, source TEXT NOT NULL, confidence REAL NOT NULL, updated_at TEXT NOT NULL,
                PRIMARY KEY(kind, key)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS changes(id TEXT PRIMARY KEY, at TEXT NOT NULL, label TEXT NOT NULL,
                source TEXT NOT NULL, steps TEXT NOT NULL, undone_at TEXT);
            CREATE INDEX IF NOT EXISTS changes_at ON changes(at);
        """)

    def _read_all(self) -> None:
        self._cache.clear()
        for kind, key, data, *rest in self._db.execute("SELECT * FROM records"):
            self._cache.setdefault(kind, {})[key] = Record(kind, key, json.loads(data), *rest)

    def _write(self, kind: str, key: str, row: dict | None) -> None:
        if row is None:
            self._db.execute("DELETE FROM records WHERE kind=? AND key=?", (kind, key))
            self._cache.get(kind, {}).pop(key, None)
            return
        self._db.execute(
            "INSERT OR REPLACE INTO records VALUES(?,?,?,?,?,?,?)",
            (
                kind,
                key,
                json.dumps(row["data"], ensure_ascii=False),
                row["observed_at"],
                row["source"],
                row["confidence"],
                row["updated_at"],
            ),
        )
        self._cache.setdefault(kind, {})[key] = Record(**row)

    # Чтение ---------------------------------------------------------------

    def get(self, kind: str, key: str) -> Record | None:
        with self._lock:
            return self._cache.get(kind, {}).get(key)

    def data(self, kind: str, key: str, default: dict | None = None) -> dict:
        record = self.get(kind, key)
        return record.data if record else (default if default is not None else {})

    def all(self, kind: str, prefix: str = "") -> dict[str, Record]:
        with self._lock:
            rows = self._cache.get(kind, {})
            return {k: v for k, v in rows.items() if k.startswith(prefix)} if prefix else dict(rows)

    def kinds(self) -> list[str]:
        with self._lock:
            return list(self._cache)

    # Изменения --------------------------------------------------------------

    @contextmanager
    def change(
        self, label: str, source: str = "manual", observed_at: str | None = None, *, quiet: bool = False
    ) -> Iterator[Change]:
        """Одна отменяемая операция. При ошибке внутри блока не сохраняется ничего.

        quiet: мелочь вроде выбранной темы, в историю изменений не попадает.
        """
        with self._lock:
            change = Change(self, label, source, observed_at)
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield change
                steps = [
                    {"kind": kind, "key": key, "before": before, "after": after}
                    for (kind, key), (before, after) in change.steps.items()
                    if before != after
                ]
                if steps and not quiet:
                    self._db.execute(
                        "INSERT INTO changes VALUES(?,?,?,?,?,NULL)",
                        (change.id, utc_now(), label, source, json.dumps(steps, ensure_ascii=False)),
                    )
                self._db.execute("COMMIT")
            except BaseException:
                self._abandon()
                raise
            if steps:
                self.version += 1

    def _abandon(self) -> None:
        """Возвращает память к тому, что на диске. Когда место кончилось, SQLite уже откатил операцию сам."""
        if self._db.in_transaction:
            self._db.execute("ROLLBACK")
        self._read_all()

    def undo(self, change_id: str) -> dict:
        """Возвращает прежние значения. Записи, изменённые позже, не трогает: новое наблюдение важнее отмены.

        Исключение: запасы, которые изменило действие. Пока их не пересчитали заново, возвращается разница. Если
        полученное тем временем потратили, отмена не делает ничего: статус "spent" и предметы в "items".
        """
        with self._lock:
            row = self._db.execute("SELECT label, steps, undone_at, source FROM changes WHERE id=?", (change_id,)).fetchone()
            if row is None:
                return {"status": "missing", "restored": 0, "kept": []}
            if row[2]:
                return {"status": "already", "restored": 0, "kept": [], "label": row[0]}
            writes, kept, spent = [], [], []
            for step in json.loads(row[1]):
                kind, key = step["kind"], step["key"]
                current = self._cache.get(kind, {}).get(key)
                now = asdict(current) if current else None
                back = _shifted_back(now, step) if row[3] == "action" else None
                if now == step["after"]:
                    writes.append((kind, key, step["before"]))
                elif back is None:
                    kept.append({"kind": kind, "key": key})
                elif back < 0:
                    spent.append(key)
                else:
                    writes.append((kind, key, {**now, "data": {"qty": back}, "updated_at": utc_now()}))
            if spent:
                return {"status": "spent", "restored": 0, "kept": [], "items": spent, "label": row[0]}
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for write in writes:
                    self._write(*write)
                if writes:
                    self._db.execute("UPDATE changes SET undone_at=? WHERE id=?", (utc_now(), change_id))
                self._db.execute("COMMIT")
            except BaseException:
                self._abandon()
                raise
            self.version += 1
            return {"status": "ok", "restored": len(writes), "kept": kept, "label": row[0]}

    def history(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, at, label, source, steps, undone_at FROM changes ORDER BY rowid DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {"id": i, "at": at, "label": label, "source": source, "count": len(json.loads(steps)), "undone_at": undone}
            for i, at, label, source, steps, undone in rows
        ]

    def writers(self, limit: int = 300) -> dict[tuple[str, str], str]:
        """Чем последний раз менялась каждая запись: (вид, ключ) → источник изменения. Отменённые изменения не считаются."""
        with self._lock:
            rows = self._db.execute(
                "SELECT source, steps FROM changes WHERE undone_at IS NULL ORDER BY rowid DESC LIMIT ?", (limit,)
            ).fetchall()
        found: dict[tuple[str, str], str] = {}
        for source, steps in rows:
            for step in json.loads(steps):
                found.setdefault((step["kind"], step["key"]), source)
        return found

    # Копии --------------------------------------------------------------------

    def export(self) -> dict:
        with self._lock:
            return {
                "app": "petitka",
                "format": FORMAT,
                "saved_at": utc_now(),
                "records": [asdict(record) for rows in self._cache.values() for record in rows.values()],
            }

    def backup(self, destination: Path) -> Path:
        """Один файл .petitka, который открывается на любом компьютере."""
        destination.parent.mkdir(parents=True, exist_ok=True)
        draft = destination.with_suffix(".tmp")
        with zipfile.ZipFile(draft, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("petitka.json", json.dumps(self.export(), ensure_ascii=False, indent=1))
        draft.replace(destination)
        return destination

    def restore(self, content: bytes) -> dict:
        """Заменяет данные содержимым копии. Проверяет файл целиком до первой записи, результат можно отменить."""
        import io

        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                info = archive.getinfo("petitka.json")
                if info.file_size > 64 * 1024 * 1024:
                    raise BackupError("Файл копии слишком большой.")
                packet = json.loads(archive.read(info))
        except (zipfile.BadZipFile, KeyError, ValueError, OSError) as error:
            if isinstance(error, BackupError):
                raise
            raise BackupError("Это не резервная копия Петитки или файл повреждён.") from None
        if not isinstance(packet, dict) or packet.get("app") != "petitka" or packet.get("format") != FORMAT:
            raise BackupError("Копия сделана другой версией приложения.")
        try:
            if not isinstance(packet["records"], list):
                raise TypeError
            rows = [Record(**row) for row in packet["records"]]
            for row in rows:
                _check(row)
        except (KeyError, TypeError, ValueError):
            raise BackupError("В копии есть нечитаемые записи. Данные не изменены.") from None
        fresh = {(row.kind, row.key) for row in rows}
        if len(fresh) != len(rows):
            raise BackupError("В копии одна и та же запись встречается дважды. Данные не изменены.")
        with self.change("Восстановление из копии", "restore") as change:
            for kind, records in list(self._cache.items()):
                for key in list(records):
                    if (kind, key) not in fresh:
                        change.delete(kind, key)
            for row in rows:
                change.put(row.kind, row.key, row.data, observed_at=row.observed_at, source=row.source, confidence=row.confidence)
        return {"records": len(rows), "saved_at": packet.get("saved_at"), "change": change.id}

    def close(self) -> None:
        with self._lock:
            self._db.close()
