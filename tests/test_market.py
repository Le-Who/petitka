"""Цены, сроки и коды с открытых досок. Без сети и изменений в сумке."""

import json
from datetime import timedelta

import httpx
import pytest

from petitka.web import UserError

FROM = "2026-12-30T10:59:00+00:00"
TO = "2026-12-30T19:00:00+00:00"
CODE = "EUR-BCDE2346"


def offer(price, code=CODE, until=TO):
    return {"starCode": code, "price": price, "savedAt": FROM, "until": until, "name": "Орешек"}


def board():
    return {
        "server": "europe",
        "now": FROM,
        "cropsUntil": TO,
        "shopUntil": TO,
        "planets": 6,
        "shopPlanets": 3,
        "crops": [
            {
                "id": "rice",
                "entity": {"id": "crop.1"},
                "name": {"rus": "Рис", "eng": "Rice"},
                "wanted": True,
                "min": 6,
                "max": 24,
                "planets": 4,
                "best": 19,
                "offers": [offer(19)],
            }
        ],
        "shop": [
            {
                "id": "furniture.2198",
                "name": {"eng": "Stone Garden Basic Wall"},
                "kind": "furniture",
                "price": 100,
                "best": 93,
                "planets": 3,
                "offers": [],
            }
        ],
    }


@pytest.fixture
def api(app, monkeypatch):
    replies = []
    requests = []

    def send(self, request, **kwargs):
        requests.append(request)
        if not replies:
            raise httpx.ReadTimeout("offline")
        val = replies.pop(0)
        return httpx.Response(200, request=request, content=val if isinstance(val, str) else json.dumps(val))

    monkeypatch.setattr(httpx.Client, "send", send)

    def call(section, **args):
        path = "/offers" if "item" in args else "/board"
        return app.handler("market", "POST", path)(app, {"server": "europe", "section": section, **args})

    return replies, requests, call


def test_board_is_shared_by_the_windows_and_never_changes_local_prices(app, api):
    replies, requests, call = api
    before = app.store.version
    replies.append(board())
    shop = call("shop")
    crop = call("crops")["rows"][0]
    assert len(requests) == 1
    assert requests[0].url.params["shopLimit"] == "2000"
    assert shop["rows"][0]["price"] == 93
    assert "Сад камней" in shop["rows"][0]["item"]["ru"]
    assert crop["id"] == "rice" and crop["code"] == CODE and crop["price"] == 19
    assert app.store.version == before


def test_offers_rank_filter_and_paginate(api):
    replies, requests, call = api
    replies.append(
        {
            "server": "europe",
            "item": "furniture.2198",
            "now": FROM,
            "listed": 45,
            "complete": True,
            "next": 24,
            "offers": [
                offer(130),
                offer(92, "EUR-4HK6G8FW"),
                offer(30, until=FROM),
                offer(8, "USA-4HK6G8FV"),
                offer(42, "EUR-4HK6G8FA", "not-a-date"),
                None,
                offer(2, "wrong"),
                offer(-3),
                offer(None),
                offer(100),
            ],
        }
    )
    result = call("shop", item="furniture.2198", offset=12)
    assert [(row["price"], row["code"]) for row in result["offers"]] == [(92, "EUR-4HK6G8FW"), (100, CODE)]
    assert result["offers"][0]["name"] == "Орешек" and result["next"] == 24
    assert requests[0].url.params["offset"] == "12"
    replies.append(
        {
            "server": "europe",
            "item": "rice",
            "now": FROM,
            "next": None,
            "listed": 2,
            "complete": True,
            "offers": [offer(9), offer(19, "EUR-4HK6G8FW")],
        }
    )
    assert [row["price"] for row in call("crops", item="rice")["offers"]] == [19, 9]


def test_oversized_snapshot_does_not_replace_good_data(api, app, monkeypatch):
    from petitka.modules import market

    replies, _, call = api
    replies.extend([board(), board()])
    original = call("shop")
    monkeypatch.setattr(market, "FEED_LIMIT", 40)
    now = app.clock().now
    app._now = lambda: now + timedelta(minutes=3)
    assert call("shop") == original | {"stale": True}


def test_taiwan_server_maps_to_the_public_board(api):
    replies, requests, call = api
    replies.append(board() | {"server": "tw"})
    assert call("shop", server="tw_hk_mo")["server"] == "tw_hk_mo"
    assert requests[0].url.params["server"] == "tw"


def test_trading_racks_never_invent_individual_prices(app, api):
    replies, _, call = api
    items = [
        {"id": 30031, "name": "Tree Sap", "price": 10, "n": 9, "codes": [CODE, CODE, "USA-BCDE2346"]},
        {"id": 30032, "name": "Unlisted", "price": 0, "n": 0},
    ]
    data = {"eu": {"items": items, "racks": 52, "checked": int(app.clock().now.timestamp())}}
    replies.append("window.RACKS=" + json.dumps(data) + ";\n")
    result = call("racks")
    assert len(result["rows"]) == 1
    row = result["rows"][0]
    assert row["price"] == 10 and row["planets"] == 9 and row["item"]["ru"] == "Смола"
    assert row["codes"] == [CODE]


@pytest.mark.parametrize("reply", ["window.RACKS={};alert(1)", "<html>oops</html>", "window.RACKS=null;"])
def test_wrong_feed_reports_a_useful_error(api, reply):
    replies, _, call = api
    replies.append(reply)
    with pytest.raises(UserError):
        call("racks")


def test_expired_prices_are_not_shown_even_if_offline(app, api):
    replies, _, call = api
    replies.append(board())
    call("crops")
    now = app.clock().now
    app._now = lambda: now + timedelta(minutes=3)
    stale = call("crops")
    assert stale["stale"] and stale["rows"][0]["price"] == 19
    app._now = lambda: now + timedelta(hours=9)
    with pytest.raises(UserError):
        call("crops")


def test_refuse_nonsense_without_fetching_anything(api):
    _, requests, call = api
    for fields in ({"server": "eu"}, {"item": "../bad"}, {"item": "rice", "offset": -1}):
        with pytest.raises(UserError):
            call("shop", **fields)
    assert not requests
