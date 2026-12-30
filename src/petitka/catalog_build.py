"""Собирает локальный снимок справочника из открытого API Miracle Parade.

Один и тот же код работает в `tools/build_catalog.py` (снимок в репозитории) и в приложении
(кнопка «Обновить справочник»). Снимок содержит только справочные факты: имена, цены, условия.
Прогресс игрока хранится отдельно, поэтому обновление справочника его не трогает.
"""

from __future__ import annotations

import concurrent.futures as futures
import json
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

API = "https://api.miracleparade.com/v1"
SITE = "https://miracleparade.com"
CDN = "https://cdn.miracleparade.com/icons/"
SCHEMA = 3
AGENT = "game-companion/1.0"

# Таблицы, которые приложение показывает или использует в расчётах.
TABLES = (
    "achievements",
    "bond-levels",
    "calendar",
    "catching",
    "cooking",
    "crop-grades",
    "daily-tasks",
    "drops",
    "events",
    "farming",
    "flower-breeding",
    "friendship",
    "galaxy-comparison",
    "greenmarket-crops",
    "growth-stages",
    "home-rating",
    "islets",
    "item-sources",
    "luca-arbor",
    "neighbor-planner",
    "neighbor-requests",
    "neighbor-routines",
    "neighbor-services",
    "omni-gallery",
    "omnidex",
    "redeem-codes",
    "season-of-snowfall",
    "shops",
    "upgrades",
    "voyage-companions",
    "weather",
)
BIOMES = {"planetoid.hexia": "hexia", "planetoid.tafa": "tafa", "planetoid.starsea": "starsea"}
GRADES = {"common": 1, "uncommon": 2, "rare": 3, "stellar": 4, "wondrous": 5}
# Сорт в слоте блюда: каталог нумерует кулинарный сорт растений и звёздность существ иначе, чем качество мебели.
SLOT_GRADES = {"rare": 2, "stellar": 3}
QUALITY = {"Common": 1, "Uncommon": 2, "Rare": 3, "Stellar": 4, "Wondrous": 5}
# Официальная таблица вкусов не называет ингредиенты блюд тегами. Совпадает с логикой petit-mcp.
CROP_GRADES = ("stunted", "regular", "strange", "plump", "dreamcrown", "radiant")


class CatalogError(RuntimeError):
    """Источник ответил не тем, что ожидалось. Старый снимок остаётся рабочим."""


def _client() -> httpx.Client:
    return httpx.Client(headers={"User-Agent": AGENT, "Accept-Encoding": "gzip"}, timeout=60, follow_redirects=True)


def _get(client: httpx.Client, path: str, **params: Any) -> Any:
    error: Exception | None = None
    for attempt in range(4):
        try:
            response = client.get(API + path, params=params)
            if response.status_code == 429:
                time.sleep(min(30, float(response.headers.get("Retry-After") or 5)))
                continue
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            error = exc
            if isinstance(exc, httpx.ConnectError) and attempt:  # сети нет: ждать дольше незачем
                break
            time.sleep(0.6 * (attempt + 1))
    raise CatalogError(f"{path}: {error}")


def pick(value: Any, lang: str = "rus") -> str | None:
    """Текст на нужном языке либо английский запасной."""
    if isinstance(value, dict):
        return value.get(lang) or value.get("eng")
    return value if isinstance(value, str) else None


def plain(row: dict, key: str) -> Any:
    """Каталог местами оборачивает значение в {"game": …, "value": …}."""
    value = row.get(key)
    if isinstance(value, dict) and "value" in value and set(value) <= {"game", "value", "override"}:
        return value["value"]
    return value


def two(value: Any) -> dict[str, str] | None:
    """Пара ru/en для показа и поиска."""
    if not isinstance(value, dict) or not (value.get("eng") or value.get("rus")):
        return None
    ru, en = value.get("rus") or value.get("eng"), value.get("eng") or value.get("rus")
    return {"ru": ru, "en": en}


