"""Обновление на искусственных сборках. Ничего не скачиваем и не запускаем на компьютере игрока."""

from __future__ import annotations

import hashlib
import io
import stat
import zipfile
from functools import partial
from types import SimpleNamespace

import httpx
import pytest

from petitka import _install, updater
from petitka.modules import settings
from petitka.web import UserError

VERSION = "9.2.10"
NAME = f"Petitka-{VERSION}-windows-x64.zip"
URL = f"https://github.com/pupa-jupa/dunitka/releases/download/v{VERSION}/{NAME}"
CDN = "https://release-assets.githubusercontent.com/github-production-release-asset/a-file"


def progress(*_):
    pass


def files():
    return [name for name in _install.FILES if name != "app"] + [
        "app/python.exe",
        "app/pythonw.exe",
        "app/Lib/site-packages/petitka/__init__.py",
    ]


def bundle(extra=None):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in files():
            archive.writestr(f"Петитка/{name}", b"new")
        if extra is not None:
            archive.writestr(extra, b"wrong")
    return stream.getvalue()


def existing(folder):
    for name in files():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"old")


def release(content):
    return {
        "latest": VERSION,
        "newer": True,
        "assets": [
            {
                "name": NAME,
                "state": "uploaded",
                "size": len(content),
                "browser_download_url": URL,
                "digest": "sha256:" + hashlib.sha256(content).hexdigest(),
            }
        ],
    }


def network(monkeypatch, content, location=CDN):
    called = []

    def serve(request):
        called.append(str(request.url))
        if str(request.url) == URL:
            return httpx.Response(302, headers={"Location": location})
        assert str(request.url) == CDN
        return httpx.Response(200, content=content)

    monkeypatch.setattr(httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(serve)))
    return called


def test_check_never_downloads_installs_or_restarts(app, monkeypatch):
    def check(url, **options):
        assert url == "https://api.github.com/repos/pupa-jupa/dunitka/releases/latest"
        assert not options["follow_redirects"]
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={
                "tag_name": f"v{VERSION}",
                "draft": False,
                "prerelease": False,
                "html_url": "https://example.com",
            },
        )

    app.desktop = SimpleNamespace(close_for_update=lambda: pytest.fail("unexpected restart"))
    monkeypatch.setattr(httpx, "get", check)
    monkeypatch.setattr(updater, "__version__", "9.2.9")
    monkeypatch.setattr(updater, "_download", lambda *_: pytest.fail("unexpected download"))
    assert not settings.overview(app, {})["can_install"]
    info = settings.update(app, {"install": True})
    assert info["newer"] and info["url"] == f"https://github.com/pupa-jupa/dunitka/releases/tag/v{VERSION}"
    assert "assets" not in info and not app.jobs.state
    with pytest.raises(UserError):
        settings.install(app, {"install": True})
    monkeypatch.setattr(updater, "install_home", lambda _: app.folder)
    for body in ({}, {"install": 1}, {"install": True, "url": URL}, {"install": True, "data": "C:\\"}):
        with pytest.raises(UserError):
            settings.install(app, body)
    monkeypatch.setattr(updater, "__version__", VERSION)
    assert updater.install(app, progress) == {"newer": False}
    assert not app.jobs.state and not (app.folder / "backups").exists()


@pytest.mark.parametrize("fields", [{"draft": True}, {"prerelease": True}, {"tag_name": "../x"}, {"tag_name": "v1.2.3-beta"}])
def test_unstable_or_invalid_release(monkeypatch, fields):
    body = {"tag_name": "v9.2.10", "draft": False, "prerelease": False, **fields}
    monkeypatch.setattr(httpx, "get", lambda url, **_: httpx.Response(200, request=httpx.Request("GET", url), json=body))
    with pytest.raises(UserError):
        updater.latest()


@pytest.mark.parametrize(
    "alter",
    [
        {"digest": None},
        {"digest": "sha256:" + "f" * 64},
        {"size": 1},
        {"size": updater.MAX_ARCHIVE + 1},
        {"browser_download_url": "https://github.com/other/project"},
        {"state": "open"},
        {"name": "other.zip"},
    ],
)
def test_wrong_release_asset_or_hash(tmp_path, monkeypatch, alter):
    content = bundle()
    metadata = release(content)
    metadata["assets"][0].update(alter)
    network(monkeypatch, content)
    with pytest.raises(UserError):
        updater._download(metadata, tmp_path / NAME, progress)


@pytest.mark.parametrize(
    "location",
    [
        "https://release-assets.githubusercontent.com.example.org/test",
        "http://objects.githubusercontent.com/path",
        "https://user@objects.githubusercontent.com/path",
        "https://example.org/file",
    ],
)
def test_never_follows_untrusted_redirects(tmp_path, monkeypatch, location):
    content = bundle()
    called = network(monkeypatch, content, location)
    with pytest.raises(UserError):
        updater._download(release(content), tmp_path / NAME, progress)
    assert called == [URL]


