"""Локальная история цен на досках. Один замер за час по времени источника, без кодов и имён продавцов."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from .web import UserError

if TYPE_CHECKING:
    from .app import App

FILE = "market-history.sqlite3"
WEEK = timedelta(days=7)


def record(app: App, server: str, section: str, board: dict, now: datetime) -> None:
    at = datetime.fromisoformat(board["at"])
    if app.is_demo or not now - WEEK <= at <= now + timedelta(minutes=5) or not board["rows"]:
        return
    try:
        with closing(sqlite3.connect(app.folder / FILE, timeout=1)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS quotes (
                    server TEXT, section TEXT, item TEXT, hour INTEGER,
                    at INTEGER NOT NULL, price INTEGER NOT NULL, catalog TEXT NOT NULL, name TEXT NOT NULL,
                    PRIMARY KEY (server, section, item, hour)
                ) WITHOUT ROWID
            """)
            db.execute("CREATE INDEX IF NOT EXISTS age ON quotes(hour)")
            db.execute("DELETE FROM quotes WHERE hour < ?", (int((now - WEEK).timestamp()) // 3600,))
            stamp = int(at.timestamp())
            db.executemany(
                """
                INSERT INTO quotes VALUES (?,?,?,?,?,?,?,?)
                ON CONFLICT DO UPDATE SET at=excluded.at, price=excluded.price
                WHERE excluded.at > quotes.at
                """,
                (
                    (server, section, row["id"], stamp // 3600, stamp, row["price"], row["item"]["id"], row["item"]["ru"])
                    for row in board["rows"]
                ),
            )
    except (OSError, sqlite3.Error):
        # Недоступная история не должна закрывать живую доску.
        return


def read(app: App, server: str, section: str, item: str | None) -> dict:
    path = app.folder / FILE
    if app.is_demo or not path.is_file():
        return {"points": [], "rows": [], "demo": app.is_demo}
    since = int((app.clock().now - WEEK).timestamp())
    try:
        with closing(sqlite3.connect(path, timeout=1)) as db:
            if item is not None:
                data = db.execute(
                    "SELECT at, price FROM quotes WHERE server=? AND section=? AND item=? AND at>=? ORDER BY hour",
                    (server, section, item, since),
                )
                return {"points": [{"at": datetime.fromtimestamp(at, UTC).isoformat(), "price": price} for at, price in data]}

            # В SQLite поля рядом с единственным MAX берутся из строки с этим максимумом.
            rows = []
            for key, catalog, name, price, at in db.execute(
                "SELECT item, catalog, name, price, MAX(at) FROM quotes WHERE server=? AND section=? AND at>=? GROUP BY item",
                (server, section, since),
            ):
                brief = app.catalog.brief(catalog)
                if brief["kind"] == "unknown":
                    brief.update(ru=name, en=name)
                rows.append({"id": key, "item": brief, "price": price, "at": datetime.fromtimestamp(at, UTC).isoformat()})
            return {"rows": rows}
    except (OSError, sqlite3.Error) as error:
        raise UserError("Не удалось открыть историю цен.") from error
