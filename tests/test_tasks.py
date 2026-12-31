from datetime import UTC, datetime, timedelta

import pytest

from petitka.web import UserError


def get(app):
    return app.handler("tasks", "GET", "/list")(app, {})


def change(app, path, period, **fields):
    return app.handler("tasks", "POST", path)(app, {"period": period, **fields})


def test_each_set_has_four_tasks_and_the_craft_variants_do_not_stack(app):
    tasks = get(app)
    assert tasks["active"] and not tasks["choice"]
    assert {s["number"] for s in tasks["sets"] if s["starter"]} == set(range(1, 8))
    assert {s["number"] for s in tasks["sets"] if not s["starter"]} == set(range(1, 13))
    assert all(len(s["rows"]) == 4 for s in tasks["sets"])
    variants = [s for s in tasks["sets"] if s["number"] == 8]
    assert len(variants) == 3
    assert len({t["id"] for v in variants for t in v["rows"]}) == 6
    assert len(tasks["mingle"]) == 18
    assert len(tasks["first"]) == 6 and len(tasks["story"]) == 6
    assert all("селфи" in row["name"].lower() for row in tasks["mingle"][7:10])


def test_daily_and_permanent_task_progress_and_undo(app):
    tasks = get(app)
    period = tasks["period"]
    kit = tasks["sets"][0]
    change(app, "/choose", period, choice=kit["id"])
    assert get(app)["choice"] == kit["id"]
    for row in (kit["rows"][0], tasks["mingle"][0], tasks["first"][0], tasks["story"][0]):
        result = change(app, "/mark", period, id=row["id"], on=True)
    assert get(app)["story"][0]["done"]
    app.store.undo(result["change_id"])
    data = get(app)
    assert not data["story"][0]["done"]
    assert data["first"][0]["done"] and data["mingle"][0]["done"] and data["sets"][0]["rows"][0]["done"]
    now = app.clock().next_reset
    app._now = lambda: now - timedelta(seconds=1)
    assert get(app)["mingle"][0]["done"]
    app._now = lambda: now
    after = get(app)
    assert not after["choice"] and not after["mingle"][0]["done"]
    assert after["first"][0]["done"]
    with pytest.raises(UserError):
        change(app, "/mark", period, id=tasks["mingle"][1]["id"], on=True)


def test_wrong_task_or_server_does_not_change_records(app):
    tasks = get(app)
    period = tasks["period"]
    for key in ("made-up", tasks["sets"][0]["rows"][0]["id"]):
        with pytest.raises(UserError):
            change(app, "/mark", period, id=key, on=True)
    with pytest.raises(UserError):
        change(app, "/choose", period, choice="invalid")
    app.save_settings(server="asia")
    with pytest.raises(UserError):
        change(app, "/mark", period, id=tasks["first"][0]["id"], on=True)


def test_snow_progress_uses_only_the_48_seasonal_catches(app):
    data = get(app)
    assert len(data["creatures"]) == 48
    assert not any(c["caught"] for c in data["creatures"])
    with app.store.change("Встречи") as edit:
        edit.put("collect", data["creatures"][0]["id"], {"caught": True})
        edit.put("collect", data["creatures"][1]["id"], {"donated": True})
        edit.put("collect", "critter.41001", {"caught": True})
    assert sum(c["caught"] for c in get(app)["creatures"]) == 1
    app._now = lambda: datetime(2027, 2, 21, 22, tzinfo=UTC)
    assert not get(app)["active"]
