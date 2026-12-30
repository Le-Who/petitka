"""Общий счёт запасов на один расчёт.

Все планировщики берут предметы из одного объекта `Stock`. Что забрал один, другой уже не увидит, поэтому один
экземпляр нельзя пообещать двум соседям, блюду и рынку сразу.
"""

from __future__ import annotations

import heapq
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Claim:
    item: str
    qty: int
    module: str
    why: str


@dataclass
class Cover:
    """Чем закрыты слоты рецепта и чего не хватает."""

    items: Counter = field(default_factory=Counter)
    slots: list[dict] = field(default_factory=list)
    cost: float = 0

    @property
    def missing(self) -> int:
        return sum(slot["missing"] for slot in self.slots)

    @property
    def ok(self) -> bool:
        return bool(self.slots) and self.missing == 0


def allocate(slots: list[dict], counts: dict[str, int], price: Callable[[str], float]) -> Cover:
    """Закрывает как можно больше слотов, а среди таких вариантов выбирает самый дешёвый.

    Слот: {"label", "qty", "fits": [id]}. Это поток минимальной стоимости: предмет, занятый в одном слоте,
    перейдёт в другой, если так закроется больше.
    """
    edges: list[list] = []  # [куда, остаток, цена]
    graph: dict[object, list[int]] = defaultdict(list)

    def connect(left: object, right: object, amount: int, cost: float) -> int:
        graph[left].append(len(edges))
        edges.append([right, amount, cost])
        graph[right].append(len(edges))
        edges.append([left, 0, -cost])
        return len(edges) - 2

    used: dict[str, None] = {}
    links: list[tuple[int, str, int]] = []
    for index, slot in enumerate(slots):
        connect(("slot", index), "end", slot["qty"], 0)
        for item in dict.fromkeys(slot["fits"]):
            if counts.get(item, 0) > 0:
                used[item] = None
                links.append((index, item, connect(item, ("slot", index), slot["qty"], 0)))
    for item in used:
        connect("start", item, counts[item], max(0.0, price(item)))

    potential: dict[object, float] = defaultdict(float)
    total = 0.0
    while True:
        distance, via, queue, order = {"start": 0.0}, {}, [(0.0, 0, "start")], 1
        while queue:
            far, _, node = heapq.heappop(queue)
            if far > distance[node]:
                continue
            for number in graph[node]:
                target, left, cost = edges[number]
                step = far + cost + potential[node] - potential[target]
                if left > 0 and step < distance.get(target, float("inf")) - 1e-9:
                    distance[target], via[target] = step, number
                    heapq.heappush(queue, (step, order, target))
                    order += 1
        if "end" not in distance:
            break
        for node, far in distance.items():
            potential[node] += far
        path, node = [], "end"
        while node != "start":
            path.append(via[node])
            node = edges[via[node] ^ 1][0]
        amount = min(edges[number][1] for number in path)
        for number in path:
            edges[number][1] -= amount
            edges[number ^ 1][1] += amount
            total += amount * edges[number][2]

    cover = Cover(cost=total)
    for index, slot in enumerate(slots):
        taken = Counter({item: edges[number ^ 1][1] for where, item, number in links
                         if where == index and edges[number ^ 1][1] > 0})
        cover.items.update(taken)
        cover.slots.append({**slot, "use": dict(taken), "missing": slot["qty"] - sum(taken.values())})
    return cover


class Stock:
    """Известные количества минус неприкосновенный запас минус уже обещанное."""

    def __init__(self, counts: dict[str, int], keeps: dict[str, int | None], price: Callable[[str], float]):
        self.counts, self.keeps, self.price = dict(counts), dict(keeps), price
        self.claims: list[Claim] = []
        self._taken: Counter = Counter()

    def have(self, item: str) -> int | None:
        """None — количество неизвестно, это не ноль."""
        return self.counts.get(item)

    def keep(self, item: str) -> int:
        """Сколько игрок запретил тратить. None в настройке означает «не тратить совсем»."""
        if item not in self.keeps:
            return 0
        limit = self.keeps[item]
        return self.counts.get(item, 0) if limit is None else limit

    def free(self, item: str) -> int:
        return max(0, self.counts.get(item, 0) - self.keep(item) - self._taken[item])

    def free_counts(self) -> dict[str, int]:
        return {item: left for item in self.counts if (left := self.free(item)) > 0}

    def claim(self, item: str, qty: int, module: str, why: str) -> int:
        """Резервирует не больше свободного и возвращает, сколько удалось."""
        amount = min(qty, self.free(item))
        if amount > 0:
            self._taken[item] += amount
            self.claims.append(Claim(item, amount, module, why))
        return amount

    def cover(self, slots: list[dict], crafts: int = 1) -> Cover:
        """Примеряет рецепт к свободным запасам. Ничего не резервирует."""
        wanted = {fit for slot in slots for fit in slot["fits"]}
        counts = {item: left for item in wanted if (left := self.free(item)) > 0}
        return allocate([{**slot, "qty": slot["qty"] * crafts} for slot in slots], counts, self.price)

    def take(self, cover: Cover, module: str, why: str) -> None:
        for item, qty in cover.items.items():
            self.claim(item, qty, module, why)

    def largest(self, slots: list[dict], limit: int = 99) -> int:
        """Сколько порций получится из свободных запасов."""
        low, high = 0, limit
        while low < high:
            middle = (low + high + 1) // 2
            if self.cover(slots, middle).ok:
                low = middle
            else:
                high = middle - 1
        return low

    def reserved(self, items: Iterable[str] | None = None) -> dict[str, list[dict]]:
        """Кому и зачем обещаны предметы. Нужен экранам для пояснений."""
        wanted, out = set(items) if items is not None else None, defaultdict(list)
        for claim in self.claims:
            if wanted is None or claim.item in wanted:
                out[claim.item].append({"qty": claim.qty, "module": claim.module, "why": claim.why})
        return dict(out)
