"""Промокоды из справочника и личные отметки игрока."""

import pytest

from petitka import news
from petitka.app import App
from petitka.modules import today
from petitka.web import UserError


def test_copy_does_not_clear_used_and_survives_restart(tmp_path):
    app = App(tmp_path)
    try:
        code = news.codes(app)[0]["code"]
        with app.store.change("Отметка старой версии") as change:
            change.put("code", code, {"used": True})
        today.use_code(app, {"code": code, "copied": True})
        assert app.store.data("code", code) == {"used": True, "copied": True}
        today.use_code(app, {"code": code, "used": False})
    finally:
        app.close()
    reopened = App(tmp_path)
    try:
        row = next(item for item in news.codes(reopened) if item["code"] == code)
        assert row["copied"] and not row["used"]
    finally:
        reopened.close()


def test_code_marks_are_local_and_repeatable(app):
    code = news.codes(app)[0]["code"]
    today.use_code(app, {"code": code, "copied": True})
    version = app.store.version
    today.use_code(app, {"code": code, "copied": True})
    assert app.store.version == version
    today.use_code(app, {"code": code, "used": True})
    app.enter_demo()
    assert not app.store.data("code", code)
    app.leave_demo()
    assert app.store.data("code", code) == {"copied": True, "used": True}


@pytest.mark.parametrize("body", [{"code": ""}, {"code": "ABC", "used": "false"}, {"code": "ABC", "copied": 1}])
def test_invalid_code_mark_changes_nothing(app, body):
    with pytest.raises(UserError):
        today.use_code(app, body)
    assert not app.store.all("code")
