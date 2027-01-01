"""Проверка чтения снимков на искусственных страницах рюкзака и на настоящих снимках из своей папки.

    python tools/vision_bench.py ПАПКА_С_ИКОНКАМИ [--pages 40] [--absent 0.1] [--seed 7] [--cut]
    python tools/vision_bench.py ПАПКА_С_ИКОНКАМИ --sheet лист.png снимок.png ...

Иконки и снимки принадлежат HoYoverse: держите их и готовые листы вне репозитория.
"""

from __future__ import annotations

import argparse
import io
import random
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from petitka.catalog import Catalog  # noqa: E402
from petitka.icons import IconCache  # noqa: E402
from petitka.vision import Reader  # noqa: E402
from petitka.vision.grid import GRADES, PITCH, RADIUS  # noqa: E402

SIZES = [(1280, 720), (1600, 900), (1920, 1080), (1920, 1200), (2560, 1440), (3440, 1440), (3840, 2160)]
PAPER = (229, 224, 202)
KINDS = {"critter": 5, "crop": 4, "forage": 4, "furniture": 2, "item": 2, "recipe": 3}
FONTS = ("seguisb.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf")


def font(size: int) -> ImageFont.FreeTypeFont:
    for name in FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    raise SystemExit("Нет подходящего шрифта для искусственных цифр.")


def badge(page: Image.Image, text: str, x: float, y: float, height: float) -> None:
    """Тёмно-коричневое число со светлой каймой, как в игре."""
    size = max(8, round(height / 0.70))
    draw = ImageDraw.Draw(page)
    draw.text(
        (x, y),
        text,
        font=font(size),
        anchor="mm",
        fill=(78, 64, 50),
        stroke_width=max(1, round(height / 6)),
        stroke_fill=(238, 233, 214),
    )
    draw.text((x, y), text, font=font(size), anchor="mm", fill=(78, 64, 50))