def squeeze(value: Any) -> Any:
    """Оставляет в таблицах только русский и английский текст, без остальных языков и повторов."""
    if isinstance(value, dict):
        if value and set(value) <= LOCALES:
            pair = two(value)
            if pair is None:
                return None
            return pair["ru"] if pair["ru"] == pair["en"] else pair
        return {key: squeeze(item) for key, item in value.items()}
    if isinstance(value, list):
        return [squeeze(item) for item in value]
    return value


LOCALES = {"eng", "chs", "cht", "fra", "deu", "spa", "por", "rus", "jpn", "kor", "tha", "vie", "ind", "tur", "ita"}


def facts(row: dict) -> dict[str, dict[str, str]]:
    """Строки «название → значение» со страницы предмета, по английскому названию."""
    out = {}
    for extra in row.get("extra") or []:
        label = (extra.get("label") or {}).get("eng")
        value = two(extra.get("value"))
        if label and value:
            out[label] = value
    return out


def icon_name(row: dict) -> str | None:
    icon = row.get("icon")
    return icon.removeprefix(CDN) if isinstance(icon, str) and icon.startswith(CDN) else None


def item_base(row: dict, tag_reader: Callable[[dict], dict]) -> dict:
    name = two(row.get("name")) or {"ru": row["slug"], "en": row["slug"]}
    item = {"id": row["id"], "kind": row["kind"], "slug": row["slug"], "ru": name["ru"], "en": name["en"]}
    if icon := icon_name(row):
        item["icon"] = icon
    if text := two(row.get("description")):
        item["desc"] = text["ru"]
    price = plain(row, "sellPrice")
    if isinstance(price, int | float):
        item["sell"] = price
    buy = plain(row, "buyPrice")
    if isinstance(buy, int | float):
        item["buy"] = buy
    counts = [group["key"] for group in row.get("countsAs") or [] if isinstance(group, dict) and group.get("key")]
    if row.get("classKey") and row["classKey"] not in counts:
        counts.append(row["classKey"])
    if counts:
        item["counts"] = counts
    if row.get("cookingGrade") is not None:
        item["cook_grade"] = row["cookingGrade"]
    if tags := sorted(tag_reader(row)):
        item["tags"] = tags
    return item


def source_list(row: dict) -> list[dict]:
    """Где взять предмет: магазин с ценой, награда, чертёж."""
    out = []
    for source in plain(row, "sources") or []:
        if isinstance(source, dict):
            entry = {"type": source.get("type"), "label": pick(source.get("label"))}
            if source.get("price") is not None:
                entry.update(price=source["price"], currency=pick(source.get("currency")))
            out.append(entry)
    return out


def critter(row: dict, item: dict) -> None:
    fact = facts(row)
    item["cat"] = {"fish": "fish", "bug": "bug"}.get(row.get("category"), "shore")
    item["rarity"] = plain(row, "rarity")
    item["habitat"] = row.get("habitat")
    rules = []
    for rule in row.get("spawn") or []:
        rules.append(
            {
                "biomes": [BIOMES.get(b["id"], b["id"]) for b in rule.get("biomes") or []],
                **{key: rule[key] for key in ("hours", "seasons", "weather") if rule.get(key)},
            }
        )
    item["spawn"] = rules
    if stars := fact.get("Sell price by stars"):
        item["stars"] = [int(n.replace(",", "")) for n in re.findall(r"★\s*([\d,]+)", stars["en"])]
    for source, key in (
        ("Shadow size", "shadow"),
        ("Exhibit", "exhibit"),
        ("Zone", "zone"),
        ("Habitat", "habitat_name"),
        ("Catch difficulty", "difficulty"),
        ("Distribution", "distribution"),
    ):
        if source in fact:
            item[key] = fact[source]["ru"]


