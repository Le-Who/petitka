"""Сервер отвечает только своему окну и говорит с игроком по-русски."""

import json
import urllib.error
import urllib.request

import pytest

from petitka.web import Server


@pytest.fixture
def call(app):
    server = Server(app)
    server.start()

    def send(path, body=None, **headers):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"http://127.0.0.1:{server.port}{path}", data, {"X-Petitka": server.token, **headers})
        for attempt in range(50):
            try:
                with urllib.request.urlopen(request, timeout=10) as answer:
                    return answer.status, answer.read()
            except urllib.error.HTTPError as error:
                return error.code, error.read()
            except urllib.error.URLError:
                if attempt == 49:
                    raise
    yield send
    server.stop()


@pytest.mark.parametrize("headers", [{"X-Petitka": "чужой".encode().hex()}, {"Host": "evil.example"}, ])
def test_foreign_requests_are_refused(call, headers):
    assert call("/api/today/state", **headers)[0] == 403


def test_foreign_page_cannot_change_data(call, app):
    assert call("/api/bag/set", {"id": "crop.30220", "qty": 5}, Origin="https://evil.example")[0] == 403
    assert app.store.get("stock", "crop.30220") is None


def test_player_error_is_plain_russian(call):
    status, answer = call("/api/bag/set", {"id": "crop.30220", "qty": -1})
    assert status == 400
    assert json.loads(answer)["error"] == "Количество должно быть от 0 до 99 999."


def test_scripts_have_a_type_the_browser_will_run(app):
    server = Server(app)
    server.start()
    with urllib.request.urlopen(f"http://127.0.0.1:{server.port}/js/main.js", timeout=10) as answer:
        assert answer.headers["Content-Type"].startswith("text/javascript")
    server.stop()


def test_icon_name_cannot_leave_the_folder(app):
    assert app.icons.path("../petitka.sqlite3") is None
    assert app.icons.path("a/../../x.png") is None
    assert app.icons.path("30220_Item.webp").parent == app.icons.folder
