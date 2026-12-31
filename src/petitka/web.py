"""Локальный веб-сервер: маршруты модулей, защита от чужих страниц, события для открытых окон."""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import secrets
import socket
import tempfile
import threading
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

if TYPE_CHECKING:
    from .app import App

WEB = Path(__file__).parent / "web"
JSON_LIMIT = 4 * 1024 * 1024
FILE_LIMIT = 600 * 1024 * 1024
log = logging.getLogger("petitka")

# В реестре Windows расширение .js иногда привязано к text/plain, тогда браузер не запускает модули.
for kind, suffix in (
    ("text/javascript", ".js"),
    ("text/css", ".css"),
    ("image/svg+xml", ".svg"),
    ("font/woff2", ".woff2"),
    ("image/webp", ".webp"),
):
    mimetypes.add_type(kind, suffix)


class UserError(Exception):
    """Понятная игроку причина отказа. Показывается как есть."""


@dataclass(frozen=True)
class Download:
    name: str
    content: bytes
    mime: str = "application/octet-stream"


class Router:
    """Маршруты одного модуля под /api/<имя>/.

    get:    handler(app, query: dict) -> dict
    post:   handler(app, body: dict) -> dict
    upload: handler(app, path: Path, query: dict) -> dict; временный файл живёт до конца вызова

    Правки идут строго по одной. waits=True: команда ждёт интернет или окно и не должна задерживать остальные.
    """

    def __init__(self, name: str):
        self.name = name
        self.handlers: dict[tuple[str, str], Callable[..., Any]] = {}
        self.waiting: set[Callable[..., Any]] = set()

    def _add(self, method: str, path: str, waits: bool = False) -> Callable:
        def keep(handler: Callable) -> Callable:
            self.handlers[method, path] = handler
            if waits:
                self.waiting.add(handler)
            return handler

        return keep

    def get(self, path: str) -> Callable:
        return self._add("GET", path)

    def post(self, path: str, *, waits: bool = False) -> Callable:
        return self._add("POST", path, waits)

    def upload(self, path: str) -> Callable:
        return self._add("UPLOAD", path)


class Events:
    """Рассылает короткие сообщения всем открытым окнам: главному и компактной панели."""

    def __init__(self) -> None:
        self._listeners: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = set()

    def publish(self, kind: str, **data: Any) -> None:
        message = json.dumps({"type": kind, **data}, ensure_ascii=False)
        for loop, queue in list(self._listeners):
            loop.call_soon_threadsafe(queue.put_nowait, message)

    async def stream(self) -> AsyncIterator[str]:
        listener = (asyncio.get_running_loop(), asyncio.Queue())
        self._listeners.add(listener)
        try:
            yield ": hello\n\n"
            while True:
                try:
                    yield f"data: {await asyncio.wait_for(listener[1].get(), 25)}\n\n"
                except TimeoutError:
                    yield ": ping\n\n"
        finally:
            self._listeners.discard(listener)


