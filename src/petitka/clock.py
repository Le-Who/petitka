"""Игровое время: сутки меняются в 06:00 по времени сервера, а не по часам компьютера.

Источник: https://miracleparade.com/guides/daily-reset-time (проверено 30.12.2026).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone

SERVERS = {"europe": ("Европа", 1), "america": ("Америка", -5), "asia": ("Азия", 8), "tw_hk_mo": ("TW, HK, MO", 8)}
RESET_HOUR = 6
MARKET_HOURS = (12, 20)
SEASONS = {"spring": "Весна", "summer": "Лето", "autumn": "Осень", "winter": "Зима"}


@dataclass(frozen=True)
class GameClock:
    server: str
    now: datetime  # UTC
    seasons: tuple[dict, ...] = ()

    @property
    def zone(self) -> timezone:
        return timezone(timedelta(hours=SERVERS[self.server][1]))

    @property
    def local(self) -> datetime:
        return self.now.astimezone(self.zone)

    @property
    def game_day(self) -> date:
        """Дата игровых суток: до 06:00 ещё идёт вчерашний день."""
        return (self.local - timedelta(hours=RESET_HOUR)).date()

    @property
    def day_start(self) -> datetime:
        return datetime.combine(self.game_day, time(RESET_HOUR), self.zone).astimezone(UTC)

    @property
    def next_reset(self) -> datetime:
        return self.day_start + timedelta(days=1)

    @property
    def next_market(self) -> datetime:
        """Ближайшее обновление цен Дневного рынка (12:00 и 20:00 сервера)."""
        today = self.local.date()
        moments = [
            datetime.combine(today + timedelta(days=shift), time(hour), self.zone) for shift in (0, 1) for hour in MARKET_HOURS
        ]
        return next(m for m in moments if m > self.local).astimezone(UTC)

    @property
    def hour(self) -> int:
        return self.local.hour

    @property
    def is_day(self) -> bool:
        """Дневные существа доступны с 06:00 до 18:00."""
        return 6 <= self.hour < 18

    @property
    def week(self) -> str:
        """Неделя для счёта совместных ужинов. День сброса в источниках не подтверждён, поэтому берём понедельник."""
        year, week, _ = self.game_day.isocalendar()
        return f"{year}-W{week:02d}"

    @property
    def _season(self) -> dict:
        wall = self.local.replace(tzinfo=None, microsecond=0)  # календарь записан с точностью до секунды
        return next(
            (row for row in self.seasons if datetime.fromisoformat(row["start"]) <= wall <= datetime.fromisoformat(row["end"])),
            {},
        )

    @property
    def season(self) -> str | None:
        name = self._season.get("season", "").casefold()
        return "autumn" if name == "fall" else name or None

    @property
    def season_ends(self) -> str | None:
        return self._season.get("end")

    def view(self) -> dict:
        return {
            "server": self.server,
            "server_name": SERVERS[self.server][0],
            "local": self.local.isoformat(timespec="minutes"),
            "game_day": self.game_day.isoformat(),
            "next_reset": self.next_reset.isoformat(),
            "next_market": self.next_market.isoformat(),
            "hour": self.hour,
            "is_day": self.is_day,
            "season": self.season,
            "season_name": SEASONS.get(self.season or ""),
            "season_ends": self.season_ends,
        }
