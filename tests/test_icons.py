"""Картинки предметов: сеть бывает плохой, бывает никакой."""

from __future__ import annotations

import httpx
import pytest

from petitka import icons
from petitka.icons import IconCache

NAMES = [f"{n}_Item.webp" for n in range(200)]


@pytest.fixture
def cache(tmp_path):
    """Справочник с управляемой сетью: answers решает, что вернуть на очередной запрос."""
    cache = IconCache(tmp_path / "icons", cdn="https://cdn.example/")
    cache.asked = []
    cache.offline = lambda _n: False

    def answer(request: httpx.Request) -> httpx.Response:
        cache.asked.append(request.url.path)
        if cache.offline(len(cache.asked)):
            raise httpx.ConnectError("нет сети", request=request)
        return httpx.Response(200, headers={"content-type": "image/webp"}, content=b"picture")

    cache._client = httpx.Client(transport=httpx.MockTransport(answer))
    return cache


def test_without_network_only_the_first_picture_waits(cache, monkeypatch) -> None:
    cache.offline = lambda _n: True
    assert [cache.get(name) for name in NAMES[:30]] == [None] * 30
    assert len(cache.asked) == 1

    cache.offline = lambda _n: False
    now = icons.time.monotonic()
    monkeypatch.setattr(icons.time, "monotonic", lambda: now + icons.QUIET + 1)
    assert cache.get(NAMES[0]).read_bytes() == b"picture"


def test_full_download_survives_a_short_break(cache) -> None:
    cache.offline = lambda n: 50 <= n < 55
    first = cache.warm(NAMES)
    assert first == {"wanted": 200, "saved": 195, "failed": 5}
    assert cache.warm(NAMES) == {"wanted": 5, "saved": 5, "failed": 0}


def test_full_download_gives_up_without_network(cache) -> None:
    cache.offline = lambda _n: True
    assert cache.warm(NAMES) == {"wanted": 200, "saved": 0, "failed": 200}
    assert len(cache.asked) < 40


def test_picture_absent_on_the_site_does_not_keep_the_download_unfinished(tmp_path) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        found = not request.url.path.endswith(NAMES[3])
        return httpx.Response(200 if found else 404, headers={"content-type": "image/webp"}, content=b"picture")

    cache = IconCache(tmp_path / "icons", cdn="https://cdn.example/")
    cache._client = httpx.Client(transport=httpx.MockTransport(answer))
    assert cache.warm(NAMES[:5])["failed"] == 0
    again = IconCache(tmp_path / "icons")
    assert again.missing(NAMES[:5]) == []
    again.forget_absent()
    assert again.missing(NAMES[:5]) == [NAMES[3]]
