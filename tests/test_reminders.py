from datetime import UTC, datetime, timedelta

from petitka import reminders
from petitka.modules import today, travel

WINTER = datetime(2027, 2, 20, 12, 0, tzinfo=UTC)


def test_seven_days_filters_the_local_planet_and_snow_islets(app):
    assert not reminders.deadlines(app)
    app._now = lambda: WINTER
    snow, home = reminders.deadlines(app)
    assert snow["key"] == "snow" and home["key"] == "home"
    assert datetime.fromisoformat(snow["until"]) == travel.SNOW_ENDS
    assert datetime.fromisoformat(home["until"]) == datetime(2027, 2, 25, 5, tzinfo=UTC)
    fish = "critter.41074"
    assert fish in {row["id"] for row in home["items"]}
    assert "critter.41328" in {row["id"] for row in snow["items"]}
    assert all(
        "spring" not in rule.get("seasons", ["spring"])
        for row in home["items"]
        for rule in app.catalog.items[row["id"]]["spawn"]
        if "hexia" in rule["biomes"] or "tafa" in rule["biomes"]
    )
    with app.store.change("Уже собраны") as change:
        change.put("collect", fish, {"caught": True})
        change.put("collect", "critter.41328", {"donated": True})
        change.put("stock", "critter.41075", {"qty": 1})
    assert not {"critter.41074", "critter.41328", "critter.41075"} & {
        row["id"] for group in reminders.deadlines(app) for row in group["items"]
    }
    app._now = lambda: travel.SNOW_ENDS
    assert [g["key"] for g in reminders.deadlines(app)] == ["home"]
    app._now = lambda: datetime(2027, 2, 25, 5, tzinfo=UTC)
    assert not reminders.deadlines(app)


def test_current_codes_are_silent_new_ones_notified_once_even_after_restart(app):
    app.save_settings(onboarded=True)
    old = {"code": "OLD"}
    app.code_feed.snapshot = app.clock().now, [old]
    notices = reminders.Reminders(app)
    assert notices.scan() == []
    app.code_feed.snapshot = (
        app.clock().now,
        [
            old,
            {"code": "NEW"},
            {"code": "PAST", "until": "2026-10-01"},
            {"code": "COPIED"},
            {"code": "USED"},
        ],
    )
    today.use_code(app, {"code": "COPIED", "copied": True})
    today.use_code(app, {"code": "USED", "used": True})
    messages = notices.scan()
    assert len(messages) == 1
    assert "NEW" in messages[0][1] and "PAST" not in messages[0][1] and "COPIED" not in messages[0][1]
    assert not notices.scan()
    app.code_feed.snapshot = app.clock().now, [old]
    assert not notices.scan()
    app.code_feed.snapshot = app.clock().now, [old, {"code": "NEW"}]
    assert not reminders.Reminders(app).scan()
    app.save_settings(notify_codes=False)
    app.code_feed.snapshot = app.clock().now, [{"code": "SILENT"}]
    assert not notices.scan()
    app.save_settings(notify_codes=True)
    assert not notices.scan()


def test_reminders_skip_demo_and_respect_settings_and_deadlines(app):
    app._now = lambda: WINTER
    notices = reminders.Reminders(app)
    assert not notices.scan()
    app.save_settings(onboarded=True, notify_season=False)
    assert not notices.scan()
    app.save_settings(notify_season=True)
    app.enter_demo()
    assert not notices.scan()
    app.leave_demo()
    assert len(notices.scan()) == 2
    assert not reminders.Reminders(app).scan()
    app._now = lambda: travel.SNOW_ENDS - timedelta(hours=5)
    assert len(notices.scan()) == 1
    assert not notices.scan()


def test_refresh_happens_while_no_webview_is_visible(app, monkeypatch):
    app.save_settings(onboarded=True)
    notices = reminders.Reminders(app)
    started = []
    monkeypatch.setattr(app.jobs, "start", lambda key, *args: started.append(key))
    notices.tick()
    assert started == ["codes"]
    app.code_feed.next_check = app.clock().now + timedelta(minutes=10)
    notices.tick()
    assert started == ["codes"]


def test_price_sampling_waits_for_a_real_visit_and_stays_on_the_home_server(app, monkeypatch):
    from petitka import market_history
    from petitka.modules import market

    app.save_settings(onboarded=True)
    now = app.clock().now
    app.code_feed.next_check = now + timedelta(days=1)
    app._now = lambda: now
    worker = reminders.Reminders(app)
    calls = []

    def sample(app, body):
        calls.append((body["server"], body["section"]))
        if body["section"] == "shop":
            raise market.UserError("Нет сети")

    monkeypatch.setattr(market, "board", sample)
    monkeypatch.setattr(app.jobs, "start", lambda key, title, action: action(lambda *args: None))
    worker.tick()
    assert not calls
    (app.folder / market_history.FILE).touch()
    worker.tick()
    worker.tick()
    assert calls == [("europe", section) for section in ("shop", "crops", "racks")]
    now += timedelta(hours=1)
    app.save_settings(auto_prices=False)
    worker.tick()
    assert len(calls) == 3
    app.save_settings(auto_prices=True, server="asia")
    worker.tick()
    assert len(calls) == 6 and calls[-1] == ("asia", "racks")
