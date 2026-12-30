"""Собирает docs/mechanics.md из базы механик: `python tools/build_mechanics_doc.py`."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "petitka" / "data" / "mechanics.json"
TARGET = ROOT / "docs" / "mechanics.md"

MODULES = {
    "time": "Время",
    "neighbors": "Соседи и совместные ужины",
    "kitchen": "Кухня и продажи",
    "travel": "Астровояж",
    "collections": "Коллекции",
    "flowers": "Цветы",
    "farm": "Ферма",
    "import": "Перенос данных",
}
STATUSES = {
    "confirmed": "подтверждено",
    "reported": "один источник",
    "disputed": "источники спорят",
    "unknown": "неизвестно",
}
INTRO = """# Механики Petit Planet: что известно

Проверено {checked}, {game}. Этот файл собран из `src/petitka/data/mechanics.json`, правьте JSON и запускайте
`python tools/build_mechanics_doc.py`.

- **подтверждено**: есть официальный источник или хотя бы два независимых источника о релизе;
- **один источник**: об этом пишет одно место, проверить не по чему;
- **источники спорят**: источники о релизе называют разное;
- **неизвестно**: надёжного ответа никто не опубликовал.

Если в факте подтверждена только часть, это сказано в разделе «Где источники расходятся» или в примечаниях.

| Раздел | Фактов | Подтверждено | Один источник | Спорят | Неизвестно |
|---|---|---|---|---|---|
"""


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def _links(fact: dict) -> str:
    return "<br>".join(f"[{_cell(source['title'])}]({source['url']})" for source in fact["sources"])


def _notes(facts: list[dict]) -> list[str]:
    return [f"- **{fact['title']}** (`{fact['id']}`). {fact['note']}" for fact in facts]


def render(base: dict) -> str:
    """Возвращает документ на русском: сводка, таблица на каждый раздел, расхождения и примечания."""
    by_module = {module: [fact for fact in base["facts"] if fact["module"] == module] for module in MODULES}
    lines = [INTRO.format(**base).rstrip("\n")]
    for module, facts in by_module.items():
        counts = " | ".join(str(sum(fact["status"] == status for fact in facts)) for status in STATUSES)
        lines.append(f"| {MODULES[module]} | {len(facts)} | {counts} |")
    for module, facts in by_module.items():
        lines += ["", f"## {MODULES[module]}", "", "| Статус | Факт | Источники |", "|---|---|---|"]
        lines += [
            f"| {STATUSES[fact['status']]} | **{_cell(fact['title'])}**<br>{_cell(fact['text'])} | {_links(fact)} |"
            for fact in facts
        ]
    disputed = [fact for fact in base["facts"] if fact["status"] == "disputed"]
    noted = [fact for fact in base["facts"] if fact["status"] != "disputed" and fact["note"]]
    lines += ["", "## Где источники расходятся", "", *_notes(disputed)]
    lines += ["", "## Примечания к остальным фактам", "", *_notes(noted)]
    return "\n".join(lines) + "\n"


def main() -> None:
    base = json.loads(SOURCE.read_text(encoding="utf-8"))
    TARGET.parent.mkdir(exist_ok=True)
    TARGET.write_text(render(base), encoding="utf-8", newline="\n")
    print(f"{TARGET.relative_to(ROOT)}: фактов {len(base['facts'])}")


if __name__ == "__main__":
    main()