def growable(row: dict, item: dict) -> None:
    fact = facts(row)
    if row.get("subCategory"):
        item["sub"] = row["subCategory"]
    if row.get("seasons"):
        item["seasons"] = row["seasons"]
    where = [BIOMES.get(place["id"], place["id"]) for place in row.get("locations") or [] if isinstance(place, dict)]
    if where:
        item["where"] = where
    for source, key in (
        ("How to get", "how"),
        ("Grows on", "grows_on"),
        ("Picked from", "picked_from"),
        ("Obtained from", "how"),
        ("Dropped by", "dropped_by"),
        ("Grown from", "grown_from"),
        ("Type", "type"),
        ("Galaxy", "galaxy"),
        ("Found as", "found_as"),
        ("How to grow", "how_to_grow"),
    ):
        if source in fact and key not in item:
            item[key] = fact[source]["ru"]


def furniture(row: dict, item: dict) -> None:
    fact = facts(row)
    item["cat"] = row.get("category")
    item["sub"] = row.get("subCategory")
    size = plain(row, "footprint") or plain(row, "size")
    if isinstance(size, dict):
        item["size"] = [size.get("w"), size.get("h")]
    if row.get("recipe"):
        item["recipe"] = row["recipe"]["id"]
    if sources := source_list(row):
        item["sources"] = sources
    if quality := fact.get("Quality"):
        item["rarity"] = QUALITY.get(quality["en"])


def clothing(row: dict, item: dict) -> None:
    item["cat"] = row.get("category")
    if sources := source_list(row):
        item["sources"] = sources


def recipe(row: dict, item: dict) -> None:
    fact = facts(row)
    item["makes"] = {"id": row["output"]["id"], "qty": row.get("outputQty") or 1} if row.get("output") else None
    materials = [{"id": m["item"]["id"], "qty": m["qty"]} for m in row.get("materials") or [] if m.get("item")]
    if materials:
        item["materials"] = materials
    if "Obtained from" in fact:
        item["how"] = fact["Obtained from"]["ru"]
    if quality := fact.get("Quality"):
        item["rarity"] = QUALITY.get(quality["en"])


READERS = {
    "critter": critter,
    "crop": growable,
    "forage": growable,
    "furniture": furniture,
    "clothing": clothing,
    "recipe": recipe,
}


def ref(cell: Any) -> str | None:
    """Идентификатор предмета из ячейки таблицы вида [{"ref": …, "name": …}]."""
    if isinstance(cell, list) and cell and isinstance(cell[0], dict):
        return cell[0].get("ref")
    return None


def names(cell: Any) -> dict[str, str] | None:
    if isinstance(cell, list) and cell and isinstance(cell[0], dict):
        return two(cell[0].get("name"))
    return two(cell)


def rows_of(table: dict, section: str) -> list[dict]:
    return next((s.get("rows") or [] for s in table.get("sections") or [] if s.get("id") == section), [])


