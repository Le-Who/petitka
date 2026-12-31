"""Промокоды из справочника и личные отметки игрока."""

import threading
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from petitka.app import App
from petitka.modules import today
from petitka.web import UserError


def test_copy_does_not_clear_used_and_survives_restart(tmp_path):
    app = App(tmp_path)
    try:
        code = today.game_now(app, {})["codes"][0]["code"]
        with app.store.change("Отметка старой версии") as change:
            change.put("code", code, {"used": True})
        today.use_code(app, {"code": code, "copied": True})
        assert app.store.data("code", code) == {"used": True, "copied": True}
        today.use_code(app, {"code": code, "used": False})
    finally:
        app.close()
    reopened = App(tmp_path)
    try:
        row = next(item for item in today.game_now(reopened, {})["codes"] if item["code"] == code)
        assert row["copied"] and not row["used"]
    finally:
        reopened.close()


def test_code_marks_are_local_and_repeatable(app):
    code = today.game_now(app, {})["codes"][0]["code"]
    today.use_code(app, {"code": code, "copied": True})
    version = app.store.version
    today.use_code(app, {"code": code, "copied": True})
    assert app.store.version == version
    today.use_code(app, {"code": code, "used": True})
    app.enter_demo()
    assert not app.store.data("code", code)
    app.leave_demo()
    assert app.store.data("code", code) == {"copied": True, "used": True}


def test_undo_redeemed_flag_keeps_copy_mark(app):
    today.use_code(app, {"code": "TEST", "copied": True})
    change = today.use_code(app, {"code": "TEST", "used": True})
    today.undo(app, change)
    assert app.store.data("code", "TEST") == {"copied": True}


@pytest.mark.parametrize("body", [{"code": ""}, {"code": "ABC", "used": "false"}, {"code": "ABC", "copied": 1}])
def test_invalid_code_mark_changes_nothing(app, body):
    with pytest.raises(UserError):
        today.use_code(app, body)
    assert not app.store.all("code")


def feed(*rows):
    return {"sections": [{"id": "codes", "rows": list(rows)}]}


def wait_job(job):
    end = time.monotonic() + 5
    while job["running"] and time.monotonic() < end:
        time.sleep(0.01)
    assert not job["running"]
    return job["error"]


def test_refresh_is_shared_between_windows_and_can_run_offline(tmp_path, monkeypatch):
    now = datetime(2026, 12, 31, 12, tzinfo=UTC)
    app = App(tmp_path, now=lambda: now)
    allow = threading.Event()
    requests = []

    def serve(_transport, request):
        requests.append(request)
        assert allow.wait(5)
        return httpx.Response(
            200,
            json=feed(
                {"code": "NEW", "reward": {"rus": "Монетка ×10", "eng": "Dough ×10"}, "verified": "2026-12-30"},
                {"code": "OLD", "status": {"eng": "Expired"}},
                {"code": "PAST", "until": "2026-12-31T11:00:00Z"},
            ),
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", serve)
    try:
        before = today.game_now(app, {})
        assert before["codes"] and not before["codes_checked"] and not requests
        assert today.state(app, {})["codes_next"] == now.isoformat()
        job = today.refresh_codes(app, {"auto": True})
        assert job["running"]
        assert today.game_now(app, {})["codes"] == before["codes"]
        today.refresh_codes(app, {"auto": True})
        allow.set()
        assert not wait_job(job)
        assert len(requests) == 1
        assert requests[0].url.path == "/v1/datasets/redeem-codes"
        after = today.game_now(app, {})
        assert after["codes_checked"]
        assert today.state(app, {})["codes_next"] == (now + timedelta(hours=4)).isoformat()
        assert [(row["code"], row["reward"]) for row in after["codes"]] == [("NEW", "Монетка ×10")]
        assert today.refresh_codes(app, {"auto": True}) == {}
        assert not wait_job(today.refresh_codes(app, {}))
        assert len(requests) == 2
    finally:
        allow.set()
        app.close()

    reopened = App(tmp_path, now=lambda: now)
    try:
        assert today.game_now(reopened, {})["codes"] == after["codes"]
        assert today.refresh_codes(reopened, {"auto": True}) == {}
        now += timedelta(hours=4)

        def offline(_transport, request):
            raise httpx.ConnectError("offline")

        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", offline)
        assert wait_job(today.refresh_codes(reopened, {"auto": True}))
        assert today.state(reopened, {})["codes_next"] == (now + timedelta(minutes=15)).isoformat()
        assert today.game_now(reopened, {})["codes"] == after["codes"]
        assert today.refresh_codes(reopened, {"auto": True}) == {}
    finally:
        reopened.close()


@pytest.mark.parametrize(
    "bad",
    [{}, feed(), feed({"code": "??"}), feed({"code": "A", "until": "past"}), feed({"code": "A", "until": "9999-12-31"})],
)
def test_invalid_code_feed_keeps_last_good_copy(app, monkeypatch, bad):
    data = feed({"code": "GOOD"})
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: httpx.Response(200, json=data))
    assert not wait_job(today.refresh_codes(app, {}))
    today.use_code(app, {"code": "GOOD", "copied": True})
    data = bad
    assert wait_job(today.refresh_codes(app, {}))
    assert [(row["code"], row["copied"]) for row in today.game_now(app, {})["codes"]] == [("GOOD", True)]


def test_broken_cache_falls_back_to_bundled_codes(tmp_path):
    (tmp_path / "redeem-codes.json").write_bytes(b'{"at":')
    app = App(tmp_path)
    try:
        page = today.game_now(app, {})
        assert page["codes"] and not page["codes_checked"]
    finally:
        app.close()
