"""Рисует значок приложения: `python packaging/make_icon.py`. Из одних и тех же фигур получаются SVG, ICO и PNG."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "src" / "petitka" / "web" / "img"
SIDE, CORNER = 512, 116
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
SKY_TOP, SKY_BOTTOM = "#1b2148", "#1f5a6b"
LEAF, LEAF_DARK, LEAF_LIGHT, SPROUT = "#3fa477", "#2b7d61", "#5cbd8d", "#8fdc9f"
SUN, CREAM, BERRY = "#ffd062", "#fff8e6", "#e8647c"

type Point = tuple[float, float]


@dataclass(frozen=True)
class Shape:
    """Многоугольник, расширенный на radius со скруглением углов. Одна точка даёт круг."""

    points: tuple[Point, ...]
    radius: float
    fill: str


@dataclass(frozen=True)
class Planet:
    x: float
    y: float
    radius: float

    def stand(self, angle: float, scale: float, points: list[Point], radius: float, fill: str) -> Shape:
        """Ставит фигуру на поверхность: в points x идёт вдоль земли, y вверх от неё."""
        sin, cos = math.sin(math.radians(angle)), math.cos(math.radians(angle))
        placed = tuple(
            (
                self.x + px * scale * cos + (self.radius + py * scale) * sin,
                self.y + px * scale * sin - (self.radius + py * scale) * cos,
            )
            for px, py in points
        )
        return Shape(placed, radius * scale, fill)


def leaf(length: float, width: float, turn: float, base: Point) -> list[Point]:
    """Листок от base под углом turn к вертикали."""
    sin, cos = math.sin(math.radians(turn)), math.cos(math.radians(turn))
    steps = [i / 14 for i in range(15)]
    edge = [(width * math.sin(math.pi * t**0.8), length * t) for t in steps]
    outline = edge + [(-x, y) for x, y in reversed(edge)]
    return [(base[0] + x * cos + y * sin, base[1] - x * sin + y * cos) for x, y in outline]


def scene(small: bool) -> list[Shape]:
    """Фигуры от дальних к ближним. Для мелких размеров предметы крупнее, а мелочей нет."""
    planet = Planet(248, 344, 150) if small else Planet(256, 334, 140)
    moon = Shape(((92, 118),), 58, SUN) if small else Shape(((112, 116),), 46, SUN)
    house, sprout = (4, 1.85) if small else (-2, 1.5), (52, 1.6) if small else (47, 1.35)
    shapes = [moon]
    if not small:
        stars = ((404, 84, 7), (190, 66, 5), (58, 226, 5), (462, 268, 6), (356, 140, 4), (444, 412, 5), (72, 396, 4))
        shapes += [Shape(((x, y),), r, CREAM) for x, y, r in stars]
    shapes += [
        planet.stand(*sprout, [(0, -8), (0, 40)], 5 if small else 4, SPROUT),
        planet.stand(*sprout, leaf(50, 14, -52, (0, 34)), 1, SPROUT),
        planet.stand(*sprout, leaf(56, 15, 48, (0, 34)), 1, SPROUT),
        planet.stand(*house, [(-28, -14), (28, -14), (28, 40), (-28, 40)], 5, CREAM),
        planet.stand(*house, [(-39, 43), (39, 43), (0, 82)], 8, BERRY),
        Shape(((planet.x, planet.y),), planet.radius, LEAF_DARK),
        Shape(((planet.x - 9, planet.y - 10),), planet.radius - 14, LEAF),
    ]
    if small:
        return [*shapes, planet.stand(*house, [(0, 2), (0, 16)], 9, SKY_TOP)]
    patches = [
        ((186, 312), (212, 306), 21),
        ((282, 378), (322, 362), 24),
        ((222, 424), (236, 428), 12),
        ((316, 288), (322, 290), 11),
    ]
    shapes += [Shape((a, b), r, LEAF_LIGHT) for a, b, r in patches]
    # Дверь и окно рисуются последними, порог чуть заходит на траву.
    return [
        *shapes,
        planet.stand(*house, [(-12, 2), (-12, 16)], 8, BERRY),
        planet.stand(*house, [(9, 14), (19, 14), (19, 24), (9, 24)], 3, SUN),
    ]


def rgb(color: str) -> tuple[int, int, int]:
    return tuple(bytes.fromhex(color[1:]))  # type: ignore[return-value]


def raster(size: int) -> Image.Image:
    """Картинка нужного размера: рисуется с запасом и уменьшается, поэтому края гладкие."""
    side = max(size * 8, 1024)
    k = side / SIDE
    top, bottom = rgb(SKY_TOP), rgb(SKY_BOTTOM)
    column = Image.new("RGB", (1, side))
    for y in range(side):
        part = y / (side - 1)
        column.putpixel((0, y), tuple(round(a + (b - a) * part) for a, b in zip(top, bottom, strict=True)))
    image = column.resize((side, side)).convert("RGBA")
    draw = ImageDraw.Draw(image)
    for shape in scene(size <= 32):
        points, r = [(x * k, y * k) for x, y in shape.points], shape.radius * k
        if len(points) > 2:
            draw.polygon(points, fill=shape.fill)
        if len(points) > 1:
            draw.line([*points, points[0]], fill=shape.fill, width=max(1, round(2 * r)))
        for x, y in points:
            draw.ellipse((x - r, y - r, x + r, y + r), fill=shape.fill)
    mask = Image.new("L", (side, side))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side - 1, side - 1), CORNER * k, fill=255)
    image.putalpha(mask)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def svg() -> str:
    parts = []
    for shape in scene(small=False):
        if len(shape.points) == 1:
            x, y = shape.points[0]
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{shape.radius:.1f}" fill="{shape.fill}"/>')
        else:
            path = " ".join(f"{x:.1f},{y:.1f}" for x, y in shape.points)
            parts.append(
                f'<polygon points="{path}" fill="{shape.fill}" stroke="{shape.fill}" '
                f'stroke-width="{2 * shape.radius:.1f}" stroke-linejoin="round"/>'
            )
    body = "\n".join(parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIDE} {SIDE}" role="img" aria-label="Петитка">\n'
        f'<defs><linearGradient id="sky" x2="0" y2="1"><stop stop-color="{SKY_TOP}"/>'
        f'<stop offset="1" stop-color="{SKY_BOTTOM}"/></linearGradient></defs>\n'
        f'<rect width="{SIDE}" height="{SIDE}" rx="{CORNER}" fill="url(#sky)"/>\n{body}\n</svg>\n'
    )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "app.svg").write_text(svg(), encoding="utf-8", newline="\n")
    raster(192).save(OUT / "app-192.png", optimize=True)
    frames = [raster(size) for size in ICO_SIZES]
    frames[-1].save(OUT / "app.ico", sizes=[(size, size) for size in ICO_SIZES], append_images=frames[:-1])


if __name__ == "__main__":
    main()
