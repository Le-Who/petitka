"""Настройки, резервные копии, история изменений, обновление справочника и картинок."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from pathlib import Path

import httpx

from .. import __version__
from ..app import App
from ..catalog_build import AGENT
from ..clock import SERVERS
from ..store import SOURCES, BackupError
from ..web import Download, Router, UserError
from . import today

router = Router("settings")
log = logging.getLogger("petitka")
RELEASES = "https://api.github.com/repos/pupa-jupa/dunitka/releases/latest"
KEEP_COPIES = 7


def icon_names(app: App) -> list[str]:
    """Все картинки, которые показывает приложение: сначала соседи и содержимое сумки, мебель и одежда в конце."""
    order = {"critter": 0, "crop": 0, "forage": 0, "recipe": 1, "item": 1, "currency": 1, "furniture": 2, "clothing": 3}
    people = [person["icon"] for person in app.catalog.neighbors.values() if person.get("icon")]
    items = sorted((item for item in app.catalog.items.values() if item.get("icon")), key=lambda item: order.get(item["kind"], 3))
    return list(dict.fromkeys(people + [item["icon"] for item in items]))


@router.get("/all")
def overview(app: App, query: dict) -> dict:
    names = icon_names(app)
    copies = sorted((app.folder / "backups").glob("*.petitka"), reverse=True)
    return {
        "settings": app.settings(),
        "servers": [[key, name] for key, (name, _) in SERVERS.items()],
        "clock": app.clock().view(),
        "version": __version__,
        "folder": str(app.folder),
        "demo": app.is_demo,
        "catalog": {**app.catalog.meta, "origin": app.catalog.origin},
        "icons": {"total": len(names), "missing": len(app.icons.missing(names))},
        "records": sum(len(app.store.all(kind)) for kind in ("stock", "neighbor", "collect", "recipe", "flower", "plot", "bed")),
        "copies": [{"name": copy.name, "at": datetime.fromtimestamp(copy.stat().st_mtime, UTC).isoformat()} for copy in copies],
    }


@router.post("/save")
def save(app: App, body: dict) -> dict:
    return {"settings": app.save_settings(**body)}


@router.post("/demo")
def switch_demo(app: App, body: dict) -> dict:
    if body.get("on"):
        app.enter_demo()
    else:
        app.leave_demo()
    return {}


@router.post("/icons")
def icons(app: App, body: dict) -> dict:
    names = icon_names(app)

    def work(progress):
        result = app.icons.warm(names, lambda done, total: progress(f"{done} из {total}", done / max(1, total)))
        if result["failed"] and not result["saved"]:
            raise UserError("Картинки не скачались. Проверьте интернет и попробуйте ещё раз.")
        return result

    return app.jobs.start("icons", "Картинки предметов", work)


@router.post("/catalog")
def catalog(app: App, body: dict) -> dict:
    return app.jobs.start("catalog", "Справочник", app.update_catalog)


# Копии и история ------------------------------------------------------------------------------


@router.get("/backup")
def backup(app: App, query: dict) -> Download:
    name = f"Петитка {date.today():%Y-%m-%d}.petitka"
    path = app.own_store.backup(app.folder / "backups" / "ручная.petitka")
    content = path.read_bytes()
    path.unlink()
    return Download(name, content)


def daily_copy(app: App) -> None:
    """Копия раз в день при запуске. Хранятся последние семь."""
    folder = app.folder / "backups"
    target = folder / f"{date.today():%Y-%m-%d}.petitka"
    if target.exists() or not app.own_store.history(1):
        return
    try:
        app.own_store.backup(target)
        for old in sorted(folder.glob("????-??-??.petitka"), reverse=True)[KEEP_COPIES:]:
            old.unlink(missing_ok=True)
    except OSError:  # папку держит антивирус или кончилось место: запуску это мешать не должно
        log.exception("daily backup")


def own_planet(app: App) -> None:
    """Пока открыт пример, свои данные не видны, поэтому и менять их целиком нельзя."""
    if app.is_demo:
        raise UserError("Сейчас открыт пример планеты. Сначала вернитесь к своей.")


def _restore(app: App, content: bytes) -> dict:
    own_planet(app)
    try:
        result = app.own_store.restore(content)
    except BackupError as error:
        raise UserError(str(error)) from error
    try:
        today.state(app, {})
        if broken := today.plan(app, {})["broken"]:
            raise ValueError(f"sections failed: {broken}")
    except Exception as error:
        log.exception("restored data cannot be shown")
        app.own_store.undo(result["change"])
        raise UserError("В копии есть записи, которые Петитка не понимает. Данные не изменены.") from error
    return {"change_id": result["change"], "records": result["records"], "saved_at": result["saved_at"]}


@router.upload("/restore")
def restore(app: App, path: Path, query: dict) -> dict:
    return _restore(app, path.read_bytes())


@router.post("/restore-copy")
def restore_copy(app: App, body: dict) -> dict:
    known = {copy.name: copy for copy in (app.folder / "backups").glob("*.petitka")}
    if body.get("name") not in known:
        raise UserError("Этой копии уже нет.")
    return _restore(app, known[body["name"]].read_bytes())


@router.get("/history")
def history(app: App, query: dict) -> dict:
    return {"rows": [{**row, "source": SOURCES.get(row["source"], row["source"])} for row in app.store.history(80)]}


@router.post("/wipe")
def wipe(app: App, body: dict) -> dict:
    """Начать заново. Настройки остаются, перед очисткой делается копия."""
    own_planet(app)
    app.own_store.backup(app.folder / "backups" / f"перед очисткой {datetime.now():%Y-%m-%d %H-%M}.petitka")
    with app.own_store.change("Начать заново") as change:
        for kind in set(app.own_store.kinds()) - {"settings"}:
            for key in app.own_store.all(kind):
                change.delete(kind, key)
    return {"change_id": change.id}


# Приложение --------------------------------------------------------------------------------------


@router.get("/log")
def journal(app: App, query: dict) -> Download:
    path = app.folder / "petitka.log"
    return Download("petitka.log", path.read_bytes() if path.is_file() else b"", "text/plain; charset=utf-8")


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.lstrip("v").split(".") if part.isdigit())


@router.post("/update", waits=True)
def update(app: App, body: dict) -> dict:
    """Спрашивает GitHub о новой версии. Только по кнопке."""
    try:
        response = httpx.get(RELEASES, headers={"User-Agent": AGENT}, timeout=10)
        if response.status_code == 404:
            return {"current": __version__, "newer": False}
        response.raise_for_status()
        latest = response.json()
    except (httpx.HTTPError, ValueError) as error:
        log.info("update check: %s", error)
        raise UserError("Не удалось узнать о новой версии. Проверьте интернет.") from error
    return {
        "current": __version__,
        "latest": latest["tag_name"].lstrip("v"),
        "newer": _numbers(latest["tag_name"]) > _numbers(__version__),
        "url": latest["html_url"],
    }
