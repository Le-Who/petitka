"""Собирает лицензии всех библиотек, которые попали в сборку, в один файл."""

from __future__ import annotations

import re
from importlib.metadata import Distribution, distributions
from pathlib import Path

LICENSE_FILE = re.compile(r"(licen[cs]e|copying|copyright|notice|authors)", re.IGNORECASE)
RULE = "=" * 78
# Эти библиотеки не кладут текст лицензии в пакет. Он взят из их репозиториев.
MISSING = Path(__file__).parent / "licenses"


def is_license(path: Path) -> bool:
    return bool(LICENSE_FILE.search(path.name)) and path.suffix.lower() not in {".py", ".pyc", ".pyd", ".dll"}


def _license_name(dist: Distribution) -> str:
    meta = dist.metadata
    if name := meta.get("License-Expression"):
        return name
    classifiers = [c.rsplit(" :: ", 1)[-1] for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    short = (meta.get("License") or "").strip().splitlines()
    return ", ".join(classifiers) or (short[0] if short else "см. текст ниже")


def _homepage(dist: Distribution) -> str:
    urls = dict(entry.split(", ", 1) for entry in dist.metadata.get_all("Project-URL") or [] if ", " in entry)
    named = {key.lower(): url for key, url in urls.items()}
    for key in ("source", "source code", "repository", "homepage", "home"):
        if key in named:
            return named[key]
    return dist.metadata.get("Home-page") or f"https://pypi.org/project/{dist.metadata['Name']}/"


def _section(title: str, facts: list[str], files: list[Path]) -> str:
    texts = [path.read_text(encoding="utf-8", errors="replace").strip() for path in files]
    return "\n\n".join([f"{RULE}\n{title}\n" + "\n".join(facts), *dict.fromkeys(texts)])


def build_notices(app: Path, site: Path, extra: dict[str, tuple[str, list[Path]]]) -> str:
    """Текст с лицензиями: библиотеки из site, файлы интерфейса и extra (название: пояснение и файлы)."""
    sections = [_section(title, [about], files) for title, (about, files) in extra.items()]
    for dist in sorted(distributions(path=[str(site)]), key=lambda d: d.metadata["Name"].lower()):
        files = sorted({Path(str(dist.locate_file(f))) for f in dist.files or [] if is_license(Path(f))})
        name = dist.metadata["Name"]
        texts = [f for f in files if f.is_file()] or [f for f in [MISSING / f"{name}.txt"] if f.is_file()]
        if not texts:
            raise SystemExit(f"Нет текста лицензии для {name}. Положите его в packaging/licenses/{name}.txt")
        facts = [f"Лицензия: {_license_name(dist)}", f"Адрес: {_homepage(dist)}"]
        sections.append(_section(f"{name} {dist.version}", facts, texts))
    for path in sorted((site / "petitka").rglob("*")):
        if path.is_file() and is_license(path):
            name = re.sub(r"-?licen[cs]e", "", path.stem, flags=re.IGNORECASE) or path.parent.name
            sections.append(_section(name, [f"Файлы: {path.parent.relative_to(app).as_posix()}"], [path]))
    head = "Петитка использует свободные программы и библиотеки. Ниже их названия, адреса и тексты лицензий."
    return "\n\n\n".join([head, *sections]) + "\n"