def dishes(cooking: dict, details: dict[str, dict], items: dict[str, dict]) -> None:
    """Дополняет рецепты блюд типом, утварью, ценами и полными списками ингредиентов по слотам."""
    by_class: dict[str, list[str]] = {}
    for item in items.values():
        for key in item.get("counts") or ():
            by_class.setdefault(key, []).append(item["id"])
    effects: dict[str, list[dict]] = {}
    for row in rows_of(cooking, "dish-effects"):
        key = ref(row.get("dish"))
        if key:
            effects.setdefault(key, []).append(
                {
                    "eat": pick(row.get("effect")),
                    "eat_chance": row.get("chance"),
                    "gift": pick(row.get("gift")),
                    "gift_chance": row.get("gift_chance"),
                }
            )
    teachers = {ref(row.get("dish")): ref(row.get("neighbor")) for row in rows_of(cooking, "secret-recipes")}
    for row in rows_of(cooking, "dishes"):
        key = ref(row.get("dish"))
        if key not in items:
            continue
        type_name, group = two(row.get("type")), two(row.get("category"))
        dish = {
            "type": type_name["ru"] if type_name else None,
            "type_key": slug(type_name["en"]) if type_name else None,
            "group": group["ru"] if group else None,
            "group_key": slug(group["en"]) if group else None,
            "cookware": pick(row.get("cookware")),
            "cookware_key": slug(pick(row.get("cookware"), "eng") or ""),
            "chef": row.get("chef"),
            "strength": row.get("strength"),
            "low": row.get("priceLow"),
            "high": row.get("priceHigh"),
            "effects": effects.get(key, []),
            "slots": [],
        }
        if teachers.get(key):
            dish["teacher"] = teachers[key]
        for slot in ((details.get(key) or {}).get("dish") or {}).get("slots") or []:
            fits, expected, exact = [], 0, True
            for option in slot.get("options") or []:
                listed = [fit["id"] for fit in option.get("fits") or [] if fit.get("id") in items]
                expected += option.get("count") or len(listed)
                found = members(option, slot.get("grade"), by_class, items)
                # Полный список годится, только если сходится с числом, которое называет сам источник.
                if option.get("classKey") and len(found) == option.get("count") and set(listed) <= set(found):
                    fits += found
                elif slot.get("grade") and found and len(found) < (option.get("count") or 0):
                    # Источник посчитал всю группу без учёта сорта. Берём существ нужного сорта и отмечаем неточность.
                    fits, exact = fits + found, False
                else:
                    fits += listed
                    exact &= not option.get("partial") and len(listed) == (option.get("count") or len(listed))
            dish["slots"].append(
                {
                    "label": pick(slot.get("label")),
                    "label_en": pick(slot.get("label"), "eng"),
                    "qty": slot.get("qty"),
                    "grade": GRADES.get(slot.get("grade")),
                    "classes": [o["classKey"] for o in slot.get("options") or [] if o.get("classKey")],
                    "fits": list(dict.fromkeys(fits)),
                    "count": expected,
                    "exact": exact,
                }
            )
        items[key]["dish"] = dish


# «Рыба» и «Морепродукты» в карточке блюда объединяют несколько классов существ.
FAMILIES = {
    "Fish": ("freshwater-fish", "saltwater-fish", "freshwater-and-saltwater-fish"),
    "Seafood": ("seafood", "shellfish", "crab", "lobster", "sea-urchin", "shrimp"),
}


def members(option: dict, grade: str | None, by_class: dict[str, list[str]], items: dict[str, dict]) -> list[str]:
    family = FAMILIES.get((pick(option.get("name"), "eng") or "").strip().capitalize(), (option.get("classKey") or "",))
    found = list(dict.fromkeys(key for name in family for key in by_class.get(name, ())))
    if not grade:
        return found
    want = SLOT_GRADES.get(grade)
    return [
        key
        for key in found
        if want == (items[key].get("rarity") if items[key]["kind"] == "critter" else items[key].get("cook_grade"))
    ]


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def farm_table(grades: dict, items: dict[str, dict]) -> list[dict]:
    """Культуры: семена, стадии, урожаи, срок и предмет каждого сорта."""
    out = []
    sections = {s["id"]: s for s in grades.get("sections") or []}
    names_by_en = {}
    for item in items.values():
        names_by_en.setdefault(item["en"].casefold(), item["id"])
    for row in rows_of(grades, "crops"):
        label = names(row.get("crop")) or two(row.get("crop"))
        key = slug(label["en"])
        seed = names(row.get("seed"))
        crop = {
            "key": key,
            "ru": label["ru"],
            "en": label["en"],
            "seed": {**seed, "id": names_by_en.get(seed["en"].casefold())} if seed else None,
            "seed_price": row.get("seed_price"),
            "seed_limit": row.get("limit"),
            "stages": row.get("stages"),
            "harvests": row.get("harvests"),
            "days": row.get("days_to_harvest"),
            "grades": [],
        }
        for grade in (sections.get(key) or {}).get("rows") or []:
            english = pick(grade.get("grade"), "eng") or ""
            item_id = ref(grade.get("item"))
            kind = slug(english)
            base = kind if kind in CROP_GRADES else "radiant"
            crop["grades"].append(
                {
                    "grade": base,
                    "name": pick(grade.get("grade")),
                    "item": item_id,
                    "sell": grade.get("sell"),
                    "market": [grade.get("market_low"), grade.get("market_high")]
                    if grade.get("market_low") is not None
                    else None,
                }
            )
            if item_id in items:
                items[item_id]["crop"] = {"key": key, "grade": base}
        out.append(crop)
    return out


