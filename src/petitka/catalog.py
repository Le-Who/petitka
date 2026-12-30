"""Справочник игры: загрузка снимка, поиск по русским и английским именам, группы ингредиентов."""

from __future__ import annotations

import difflib
import gzip
import json
import re
import zlib
from functools import cache, cached_property
from pathlib import Path
from typing import Any

from .catalog_build import SCHEMA, SITE

BUNDLED = Path(__file__).parent / "data" / "catalog.json.gz"
KIND_NAMES = {
    "critter": "Существо",
    "crop": "Урожай",
    "forage": "Находка",
    "furniture": "Мебель",
    "clothing": "Одежда",
    "recipe": "Рецепт",
    "item": "Предмет",
    "currency": "Валюта",
}
RARITY_NAMES = {1: "Среднее", 2: "Высокое", 3: "Редкое", 4: "Особое", 5: "Чудесное"}
SITE_PATHS = {
    "critter": "gallery",
    "crop": "gallery",
    "forage": "gallery",
    "furniture": "furniture",
    "clothing": "clothing",
    "recipe": "recipes",
    "item": "items",
    "currency": "currencies",
}


def fold(text: str) -> str:
    """Приводит текст к виду для сравнения: регистр, ё, кавычки и дефисы не мешают."""
    text = text.casefold().replace("ё", "е")
    return re.sub(r"[^\w]+", " ", text).strip()


@cache
def _shipped() -> dict[str, dict]:
    """Предметы встроенного снимка. Помнит имена того, что из свежего справочника исчезло."""
    return json.loads(gzip.decompress(BUNDLED.read_bytes()))["items"]


