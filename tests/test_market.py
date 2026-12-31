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


def history(app, section="shop", item="furniture.2198", server="europe"):
    query = {"section": section, "server": server}
    if item is not None:
        query["item"] = item
    return app.handler("market", "GET", "/history")(app, query)


def test_history_is_local_hourly_and_separate_by_market_and_region(app, api):
    replies, requests, call = api
    assert history(app)["points"] == []
    start = app.clock().now
    version = app.store.version
    for minutes, price in [(0, 100), (5, 85), (60, 110), (120, 115)]:
        app._now = lambda m=minutes: start + timedelta(minutes=m)
        feed = board() | {"now": app.clock().now.isoformat()}
        feed["shop"][0]["best"] = price
        replies.append(feed)
        call("shop")
        call("shop")  # Второе окно видит тот же снимок.
    call("crops")
    assert len(requests) == 4
    app._now = lambda: start + timedelta(hours=3)
    assert call("shop")["stale"]
    points = history(app)["points"]
    assert [point["price"] for point in points] == [85, 110, 115]
    assert points[0]["at"] == (start + timedelta(minutes=5)).isoformat()
    assert history(app, server="america")["points"] == []
    assert history(app, section="crops")["points"] == []
    assert history(app, section="crops", item="rice")["points"][0]["price"] == 19
    saved = history(app, item=None)["rows"][0]
    assert saved["price"] == 115 and "Сад камней" in saved["item"]["ru"]
    assert "codes" not in saved and "code" not in saved
    assert app.store.version == version and len(requests) == 5
    app._now = lambda: start + timedelta(days=8)
    assert history(app)["points"] == [] and history(app, item=None)["rows"] == []


def test_history_never_uses_demo_or_expired_readings(app, api):
    replies, _, call = api
    replies.append(board())
    app.enter_demo()
    call("shop")
    assert history(app)["demo"]
    app.leave_demo()
    assert not history(app)["points"]
    replies.append(board() | {"shopUntil": FROM})
    now = app.clock().now
    app._now = lambda: now + timedelta(minutes=2)
    with pytest.raises(UserError):
        call("shop")
    assert not history(app)["points"]


def test_history_database_failure_does_not_break_market(app, api):
    replies, _, call = api
    (app.folder / "market-history.sqlite3").write_bytes(b"bad")
    replies.append(board())
    assert call("shop")["rows"][0]["price"] == 93
    with pytest.raises(UserError, match="истори"):
        history(app)


def test_price_history_follows_source_time_and_survives_restart(app, api):
    from petitka.app import App

    replies, _, call = api
    before = app.clock().now
    feed = {
        "eu": {
            "items": [{"id": 14, "name": "Tree Sap", "price": 13, "n": 1, "codes": [CODE]}],
            "racks": 1,
            "checked": int(before.timestamp()),
        }
    }
    replies.extend(["window.RACKS=" + json.dumps(feed)] * 2)
    call("racks")
    app._now = lambda: before + timedelta(hours=2)
    call("racks")
    app.close()
    restarted = App(app.folder, now=app._now)
    try:
        assert history(restarted, "racks", "14")["points"] == [{"price": 13, "at": before.isoformat()}]
    finally:
        restarted.close()
