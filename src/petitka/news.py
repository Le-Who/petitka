"""Что происходит в игре сейчас: таймеры, промокоды и события из справочника."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from .clock import GameClock

if TYPE_CHECKING:
    from .app import App
    from .catalog import Catalog

CODE = re.compile(r"[A-Za-z0-9_-]{1,64}")

# В источнике события названы только по-английски. Это наш перевод; новое событие покажется под своим именем.
EVENT_NAMES = {
    "a-letter-to-planet-tenders": "Письмо хранителям планет: награды за предрегистрацию",
    "seven-cups-of-tea": "Семь чашек чая под ветвями: награды за 7 дней входа",
    "planet-growth-rewards": "Награды за рост планеты",
    "season-of-snowfall-creation-event": "Снежный сезон: творческий конкурс",
    "season-of-snowfall": "Снежный сезон",
    "snowfall-starsea-neighbors": "Снежный сезон: три временных соседа в Звёздном море",
    "snowfall-story": "Снежный сезон: сюжетная глава",
    "snowfall-daily-footprints": "Снежный сезон: ежедневные следы и памятные вещи соседей",
    "starry-surprise-day": "День звёздных сюрпризов",
    "new-year-fireworks": "Новогодний фейерверк",
    "cozy-winter-check-ins": "Зимние награды за вход",
    "spring-revel-woolsome-reunion": "Весенний праздник",
    "gravity-day": "День притяжения",
    "starsea-call-wildbloom": "Зов Звёздного моря: наряды Wildbloom",
    "starsea-call-everbliss": "Зов Звёздного моря: наряды Everbliss и Everjoy",
    "starsea-call-everfortune": "Зов Звёздного моря: мебель Everfortune",
}


def _moment(text: str, clock: GameClock) -> datetime:
    """Время из таблицы. Дата без часов означает конец игровых суток на сервере игрока."""
    if len(text) == 10:
        return datetime.fromisoformat(text).replace(hour=6, tzinfo=clock.zone) + timedelta(days=1)
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=clock.zone)


def _reward(value: dict | str | None, catalog: Catalog) -> str:
    """«Dough ×50» → «Монетка ×50»: русские имена берутся из справочника."""
    text = value.get("ru") if isinstance(value, dict) else value
    parts = []
    for part in (text or "").split(", "):
        name, sign, qty = part.partition(" ×")
        key = catalog.by_name(name) or catalog.by_name(re.sub(r"s$", "", name))
        parts.append((catalog.name(key) if key else name) + sign + qty)
    return ", ".join(parts)


def codes(app: App) -> list[dict]:
    """Доступные промокоды с личными отметками игрока."""
    clock, rows = app.clock(), []
    for row in app.catalog.table("redeem-codes", "codes"):
        until = _moment(row["until"], clock) if row.get("until") else None
        if until and until <= clock.now or "expired" in (row.get("status") or "").casefold():
            continue
        marks = app.store.data("code", row["code"])
        rows.append(
            {
                "code": row["code"],
                "reward": _reward(row.get("reward"), app.catalog),
                "until": until and until.isoformat(),
                "last": row["until"][:10] if until else None,
                "checked": row.get("verified") or row.get("checked"),
                "sure": bool(row.get("verified")),
                "used": bool(marks.get("used")),
                "copied": bool(marks.get("copied")),
            }
        )
    return sorted(rows, key=lambda row: (row["used"], not row["sure"], row["until"] or "9"))


def events(app: App) -> list[dict]:
    from .modules.today import facts  # раздел «Сегодня» сам берёт отсюда таймеры

    snow_ends = facts()["facts"]["time.snow-season"]["value"]["end"]  # у событий сезона в таблице только дата, а час известен
    clock, rows = app.clock(), []
    for row in app.catalog.table("events", "events"):
        start = _moment(row["start"], clock) - timedelta(days=len(row["start"]) == 10)
        end = _moment(snow_ends if row["end"] == snow_ends[:10] else row["end"], clock) if row.get("end") else None
        if (end and end <= clock.now) or start > clock.now + timedelta(days=14):
            continue
        rows.append(
            {
                "id": row["id"],
                "name": EVENT_NAMES.get(row["id"], row["name"]),
                "started": start <= clock.now,
                "start": start.astimezone(UTC).isoformat(),
                "until": end and end.astimezone(UTC).isoformat(),
                "last": row["end"][:10] if end else None,
                "url": row.get("href"),
            }
        )
    return sorted(rows, key=lambda row: (not row["started"], row["until"] or "9"))


def timers(clock: GameClock) -> list[dict]:
    switch = clock.day_start + timedelta(hours=12) if clock.is_day else clock.next_reset
    return [
        {
            "icon": "moon" if clock.is_day else "sun",
            "at": switch.isoformat(),
            "title": "Выйдут ночные обитатели" if clock.is_day else "Выйдут дневные обитатели",
        },
        {"icon": "storefront", "at": clock.next_market.isoformat(), "title": "Сменятся цены рынка"},
    ]