def build(app: App, token: str, port: int) -> Starlette:
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    origins = {f"http://{host}" for host in hosts}

    def allowed(request: Request) -> bool:
        given = request.headers.get("x-petitka") or request.query_params.get("t") or ""
        return secrets.compare_digest(given, token)

    async def index(request: Request) -> Response:
        if request.headers.get("host") not in hosts or not allowed(request):
            return HTMLResponse(
                "<!doctype html><meta charset=utf-8><title>Петитка</title><p>Откройте Петитку через её ярлык.</p>", 403
            )
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-store", "Content-Security-Policy": CSP})

    async def icon(request: Request) -> Response:
        path = await run_in_threadpool(app.icons.get, request.path_params["name"])
        if path is None:
            return Response(status_code=404, headers={"Cache-Control": "no-store"})
        return FileResponse(path, headers={"Cache-Control": "public, max-age=31536000, immutable"})

    async def events(request: Request) -> Response:
        if request.headers.get("host") not in hosts or not allowed(request):
            return Response(status_code=403)
        return StreamingResponse(app.events.stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})

    async def api(request: Request) -> Response:
        if request.headers.get("host") not in hosts or not allowed(request):
            return JSONResponse({"error": "Нет доступа."}, 403)
        if request.method == "POST" and request.headers.get("origin", next(iter(origins))) not in origins:
            return JSONResponse({"error": "Нет доступа."}, 403)
        module, path = request.path_params["module"], "/" + request.path_params["path"]
        query = {key: value for key, value in request.query_params.items() if key != "t"}
        try:
            result = await call(request, module, path, query)
        except UserError as error:
            return JSONResponse({"error": str(error)}, 400)
        except Exception:
            log.exception("%s /api/%s%s", request.method, module, path)
            return JSONResponse({"error": "Не получилось. Подробности записаны в журнал: Настройки, «Журнал»."}, 500)
        headers = {"X-Version": str(app.store.version), "Cache-Control": "no-store"}
        if isinstance(result, Download):
            from urllib.parse import quote

            return Response(
                result.content,
                media_type=result.mime,
                headers={**headers, "Content-Disposition": f"attachment; filename*=UTF-8''{quote(result.name)}"},
            )
        return JSONResponse(result if result is not None else {}, headers=headers)

    def change(handler: Callable, planet: str | None, *args: Any) -> Any:
        """Одна правка. planet: какую планету видел игрок, когда нажал кнопку."""
        with app.changing:
            if planet not in (None, "demo" if app.is_demo else "own"):
                raise UserError("Уже открыта другая планета. Посмотрите на обновлённый экран.")
            return handler(app, *args)

    async def call(request: Request, module: str, path: str, query: dict) -> Any:
        if request.method == "GET":
            handler = app.handler(module, "GET", path)
            return await run_in_threadpool(handler, app, query)
        if handler := app.handler(module, "UPLOAD", path, missing_ok=True):
            with tempfile.TemporaryDirectory(prefix="petitka-") as folder:
                target, size = Path(folder) / "upload.bin", 0
                with target.open("wb") as file:
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > FILE_LIMIT:
                            raise UserError("Файл слишком большой. Предел: 600 МБ.")
                        file.write(chunk)
                before = app.store.version
                result = await run_in_threadpool(change, handler, request.headers.get("x-planet"), target, query)
        else:
            handler = app.handler(module, "POST", path)
            raw = await request.body()
            if len(raw) > JSON_LIMIT:
                raise UserError("Слишком большой запрос.")
            body = json.loads(raw) if raw else {}
            if not isinstance(body, dict):
                raise UserError("Непонятный запрос.")
            before = app.store.version
            if handler in app.modules[module].router.waiting:
                result = await run_in_threadpool(handler, app, body)
            else:
                result = await run_in_threadpool(change, handler, request.headers.get("x-planet"), body)
        if app.store.version != before:
            app.events.publish("version", version=app.store.version)
        return result

    return Starlette(
        routes=[
            Route("/", index),
            Route("/icons/{name:path}", icon),
            Route("/api/events", events),
            Route("/api/{module}/{path:path}", api, methods=["GET", "POST"]),
            Mount("/", FreshFiles(directory=WEB)),
        ]
    )


CSP = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; frame-src https://gameta.gg/petit-planet/; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)


class FreshFiles(StaticFiles):
    """После обновления приложения окно не должно показать старые файлы из кэша."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


class Server:
    """Сервер в фоновом потоке. Слушает только этот компьютер."""

    def __init__(self, app: App, port: int = 0):
        self.token = secrets.token_urlsafe(24)
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.bind(("127.0.0.1", port))
        self._socket.listen(128)  # адрес уже можно открывать: пока сервер запускается, соединения ждут в очереди
        self.port: int = self._socket.getsockname()[1]
        config = uvicorn.Config(
            build(app, self.token, self.port), log_config=None, access_log=False, lifespan="off", timeout_graceful_shutdown=1
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=lambda: self._server.run(sockets=[self._socket]), name="web", daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?t={self.token}"

    def start(self) -> None:
        self._thread.start()

    def wait(self) -> None:
        self._thread.join()

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(3)
