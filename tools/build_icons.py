"""Собирает спрайт интерфейсных иконок из набора Phosphor (MIT).

Запуск: python tools/build_icons.py <папка @phosphor-icons/core>. Список имён лежит здесь же.
"""

import re
import sys
from pathlib import Path

OUT = Path(__file__).parents[1] / "src" / "petitka" / "web" / "vendor" / "icons.svg"
# Мелкие управляющие знаки берутся в жирном начертании, остальные в двухцветном.
BOLD = """
check x plus minus arrow-left arrow-right arrow-up arrow-down arrow-counter-clockwise arrows-clockwise caret-right
caret-left caret-down caret-up magnifying-glass dots-three arrow-square-out corners-out list dots-six-vertical equals
""".split()
# Силуэты для картинки планеты: имя в спрайте получает окончание -fill.
FILL = "tree tree-evergreen house-simple flower-tulip sun moon".split()
DUOTONE = """
acorn anchor app-window archive armchair arrows-left-right avocado backpack bag bag-simple barn barricade basket bell
bell-ringing bicycle binoculars bird boat book-open book-open-text bookmark-simple books bowl-food bowl-steam bread
bug bug-beetle butterfly cake calendar-blank calendar-check calendar-star camera camera-rotate campfire car-profile
carrot cat chart-line-up chats-circle chat-circle-dots chat-teardrop-dots check-circle check-fat check-square checks
cheese cherries chef-hat circle circle-dashed clipboard-text clock clock-countdown cloud cloud-arrow-down cloud-moon
cloud-rain cloud-snow cloud-sun coffee coin coins compass confetti cooking-pot copy couch crop crosshair crown
crown-simple cube cursor-click database diamond dog door door-open dress drop drop-half drop-simple egg eraser eye
eye-slash farm feather file-arrow-down file-zip film-strip fire fish fish-simple flag flag-banner flask flower
flower-lotus flower-tulip folder-open footprints fork-knife funnel game-controller gear-six gift grains graph
grid-four grid-nine hammer hand-coins hand-heart hand-tap handbag handshake hard-drives heart heart-half
heart-straight hourglass-medium house house-line house-simple image image-square images info island jar key keyboard
knife lamp leaf lifebuoy lighthouse lightbulb lightning link list-checks list-magnifying-glass lock-key lock-simple
lock-simple-open magic-wand map-pin map-pin-line map-trifold medal microphone monitor moon moon-stars mountains note note-pencil
notebook notepad orange orange-slice package paint-brush palette path paw-print pencil-simple pepper
picture-in-picture planet plant play potted-plant prohibit push-pin push-pin-slash puzzle-piece question rainbow
rainbow-cloud receipt repeat rocket rocket-launch rows sailboat scales scan scissors seal-check seal-question
seal-warning selection shield-check shirt-folded shooting-star shopping-bag shopping-bag-open shopping-cart-simple
shovel shower shrimp shuffle sidebar signpost sliders-horizontal smiley smiley-meh smiley-sad smiley-wink snowflake
sparkle spinner-gap spiral square square-half squares-four stack stack-simple star star-four star-half storefront sun
sun-dim sun-horizon swap t-shirt table tag target tent text-aa thermometer-cold thumbs-up ticket timer toolbox tote
trash tray tree tree-evergreen tree-palm tree-structure treasure-chest trend-down trend-up trophy umbrella
upload-simple user-circle user-circle-plus user-focus user-plus users users-three video-camera wall wallet warning
warning-circle waves wifi-high wifi-slash wind wine wrench x-circle download-simple floppy-disk export
""".split()


def main() -> int:
    root, parts, missing = Path(sys.argv[1]) / "assets", [], []
    for names, weight in ((BOLD, "bold"), (DUOTONE, "duotone"), (FILL, "fill")):
        for name in names:
            source = root / weight / f"{name}-{weight}.svg"
            if not source.is_file():
                missing.append(name)
                continue
            body = re.search(r"<svg[^>]*>(.*)</svg>", source.read_text(encoding="utf-8"), re.S).group(1)
            shown = f"{name}-fill" if weight == "fill" else name
            parts.append(f'<symbol id="{shown}" viewBox="0 0 256 256" fill="currentColor">{body}</symbol>')
    OUT.write_text('<svg xmlns="http://www.w3.org/2000/svg">' + "\n".join(parts) + "</svg>\n", encoding="utf-8", newline="\n")
    print(len(parts), "иконок,", OUT.stat().st_size // 1024, "КБ; нет в наборе:", " ".join(missing) or "все найдены")
    return 0


if __name__ == "__main__":
    sys.exit(main())
