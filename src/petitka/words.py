"""Русские числительные для текстов, которые видит игрок."""

from __future__ import annotations


def count(n: int, one: str, few: str, many: str) -> str:
    """«1 вид», «3 вида», «12 видов»."""
    tail = abs(n) % 100
    word = many if 10 < tail < 20 else one if tail % 10 == 1 else few if 1 < tail % 10 < 5 else many
    return f"{n} {word}"


def price(n: int, currency: str | None) -> str:
    """Валюта из справочника стоит в именительном падеже, а рядом с числом нужен другой."""
    if currency == "Монетка":
        return count(n, "монетка", "монетки", "монеток")
    if currency == "Веха":
        return count(n, "веха", "вехи", "вех")
    return f"{n} × «{currency}»" if currency else str(n)
