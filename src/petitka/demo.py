"""Пример планеты: вымышленные данные, чтобы посмотреть приложение до первого импорта."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .app import App

RESIDENTS = {"neighbor.1010": 5, "neighbor.12": 4, "neighbor.1009": 3, "neighbor.1018": 6, "neighbor.1013": 3}
STOCK = {
    "Яблоко": 3,
    "Слива": 4,
    "Манго": 2,
    "Авокадо": 1,
    "Помидор": 9,
    "Удивительный помидор": 2,
    "Рис": 14,
    "Пшеница": 18,
    "Картофель": 6,
    "Морковь": 5,
    "Капуста": 7,
    "Клубника": 11,
    "Кукуруза": 4,
    "Острый перчик": 3,
    "Сказочный помидор": 1,
    "Наливная клубника": 2,
    "Бамбук": 8,
    "Побег бамбука": 3,
    "Дикая трава": 2,
    "Щепка": 26,
    "Древесина гинкго": 9,
    "Кварц": 4,
    "Железная жеода": 5,
    "Белый амур": 3,
    "Тиляпия": 2,
    "Лосось": 1,
    "Мангровый краб": 2,
    "Тигровая креветка": 3,
    "Морской ёж": 1,
    "Томатный суп с рыбой": 1,
    "Фруктовый пончик": 1,
    "Облачное печенье": 0,
    "Семена пшеницы": 20,
    "Семена помидоров": 12,
    "Семена дыни": 6,
    "Удобрение «Крупноплод»": 5,
    "Удобрение «Суперкачество»": 3,
    "Жук кабуто": 1,
    "Белая лилия": 4,
    "Жёлтая лилия": 3,
    "Солнечная лилия": 1,
}
STALE = ("Морковь", "Капуста", "Кварц")
DOUBTFUL = ("Мангровый краб",)


def fill(app: App) -> None:
    store, catalog = app.store, app.catalog
    now = app.clock().now
    with store.change("Пример планеты", "demo") as change:
        change.put("settings", "app", {"onboarded": True, "server": "europe", "chef_level": 4, "farm_level": 5, "boat_level": 4})
        for key, bond in RESIDENTS.items():
            change.put("neighbor", key, {"home": True, "bond": bond, "memo": bond == 4})
        change.put("neighbor", "neighbor.1011", {"home": False, "bond": 2, "memo": False})
        for name, qty in STOCK.items():
            if key := catalog.by_name(name):
                hours = 100 if name in STALE else 5
                change.put(
                    "stock",
                    key,
                    {"qty": qty},
                    observed_at=(now - timedelta(hours=hours)).isoformat(timespec="seconds"),
                    confidence=0.6 if name in DOUBTFUL else 1.0,
                )
        for name, qty in {"Сказочный помидор": None, "Солнечная лилия": 1}.items():
            change.put("keep", catalog.by_name(name), {"qty": qty})
        for index, name in enumerate(("Томатный суп с рыбой", "Бамбуково-яблочная гранита")):
            change.put("goal", f"demo{index}", {"type": "dish", "id": catalog.by_name(name), "qty": 2 - index})
        for module in app.modules.values():
            if seed := getattr(module, "demo", None):
                seed(app, change)
