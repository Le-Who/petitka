"""Общий счёт запасов: один экземпляр не обещают дважды."""

import random
from itertools import product

from petitka.stock import Stock, allocate

PRICE = {"apple": 10, "plum": 4, "melon": 300}.get


def stock(counts, keeps=None):
    return Stock(counts, keeps or {}, lambda item: PRICE(item, 1))


def test_claimed_item_is_not_offered_again():
    bag = stock({"apple": 2})
    assert bag.claim("apple", 2, "neighbors", "подарок Юньго") == 2
    assert bag.claim("apple", 1, "kitchen", "гранита") == 0
    assert not bag.cover([{"label": "Фрукт", "qty": 1, "fits": ["apple"]}]).ok


def test_protected_part_is_never_offered():
    assert stock({"apple": 5}, {"apple": 3}).free("apple") == 2
    assert stock({"apple": 5}, {"apple": None}).free("apple") == 0


def test_unknown_count_is_not_zero():
    bag = stock({"plum": 0})
    assert bag.have("apple") is None
    assert bag.have("plum") == 0


def test_flexible_slot_leaves_the_only_fitting_item_to_the_strict_one():
    cover = stock({"apple": 1, "plum": 1}).cover(
        [{"label": "Фрукт", "qty": 1, "fits": ["plum", "apple"]}, {"label": "Слива", "qty": 1, "fits": ["plum"]}]
    )
    assert cover.ok
    assert cover.slots[1]["use"] == {"plum": 1}


def test_cheapest_ingredients_are_used_first():
    cover = stock({"melon": 3, "plum": 3, "apple": 3}).cover([{"label": "Фрукт", "qty": 2, "fits": ["melon", "apple", "plum"]}])
    assert dict(cover.items) == {"plum": 2}


def test_allocation_matches_exhaustive_search():
    rng = random.Random(7)
    for _ in range(300):
        names = ["a", "b", "c", "d"][: rng.randint(2, 4)]
        counts = {name: rng.randint(0, 3) for name in names}
        price = {name: rng.randint(1, 9) for name in names}
        slots = [
            {"label": str(i), "qty": 1, "fits": rng.sample(names, rng.randint(1, len(names)))} for i in range(rng.randint(1, 4))
        ]
        best = None
        for choice in product(*[[*slot["fits"], None] for slot in slots]):
            used = [item for item in choice if item]
            if any(used.count(name) > counts[name] for name in names):
                continue
            score = (-len(used), sum(price[item] for item in used))
            best = min(best, score) if best else score
        cover = allocate(slots, counts, price.__getitem__)
        assert (-sum(cover.items.values()), cover.cost) == best


def test_largest_batch():
    assert stock({"apple": 5, "plum": 2}).largest([{"label": "Фрукт", "qty": 2, "fits": ["apple", "plum"]}]) == 3
