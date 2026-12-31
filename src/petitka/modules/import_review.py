"""Подсказки из исправлений и сравнение соседних снимков одной планеты."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from ..catalog import Catalog, fold
from ..store import Change, Store

if TYPE_CHECKING:
    from .imports import Draft, Row

MEMORY = "recognition"
LAST = "import-screen"
LIMIT = 512
GUESSES = {"name", "twins", "icon", "grade", "art", "memory"}


def _marks(row: Row) -> list[str]:
    """Запоминаем отпечатки, сами вырезки и исходные строки после сохранения не нужны."""
    names = [f"{row.kind}:image:{row.mark}"] if row.mark else []
    title = fold(row.text)
    if title and any(ch.isalpha() for ch in title) and (not row.pictures or row.kind in ("collect", "neighbor")):
        names.append(f"{row.kind}:label:{hashlib.sha256(title.encode()).hexdigest()}")
    return names


def remember(change: Change, rows: list[Row]) -> None:
    """Только явные правки сохранённых строк. Отмена импорта отменяет и обучение."""
    for row in rows:
        if not (row.checked_at and row.edits and row.key):
            continue
        for mark in _marks(row):
            answer = {"item": row.key}
            if "qty" in row.edits and ":image:" in mark and row.kind == "stock":
                answer["qty"] = row.qty
            elif "key" not in row.edits:
                continue
            if change.store.data(MEMORY, mark) != answer:
                change.put(MEMORY, mark, answer, source="manual")
    all_marks = change.store.all(MEMORY)
    if len(all_marks) > LIMIT:
        for old in sorted(all_marks.values(), key=lambda record: record.updated_at)[:-LIMIT]:
            change.delete(MEMORY, old.key)


def suggest(store: Store, catalog: Catalog, row: Row) -> None:
    """Знакомая ошибка даёт вариант для проверки, а не разрешение на запись."""
    known = catalog.neighbors if row.kind == "neighbor" else catalog.items
    for mark in _marks(row):
        answer = store.data(MEMORY, mark)
        key = answer.get("item")
        if not isinstance(key, str) or key not in known:
            continue
        if key != row.key or GUESSES.intersection(row.doubts):
            if row.key and row.key != key and all(opt["key"] != row.key for opt in row.candidates):
                row.candidates.insert(0, {"key": row.key, "score": row.confidence})
            row.key = key
            row.doubts = [code for code in row.doubts if code not in GUESSES] + ["memory"]
        qty = answer.get("qty")
        if row.kind == "stock" and ":image:" in mark and type(qty) is int and 0 <= qty <= 99_999 and qty != row.qty:
            row.options = sorted({qty, *([row.qty] if row.qty is not None else [])})
            row.qty = qty
            row.doubts = [code for code in row.doubts if code != "qty"] + ["memory_qty"]
        break


def _screens(draft: Draft, accepted: list[Row] | None = None):
    """Каждый снимок отдельно, до объединения перекрывающихся строк в черновике."""
    live = {row.id: row for row in draft.rows}
    saved = {(row.kind, row.key): row for row in accepted} if accepted is not None else None
    for picture in sorted(draft.pictures, key=lambda shot: shot.at):
        if picture.source != "screenshot" or picture.status != "read":
            continue
        groups = {}
        for row_id, raw in picture.sample.items():
            row = live.get(row_id)
            if row and row.dropped:
                continue
            kind, key, data = (row.kind, row.key, row.data) if row else (raw["kind"], raw["key"], raw["data"])
            if not key or not data:
                continue
            if saved is not None:
                kept = saved.get((kind, key))
                if not kept or kept.data != data or picture.id not in kept.pictures:
                    continue
            groups.setdefault(kind, {})[key] = {"data": data, "box": raw["box"]}
        for kind, group in groups.items():
            yield kind, picture, group


def remember_screens(change: Change, draft: Draft, accepted: list[Row]) -> None:
    """По одному последнему проверенному набору значений. Без картинок, имён файлов и координат."""
    last = {}
    for kind, picture, group in _screens(draft, accepted):
        last[kind] = picture, group
    for kind, (picture, group) in last.items():
        old = change.store.get(LAST, kind)
        if old and (old.observed_at > picture.at or old.data.get("print") == picture.print):
            continue
        sample = {"print": picture.print, "values": {key: entry["data"] for key, entry in group.items()}}
        change.put(LAST, kind, sample, observed_at=picture.at, source="screenshot")


def comparisons(store: Store, catalog: Catalog, draft: Draft) -> list[dict]:
    """Видим только кусок списка. Пропажа из кадра не означает расход предмета."""
    previous = {}
    pairs = []
    for kind, picture, group in _screens(draft):
        at, mark, name, before = previous.get(kind, ("", "", "", {}))
        old = store.get(LAST, kind)
        if old and at < old.observed_at <= picture.at and isinstance(old.data.get("values"), dict):
            at, mark, name, before = old.observed_at, old.data.get("print"), "", old.data["values"]
        current = {key: entry["data"] for key, entry in group.items()}
        previous[kind] = picture.at, picture.print, picture.name, current
        if not before or mark == picture.print:
            continue
        known = catalog.neighbors if kind == "neighbor" else catalog.items
        changes = []
        for key in dict.fromkeys([*current, *before]):
            was, now = before.get(key), current.get(key)
            if key not in known or was == now or (was is not None and not isinstance(was, dict)):
                continue
            changes.append({"key": key, "name": known[key]["ru"], "was": was, "now": now, "box": group.get(key, {}).get("box")})
        pairs.append(
            {
                "id": picture.id,
                "kind": kind,
                "name": picture.name,
                "at": picture.at,
                "previous": name,
                "previous_at": at,
                "changes": changes,
            }
        )
    return pairs[::-1]
