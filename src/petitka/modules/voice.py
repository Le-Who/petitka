"""Диктовка. Запись остаётся в памяти и не попадает в хранилище планеты."""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING

from ..web import Router, UserError

if TYPE_CHECKING:
    from ..app import App

router = Router("voice")
MAX_BYTES = 30 * 16_000 * 2  # 30 секунд моно, PCM16 LE, 16 кГц


@router.get("/status")
def status(app: App, query: dict) -> dict:
    return {"ready": app.voice.ready()}


@router.post("/prepare", waits=True)
def prepare(app: App, body: dict) -> dict:
    app.voice.prepare()
    return {"ready": True}


@router.post("/transcribe", waits=True)
def transcribe(app: App, body: dict) -> dict:
    encoded = body.get("pcm")
    search = body.get("search", False)
    if not isinstance(encoded, str) or not isinstance(search, bool) or body.keys() - {"pcm", "search"}:
        raise UserError("Не удалось прочитать запись. Попробуйте ещё раз.")
    if len(encoded) > MAX_BYTES // 3 * 4:
        raise UserError("Говорите не дольше 30 секунд за раз.")
    try:
        pcm = base64.b64decode(encoded, validate=True)
    except ValueError as error:
        raise UserError("Запись повреждена. Попробуйте ещё раз.") from error
    if not pcm or len(pcm) % 2:
        raise UserError("Запись пустая или повреждена. Попробуйте ещё раз.")
    return {"text": app.voice.transcribe(pcm, app.catalog if search else None)}