def flower_table(breeding: dict, items: dict[str, dict]) -> dict:
    names_by_en = {}
    for item in items.values():
        names_by_en.setdefault(item["en"].casefold(), item["id"])
    colours, pairs = [], []
    for row in rows_of(breeding, "colours"):
        key = ref(row.get("colour"))
        species, tier = two(row.get("species")), two(row.get("tier"))
        seed = names(row.get("seed"))
        colours.append(
            {
                "id": key,
                "species": slug(species["en"]),
                "species_ru": species["ru"],
                "species_en": species["en"],
                "tier": GRADES.get((tier or {}).get("en", "").casefold()),
                "tier_ru": (tier or {}).get("ru"),
                "seed": {**seed, "id": names_by_en.get(seed["en"].casefold())} if seed else None,
                "obtained": pick(row.get("obtained")),
                "obtained_en": pick(row.get("obtained"), "eng"),
            }
        )
        if key in items:
            items[key]["flower"] = {"species": slug(species["en"]), "tier": colours[-1]["tier"]}
    for row in rows_of(breeding, "pairs"):
        pairs.append(
            {
                "result": ref(row.get("result")),
                "a": ref(row.get("parentA")),
                "b": ref(row.get("parentB")),
                "species": slug(pick(row.get("species"), "eng")),
            }
        )
    return {"colours": colours, "pairs": pairs}


def neighbor(row: dict) -> dict:
    fact = facts(row)
    name = two(row["name"])
    out = {
        "id": row["id"],
        "slug": row["slug"],
        "ru": name["ru"],
        "en": name["en"],
        "role": row.get("role"),
        "icon": icon_name(row),
        "galaxy": plain(row, "galaxy") if isinstance(plain(row, "galaxy"), str) else None,
        "birthday": plain(row, "birthday"),
        "pronouns": plain(row, "pronouns"),
        "loved": [g["id"] for g in plain(row, "lovedGifts") or []],
        "liked": [g["id"] for g in plain(row, "likedGifts") or []],
        "disliked": [g["id"] for g in plain(row, "dislikedGifts") or []],
        "liked_tags": plain(row, "likedTags") or [],
        "disliked_tags": plain(row, "dislikedTags") or [],
        "unlock": pick(plain(row, "unlock")),
        "about": pick(row.get("description")),
    }
    out["facts"] = {label: value["ru"] for label, value in fact.items()}
    return out


def islet(row: dict) -> dict:
    name = two(row["name"])
    return {
        "id": row["id"],
        "slug": row["slug"],
        "ru": name["ru"],
        "en": name["en"],
        "galaxy": row.get("galaxy"),
        "zone": (row.get("zone") or {}).get("section"),
        "type": row.get("type"),
        "unlock": pick(plain(row, "unlock")),
        "tiers": pick(row.get("tiers")),
        "creatures": [c["id"] for c in row.get("creatures") or []],
        "specialties": [c["id"] for c in row.get("specialties") or []],
    }


