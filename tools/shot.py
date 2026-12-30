"""Снимки экранов для проверки вида.

Нужен Python с Playwright и установленный Edge. Приложение запускается отдельным процессом с примером планеты.
Пример: python tools/shot.py out today neighbors/neighbor.11 --theme night --size 1280x840
"""

from __future__ import annotations

import _winapi
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).parents[1]


def example_folder() -> Path:
    """Папка на один запуск: с одной папкой данных работает только один процесс. Картинки общие, чтобы не качать их заново."""
    icons = Path(tempfile.gettempdir()) / "petitka-shots" / "icons"
    icons.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="petitka-shot-"))
    _winapi.CreateJunction(str(icons), str(folder / "icons"))
    return folder


def drop(folder: Path) -> None:
    (folder / "icons").unlink()
    for _ in range(20):  # Windows отпускает файлы закрытого процесса не сразу
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.25)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path, help="папка для снимков")
    parser.add_argument("routes", nargs="+", help="адреса экранов без #/")
    parser.add_argument("--theme", choices=("day", "night"), default="day")
    parser.add_argument("--size", default="1280x840")
    parser.add_argument("--compact", action="store_true")
    parser.add_argument("--full", action="store_true", help="страница целиком, без прокрутки")
    parser.add_argument("--click", action="append", default=[], help="CSS или text=… нажать перед снимком, можно несколько")
    parser.add_argument("--own", type=Path, help="папка данных вместо примера")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    width, height = map(int, args.size.split("x"))
    python = ROOT / ".venv" / "Scripts" / "python.exe"
    folder = args.own or example_folder()
    command = [str(python), "-m", "petitka", "--no-window", "--data", str(folder)] + ([] if args.own else ["--demo"])
    app = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONUTF8": "1", "PETITKA_DEV": "1"},
    )
    problems = []
    try:
        url = app.stdout.readline().strip()
        if not url:
            print("Приложение не запустилось, причина выше.")
            return app.wait(10) or 1
        with sync_playwright() as play:
            browser = play.chromium.launch(channel="msedge")
            page = browser.new_page(
                viewport={"width": width, "height": 4200 if args.full else height},
                color_scheme="dark" if args.theme == "night" else "light",
            )
            page.on(
                "console", lambda m: problems.append(m.text) if m.type == "error" and "Failed to load" not in m.text else None
            )
            page.on("response", lambda r: problems.append(f"{r.status} {r.url}") if r.status >= 400 and r.status != 404 else None)
            page.on("pageerror", lambda error: problems.append(str(error)))
            for route in args.routes:
                page.goto(f"{url}{'&view=compact' if args.compact else ''}#/{route}")
                page.reload()
                page.wait_for_timeout(1400)
                for target in args.click:
                    page.locator(target).first.click(timeout=4000)
                    page.wait_for_timeout(450)
                name = args.out / f"{route.replace('/', '-').replace('.', '-') or 'home'}-{args.theme}.png"
                if args.full:
                    box = page.locator(".page").first.bounding_box() or {"height": height}
                    page.screenshot(path=name, clip={"x": 0, "y": 0, "width": width, "height": min(4200, box["height"] + 10)})
                else:
                    page.screenshot(path=name)
                print(name)
            browser.close()
    finally:
        app.terminate()
        app.wait(10)
        if not args.own:
            drop(folder)
    for text in dict.fromkeys(problems):
        print("ОШИБКА В БРАУЗЕРЕ:", text)
    return bool(problems)


if __name__ == "__main__":
    sys.exit(main())