class Catalog:
    """Неизменяемый снимок. Обновление создаёт новый объект."""

    def __init__(self, data: dict, origin: str = "bundled"):
        self.data, self.origin = data, origin
        self.meta: dict = data["meta"]
        self.items: dict[str, dict] = data["items"]
        self.neighbors: dict[str, dict] = {n["id"]: n for n in data["neighbors"]}
        self.islets: dict[str, dict] = {i["id"]: i for i in data["islets"]}
        self.farm: dict[str, dict] = {c["key"]: c for c in data["farm"]}
        self.flowers: dict[str, dict] = {c["id"]: c for c in data["flowers"]["colours"]}
        self.flower_pairs: list[dict] = data["flowers"]["pairs"]
        self.tags: dict[str, dict] = data["tags"]
        self.classes: dict[str, dict] = data["classes"]

    @classmethod
    def load(cls, updated: Path | None = None) -> Catalog:
        """Берёт более свежий из двух снимков: встроенного и скачанного. Битый файл не мешает запуску."""
        found = []
        for path, origin in ((updated, "updated"), (BUNDLED, "bundled")):
            if path is None or not path.is_file():
                continue
            try:
                data = json.loads(gzip.decompress(path.read_bytes()))
                if data["meta"]["schema"] == SCHEMA:
                    found.append(cls(data, origin))
            except (OSError, EOFError, zlib.error, ValueError, KeyError):
                continue
        if not found:
            raise RuntimeError("Справочник не найден. Переустановите приложение.")
        return max(found, key=lambda c: c.meta["built_at"])

    @property
    def version(self) -> str:
        return self.meta["built_at"]

    def item(self, key: str) -> dict | None:
        return self.items.get(key)

    def name(self, key: str) -> str:
        entry = self.items.get(key) or self.neighbors.get(key) or self.islets.get(key) or self.brief(key)
        return entry["ru"]

    def brief(self, key: str) -> dict:
        """Короткая карточка для интерфейса."""
        item = self.items.get(key)
        if item is None:
            old = _shipped().get(key, {})
            return {"id": key, "ru": old.get("ru", key), "en": old.get("en", key), "icon": old.get("icon"), "kind": "unknown"}
        out = {k: item[k] for k in ("id", "ru", "en", "kind", "icon", "sell", "rarity", "cat") if item.get(k) is not None}
        if "rarity" not in out:
            grade = item.get("flower", {}).get("tier")
            if grade is None and "crop" in item:
                grade = {"stunted": 1, "regular": 1, "strange": 3, "plump": 3, "dreamcrown": 4, "radiant": 5}[
                    item["crop"]["grade"]
                ]
            if grade is not None:
                out["rarity"] = grade
        return out

    def neighbor_brief(self, key: str) -> dict:
        person = self.neighbors[key]
        return {k: person.get(k) for k in ("id", "ru", "en", "icon", "galaxy", "birthday")}

    def link(self, key: str) -> str | None:
        """Страница предмета в источнике, чтобы проверить факт одним щелчком."""
        if person := self.neighbors.get(key):
            return f"{SITE}/rus/neighbors/{person['slug']}"
        item = self.items.get(key)
        return f"{SITE}/rus/{SITE_PATHS[item['kind']]}/{item['slug']}" if item and item["kind"] in SITE_PATHS else None

    @cached_property
    def dishes(self) -> dict[str, dict]:
        return {key: item for key, item in self.items.items() if "dish" in item}

    @cached_property
    def by_class(self) -> dict[str, list[str]]:
        groups: dict[str, list[str]] = {}
        for key, item in self.items.items():
            for name in item.get("counts") or ():
                groups.setdefault(name, []).append(key)
        return groups

    @cached_property
    def used_in(self) -> dict[str, list[str]]:
        """Предмет → рецепты (блюда и чертежи), где он подходит."""
        uses: dict[str, list[str]] = {}
        for key, item in self.items.items():
            fits = {fit for slot in item.get("dish", {}).get("slots", ()) for fit in slot["fits"]}
            fits |= {row["id"] for row in item.get("materials") or ()}
            for fit in fits:
                uses.setdefault(fit, []).append(key)
        return uses

    @cached_property
    def made_by(self) -> dict[str, str]:
        """Предмет → чертёж, который его делает."""
        return {item["makes"]["id"]: key for key, item in self.items.items() if item.get("makes")}

    def tag_name(self, tag: str) -> str:
        extra = {
            "ingredient:contains-fruit": "Блюда с фруктами",
            "ingredient:contains-seafood": "Блюда с морепродуктами",
            "ingredient:contains-tomato": "Блюда с помидорами",
            "creature:beetle": "Жуки",
        }
        if tag in extra:
            return extra[tag]
        if row := self.tags.get(tag):
            return row["ru"]
        family, _, key = tag.partition(":")
        if family == "plant" and key in self.classes:
            return self.classes[key]["ru"]
        return key.replace("-", " ")

    def table(self, key: str, section: str | None = None) -> Any:
        table = self.data["tables"].get(key) or {}
        if section is None:
            return table
        return next((s["rows"] for s in table.get("sections", ()) if s["id"] == section), [])

    @cached_property
    def _index(self) -> list[tuple[str, str, str]]:
        return [(key, fold(item["ru"]), fold(item["en"])) for key, item in self.items.items()]

    def search(self, query: str, kinds: set[str] | None = None, limit: int = 30, allow: set[str] | None = None) -> list[dict]:
        """Ищет по обоим языкам. Сначала точные совпадения, затем начала слов, затем вхождения."""
        words = fold(query).split()
        if not words:
            return []
        whole, found = " ".join(words), []
        for key, ru, en in self._index:
            if (kinds and self.items[key]["kind"] not in kinds) or (allow is not None and key not in allow):
                continue
            best = 9
            for name in (ru, en):
                if name == whole:
                    best = 0
                elif name.startswith(whole):
                    best = min(best, 1)
                elif all(any(part.startswith(word) for part in name.split()) for word in words):
                    best = min(best, 2)
                elif all(word in name for word in words):
                    best = min(best, 3)
            if best < 9:
                found.append((best, len(ru), ru, key))
        if not found and len(whole) > 3:  # опечатка: «помидорр»
            names = {name: key for key, ru, en in self._index for name in (en, ru) if allow is None or key in allow}
            close = [names[name] for name in difflib.get_close_matches(whole, names, limit, 0.8)]
            return [self.brief(key) for key in dict.fromkeys(close) if not kinds or self.items[key]["kind"] in kinds]
        return [self.brief(key) for *_, key in sorted(found)[:limit]]

    def people(self, query: str) -> list[dict]:
        """Соседи, чьё имя начинается с этих букв."""
        start = fold(query).strip()
        return [
            self.neighbor_brief(key)
            for key, person in self.neighbors.items()
            if start and person["role"] == "neighbor" and any(fold(person[name]).startswith(start) for name in ("ru", "en"))
        ]

    def by_name(self, text: str) -> str | None:
        """Точное имя на русском или английском → предмет."""
        return self._names.get(fold(text))

    @cached_property
    def _names(self) -> dict[str, str]:
        out: dict[str, str] = {}

        def rank(row: tuple[str, str, str]) -> tuple[bool, int]:
            """Чертёж уступает предмету. Из тёзок нужнее тот, что чаще идёт в дело: материал «Бамбук», а не растение."""
            item = self.items[row[0]]
            return item["kind"] == "recipe" and "dish" not in item, -len(self.used_in.get(row[0], ()))

        for key, ru, en in sorted(self._index, key=rank):
            out.setdefault(ru, key)
            out.setdefault(en, key)
        return out