def build(progress: Callable[[str, float], None] = lambda _text, _part: None) -> dict:
    """Скачивает всё нужное и возвращает готовый снимок. Ничего не пишет на диск."""
    from petit_mcp.gift_finder import item_tags

    with _client() as client:
        progress("Скачиваю каталог предметов", 0.05)
        export = _get(client, "/export")
        if not isinstance(export, dict) or not {"neighbor", "critter", "recipe", "forage"} <= export.keys():
            raise CatalogError("Каталог изменил формат выгрузки.")
        progress("Скачиваю таблицы", 0.35)
        with futures.ThreadPoolExecutor(6) as pool:
            tables = dict(
                zip(TABLES, pool.map(lambda key: _get(client, f"/datasets/{key}", langs="rus,eng"), TABLES), strict=True)
            )
            tag_rows = _get(client, "/tags")
            index = _get(client, "/datasets")
            progress("Скачиваю рецепты блюд", 0.55)
            wanted = [(ref(row["dish"]), row) for row in rows_of(tables["cooking"], "dishes")]
            slugs = {row["id"]: row["slug"] for row in export["recipe"]}
            known = [key for key, _ in wanted if key in slugs]
            details = dict(
                zip(known, pool.map(lambda key: _get(client, f"/recipe/{slugs[key]}", langs="rus,eng"), known), strict=True)
            )
    progress("Собираю снимок", 0.9)
    items: dict[str, dict] = {}
    for kind in ("critter", "crop", "forage", "furniture", "clothing", "recipe", "item", "currency"):
        for row in export[kind]:
            item = item_base(row, item_tags)
            if reader := READERS.get(kind):
                reader(row, item)
            elif kind == "item":
                item["cat"] = row.get("category")
                fact = facts(row)
                if "Obtained from" in fact:
                    item["how"] = fact["Obtained from"]["ru"]
            items[item["id"]] = item
    classes = {}
    for kind in ("crop", "forage", "item"):
        for row in export[kind]:
            for group in row.get("countsAs") or []:
                if group.get("key") and (label := two(group.get("name"))):
                    classes.setdefault(group["key"], label)
    dishes(tables["cooking"], details, items)
    islets = [islet(row) for row in export["islet"]]
    for place in islets:
        for creature in place["creatures"]:
            if creature in items:
                items[creature].setdefault("islets", []).append(place["id"])
    snapshot = {
        "meta": {
            "schema": SCHEMA,
            "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "source": SITE,
            "credit": "Miracle Parade (miracleparade.com)",
            "cdn": CDN,
            "tables": {row["key"]: row["updatedAt"][:10] for row in index if row["key"] in TABLES},
            "counts": {},
        },
        "items": items,
        "classes": classes,
        "tags": {row["id"]: two(row["name"]) for row in tag_rows if two(row.get("name"))},
        "neighbors": [neighbor(row) for row in export["neighbor"]],
        "islets": islets,
        "farm": farm_table(tables["crop-grades"], items),
        "flowers": flower_table(tables["flower-breeding"], items),
        "tables": {
            key: {
                "title": squeeze(value.get("title")),
                "intro": squeeze(value.get("intro")),
                "sections": [
                    {"id": s.get("id"), "title": squeeze(s.get("title")), "rows": squeeze(s.get("rows"))}
                    for s in value.get("sections") or []
                ],
            }
            if value.get("sections")
            else squeeze(value)
            for key, value in tables.items()
        },
        "guides": [
            {"slug": row["slug"], "ru": pick(row["name"]), "about": pick(row.get("description"))} for row in export["guide"]
        ],
    }
    snapshot["meta"]["counts"] = {
        "items": len(items),
        "dishes": sum("dish" in i for i in items.values()),
        "neighbors": sum(n["role"] == "neighbor" for n in snapshot["neighbors"]),
        "flowers": len(snapshot["flowers"]["colours"]),
        "islets": len(islets),
    }
    check(snapshot)
    progress("Готово", 1.0)
    return snapshot


def check(snapshot: dict) -> None:
    """Не даёт заменить рабочий снимок обрезанным ответом."""
    counts = snapshot["meta"]["counts"]
    minimum = {"items": 2000, "dishes": 100, "neighbors": 8, "flowers": 60, "islets": 20}
    short = [f"{key}: {counts.get(key, 0)}" for key, least in minimum.items() if counts.get(key, 0) < least]
    if short or len(snapshot["farm"]) < 10:
        raise CatalogError("Источник прислал неполные данные (" + ", ".join(short or ["культуры"]) + ").")


def dumps(snapshot: dict) -> bytes:
    return json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