@pytest.mark.parametrize(
    "extra",
    [
        "Петитка/Данные/petitka.sqlite3",
        "Петитка/app/../proof",
        "Петитка/app/C:proof",
        "Петитка/app/data:stream",
        "Петитка/app/CON",
        "Петитка/app/..\\proof",
        "Петитка/app/pythonW.exe",
        "/app/proof",
        "link",
        "junction",
    ],
)
def test_rejects_bad_zip_before_extraction(tmp_path, extra):
    if extra in ("link", "junction"):
        info = zipfile.ZipInfo("Петитка/app/hidden")
        info.external_attr = (stat.S_IFLNK << 16) if extra == "link" else stat.FILE_ATTRIBUTE_REPARSE_POINT
        extra = info
    archive = tmp_path / NAME
    archive.write_bytes(bundle(extra))
    with pytest.raises(UserError):
        updater._unpack(archive, tmp_path / "new", progress)
    assert list(tmp_path.iterdir()) == [archive]


def test_one_click_backup_is_usable_before_shutdown(app, tmp_path, monkeypatch):
    home = tmp_path / "Программа"
    existing(home)
    app.save_settings(theme="night")
    content = bundle()
    called = network(monkeypatch, content)
    monkeypatch.setattr(updater, "install_home", lambda _: home)
    monkeypatch.setattr(updater, "latest", lambda: release(content))
    monkeypatch.setattr(updater, "_preflight", lambda *_: None)
    monkeypatch.setattr(app.jobs, "start", lambda key, title, work: work(progress))
    captured = []

    def handoff(core, saved):
        (copy,) = (core.folder / "backups").glob("*.petitka")
        assert (home / _install.EXE).read_bytes() == b"old"
        assert (saved / "Петитка" / _install.EXE).read_bytes() == b"new"
        captured.append(copy)

    monkeypatch.setattr(updater, "_handoff", handoff)
    assert settings.install(app, {"install": True}) == {"newer": True}
    assert called == [URL, CDN]
    (copy,) = captured
    assert settings.overview(app, {})["copies"][0]["name"] == copy.name
    app.save_settings(theme="day")
    settings.restore_copy(app, {"name": copy.name})
    assert app.settings()["theme"] == "night"


@pytest.mark.parametrize("failure", ["backup", "broken_copy", "preflight", "hash", "demo"])
def test_failed_preparation_keeps_program_and_never_closes(app, tmp_path, monkeypatch, failure):
    home = tmp_path / "Рабочая версия"
    existing(home)
    content = bundle()
    network(monkeypatch, content)
    monkeypatch.setattr(updater, "install_home", lambda _: home)
    monkeypatch.setattr(updater, "latest", lambda: release(content[:-1] if failure == "hash" else content))
    monkeypatch.setattr(updater, "_handoff", lambda *_: pytest.fail("unexpected shutdown"))

    def preflight(*_):
        if failure == "preflight":
            raise OSError("broken")
        if failure == "demo":
            app.enter_demo()

    def backup(path):
        if failure == "broken_copy":
            path.parent.mkdir()
            path.write_bytes(b"not a valid backup")
            return path
        assert failure == "backup"
        raise OSError("disk full")

    monkeypatch.setattr(updater, "_preflight", preflight)
    monkeypatch.setattr(app.own_store, "backup", backup)
    with pytest.raises(UserError):
        updater.install(app, progress)
    assert {path.name for path in home.iterdir()} == set(_install.FILES)
    assert all((home / name).read_bytes() == b"old" for name in files())


@pytest.mark.parametrize("portable", [True, False])
@pytest.mark.parametrize("failure", ["none", "rename", "startup", "missing"])
def test_swap_or_rollback_preserves_data_and_neighbors(tmp_path, monkeypatch, portable, failure):
    home = tmp_path / "Петитка"
    data = home / "Данные" if portable else tmp_path / "Моя планета"
    saved = home / "Петитка 0.1.0"
    existing(home)
    (saved / "update").mkdir(parents=True)
    (data / "attachments").mkdir(parents=True)
    proof = data / "attachments" / "снимок.png"
    proof.write_bytes(b"photo")
    neighbor = home / "личные записи.txt"
    neighbor.write_bytes(b"mine")
    archive = tmp_path / NAME
    archive.write_bytes(bundle())
    new = saved / "Петитка"
    updater._unpack(archive, new, progress)
    if failure == "missing":
        (new / _install.EXE).unlink()
    launches = []
    move = _install._move

    def launch(folder, actual_data):
        assert folder == home and actual_data == data
        launches.append((folder / _install.EXE).read_bytes())
        if failure == "startup" and len(launches) == 1:
            raise OSError("cannot start")

    def locked(source, target):
        if failure == "rename" and source == new / "app":
            raise PermissionError("locked")
        move(source, target)

    monkeypatch.setattr(_install, "_launch", launch)
    monkeypatch.setattr(_install, "_move", locked)
    with proof.open("rb") as opened:
        if failure == "none":
            _install.activate(saved, data)
            assert all((saved / name).read_bytes() == b"old" for name in files())
            assert launches == [b"new"]
        else:
            with pytest.raises((OSError, ValueError)):
                _install.activate(saved, data)
            assert launches[-1] == b"old"
            assert (saved / "update" / "failed").exists()
        assert opened.read() == proof.read_bytes() == b"photo"
    assert neighbor.read_bytes() == b"mine"
    assert all((home / name).read_bytes() == launches[-1] for name in files())


def test_refuse_custom_data_inside_runtime_and_document_name_collision(tmp_path):
    existing(tmp_path)
    with pytest.raises(ValueError):
        _install.check_layout(tmp_path, tmp_path / "app" / "Данные")
    (tmp_path / "LICENSE").unlink()
    (tmp_path / "LICENSE").mkdir()
    with pytest.raises(ValueError):
        _install.check_layout(tmp_path, tmp_path / "Данные")