def bag_page(rng: random.Random, catalog: Catalog, icons: IconCache, size: tuple[int, int]) -> tuple[Image.Image, list[tuple]]:
    """Страница рюкзака и правда о ней: [(предмет, количество, x, y)]."""
    width, height = size
    unit = min(width / 1920, height / 1080)
    world = np.asarray(Image.effect_noise((48, 27), 90).resize(size).convert("RGB"), np.float32) * [0.5, 0.9, 0.6]
    page = Image.fromarray(np.clip(world, 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(page)
    draw.polygon(
        [(width - 640 * unit, 0), (width - 700 * unit, height * 0.55), (width - 600 * unit, height), (width, height), (width, 0)],
        fill=PAPER,
    )
    pools = {
        kind: [
            key
            for key, item in catalog.items.items()
            if item["kind"] == kind
            and item.get("icon")
            and (kind != "recipe" or "dish" in item)
            and icons.path(item["icon"]).is_file()
        ]
        for kind in KINDS
    }
    radius, truth, tones = RADIUS * unit, [], list(GRADES.values())
    for row in range(8):
        for col in range(4):
            if row * 4 + col >= 32 - rng.choice((0, 0, 3)):
                continue
            y = (150 + row * PITCH + col * 2.5) * unit
            curve = 542 - 1.37e-4 * ((y / unit) - 585) ** 2
            x = width - (curve - col * PITCH) * unit
            key = rng.choice(pools[rng.choices(list(KINDS), KINDS.values())[0]])
            draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=rng.choice(tones))
            side = round(2 * radius * 0.915 * rng.uniform(0.98, 1.02))
            icon = (
                Image.open(icons.path(catalog.items[key]["icon"])).convert("RGBA").resize((side, side), Image.Resampling.LANCZOS)
            )
            page.paste(
                icon, (round(x - side / 2 + rng.uniform(-1, 1) * unit), round(y - side / 2 + rng.uniform(-1, 1) * unit)), icon
            )
            qty = rng.choice((1, 1, rng.randint(2, 9), rng.randint(10, 99), rng.randint(10, 99)))
            if qty > 1:
                badge(page, str(qty), x + (0.655 if qty < 10 else 0.615) * radius, y + 0.572 * radius, 0.27 * radius)
            if rng.random() < 0.15:
                draw.text(
                    (x + 0.05 * radius, y - 0.75 * radius),
                    "Новое",
                    font=font(max(8, round(17 * unit))),
                    fill=(250, 226, 110),
                    stroke_width=max(1, round(2 * unit)),
                    stroke_fill=(80, 60, 30),
                )
            truth.append((key, qty, x, y))
    page = page.filter(ImageFilter.GaussianBlur(rng.uniform(0, 0.6)))
    noisy = np.asarray(page, np.float32) + np.random.default_rng(rng.randrange(1 << 30)).normal(
        0, rng.uniform(0, 4), (height, width, 3)
    )
    buffer = io.BytesIO()
    Image.fromarray(np.clip(noisy, 0, 255).astype(np.uint8)).save(buffer, "JPEG", quality=rng.randint(70, 95))
    return Image.open(buffer).convert("RGB"), truth


def cut_out(rng: random.Random, page: Image.Image, truth: list[tuple]) -> tuple[Image.Image, list[tuple]]:
    """Кусок рюкзака в несколько рядов, как его выделяют мышью. В правде остаются только ячейки, видные целиком."""
    unit = min(page.width / 1920, page.height / 1080)
    left, right = page.width - rng.randint(600, 660) * unit, page.width - rng.randint(60, 170) * unit
    top = rng.randint(100, 600) * unit
    bottom = min(page.height, top + rng.randint(120, 520) * unit)
    left, top, right, bottom = map(round, (left, top, right, bottom))
    edge = RADIUS * unit
    seen = [(k, q, x - left, y - top) for k, q, x, y in truth if top + edge <= y <= bottom - edge]
    return page.crop((left, top, right, bottom)), seen


def synthetic(
    catalog: Catalog, icons: IconCache, pages: int, absent: float, seed: int, sizes: list[tuple[int, int]], cut: bool
) -> None:
    rng = random.Random(seed)
    reader = Reader(catalog, icons)
    hidden: set[str] = set()
    if absent:
        icons_all = sorted({item["icon"] for item in catalog.items.values() if item.get("icon")})
        hidden = set(rng.sample(icons_all, round(absent * len(icons_all))))
        whole = reader._references
        reader._references = lambda present: [ref for ref in whole(present) if catalog.items[ref.key]["icon"] not in hidden]
    total: dict[tuple, Counter] = {}
    for number in range(pages):
        size = sizes[number % len(sizes)]
        page, truth = bag_page(rng, catalog, icons, size)
        if cut:
            page, truth = cut_out(rng, page, truth)
        started = time.perf_counter()
        with reader._lock:
            reader._prepare()
            _, seen = reader._frame(0, np.asarray(page), "bag")
        row = total.setdefault(size, Counter())
        row["seconds"] += time.perf_counter() - started
        row["pages"] += 1
        for key, qty, x, y in truth:
            row["slots"] += 1
            near = next(
                (
                    s
                    for s in seen
                    if abs(s.box[0] + s.box[2] / 2 - x) < s.box[2] / 3 and abs(s.box[1] + s.box[3] / 2 - y) < s.box[2] / 3
                ),
                None,
            )
            if near is None:
                row["lost"] += 1
                continue
            icon = catalog.items[key]["icon"]
            same = near.key is not None and catalog.items[near.key]["icon"] == icon
            sure_id = near.key is not None and not {"icon", "name"} & set(near.doubts)
            row["id_sure"] += sure_id
            row["id_wrong"] += sure_id and not same
            row["id_top5"] += any(catalog.items[c["key"]]["icon"] == icon for c in near.candidates)
            row["absent"] += icon in hidden
            sure_qty = near.qty is not None and "qty" not in near.doubts
            row["qty_sure"] += sure_qty
            row["qty_wrong"] += sure_qty and near.qty != qty
            if sure_id and not same or sure_qty and near.qty != qty:
                print(
                    "  ошибка",
                    size,
                    catalog.name(key),
                    qty,
                    "→",
                    near.key and catalog.name(near.key),
                    near.qty,
                    near.confidence,
                    near.text,
                )
    for size, row in [*total.items(), ("всего", sum(total.values(), Counter()))]:
        print(size, {k: round(v / row["pages"], 2) if k == "seconds" else v for k, v in row.items()})


def sheet(catalog: Catalog, icons: IconCache, out: Path, files: list[Path]) -> None:
    """Лист для проверки глазами: слева ячейка со снимка, справа иконка из справочника, под ними ответ."""
    reader, cells = Reader(catalog, icons), []
    label = font(11)
    for path in files:
        image = Image.open(path).convert("RGB")
        with reader._lock:
            reader._prepare()
            frame, seen = reader._frame(0, np.asarray(image), None)
        print(path.name[:24], frame.screen, len(seen), "уверенно", sum(not s.doubts for s in seen), frame.note)
        for s in seen:
            x, y, w, h = s.box
            cell = Image.new("RGB", (170, 104), "white" if not s.doubts else (255, 214, 200))
            cell.paste(image.crop((x, y, x + round(w * 1.15), y + h)).resize((90, 78)), (0, 0))
            best = s.key or (s.candidates[0]["key"] if s.candidates else None)
            if best and catalog.items.get(best, {}).get("icon"):
                icon = Image.open(icons.path(catalog.items[best]["icon"])).convert("RGBA").resize((76, 76))
                cell.paste(icon, (92, 0), icon)
            text = f"{'' if s.key else '?'}{catalog.name(best) if best else ''}"[:26]
            ImageDraw.Draw(cell).text((2, 78), f"{text}\nx{s.qty} {s.confidence} {','.join(s.doubts)}", font=label, fill="black")
            cells.append(cell)
    wide = 10
    board = Image.new("RGB", (wide * 172, -(-len(cells) // wide) * 106), "gray")
    for index, cell in enumerate(cells):
        board.paste(cell, (index % wide * 172, index // wide * 106))
    board.save(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("icons", type=Path)
    parser.add_argument("--pages", type=int, default=21)
    parser.add_argument("--absent", type=float, default=0.0, help="доля иконок, которых нет у приложения")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--height", type=int, default=0, help="только страницы этой высоты")
    parser.add_argument("--cut", action="store_true", help="читать вырезанные куски, а не окно целиком")
    parser.add_argument("--sheet", type=Path)
    parser.add_argument("shots", type=Path, nargs="*")
    args = parser.parse_args()
    catalog, icons = Catalog.load(), IconCache(args.icons)
    if args.sheet:
        sheet(catalog, icons, args.sheet, args.shots)
    else:
        sizes = [size for size in SIZES if args.height in (0, size[1])]
        synthetic(catalog, icons, args.pages, args.absent, args.seed, sizes, args.cut)


if __name__ == "__main__":
    main()
