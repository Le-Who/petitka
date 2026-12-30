"""Запуск: `python -m petitka`."""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import sys
import webbrowser
from pathlib import Path


def data_folder() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "Petitka"


def start_log(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(folder / "petitka.log", maxBytes=512_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.WARNING, handlers=[handler])
    logging.getLogger("petitka").setLevel(logging.INFO)
    logging.getLogger("asyncio").addFilter(_worth_logging)


def _worth_logging(record: logging.LogRecord) -> bool:
    """Браузер обрывает соединение, когда игрок закрывает страницу. Это не ошибка, в журнале ей не место."""
    return not (record.exc_info and isinstance(record.exc_info[1], ConnectionResetError))


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "4")  # иначе numpy заводит поток и память на каждое ядро
    parser = argparse.ArgumentParser(prog="petitka", description="Личный помощник для Petit Planet")
    parser.add_argument("--data", type=Path, help="папка с данными игрока")
    parser.add_argument("--port", type=int, default=0, help="порт, по умолчанию свободный")
    parser.add_argument("--browser", action="store_true", help="открыть в обычном браузере вместо окна")
    parser.add_argument("--no-window", action="store_true", help="только сервер, адрес печатается в консоль")
    parser.add_argument("--demo", action="store_true", help="показать пример планеты, ничего не сохраняя")
    args = parser.parse_args(argv)
    folder = (args.data or data_folder()).resolve()
    start_log(folder)
    windowed = not (args.browser or args.no_window) and sys.platform == "win32"
    if windowed:
        from .desktop.instance import on_second_launch, single_instance

        if not single_instance():
            return 0

    from .app import App
    from .modules.settings import daily_copy
    from .store import StoreBusy
    from .web import Server

    try:
        app = App(folder)
    except StoreBusy:
        raise SystemExit("Петитка с этими данными уже запущена. Закройте её и попробуйте ещё раз.") from None
    daily_copy(app)
    if args.demo:
        app.enter_demo()
    server = Server(app, args.port)
    server.start()
    try:
        if windowed:
            from .desktop import Desktop, DesktopUnavailable
            from .desktop.capture import Capture

            try:
                app.desktop = Desktop(app, server.url)
                app.capture = Capture(
                    app.receive_capture,
                    app.settings,
                    lambda fields: app.save_settings(**fields),
                    lambda text: app.desktop.notify("Снимок не получился", text),
                )
                app.capture.start()
                app.desktop.run()
                return 0
            except DesktopUnavailable as error:
                app.capture.stop()
                app.desktop = app.capture = None
                on_second_launch(lambda: webbrowser.open(server.url))
                logging.getLogger("petitka").warning("window unavailable, using the browser: %s", error)
                args.browser = True
        if args.browser:
            webbrowser.open(server.url)
        if sys.stdout:
            print(server.url, flush=True)
        server.wait()
    except KeyboardInterrupt:
        pass
    finally:
        if app.capture:
            app.capture.stop()
        server.stop()
        app.close()
    return 0


def run() -> None:
    """Точка входа. Недокачанные картинки не должны держать процесс, когда окно уже закрыто: данные к этому времени записаны."""
    code = main()
    logging.shutdown()
    if sys.stdout:
        sys.stdout.flush()
    os._exit(code)


if __name__ == "__main__":
    run()
