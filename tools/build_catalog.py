"""Обновляет снимок справочника в репозитории: `uv run python tools/build_catalog.py`."""

import gzip
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from petitka.catalog_build import build, dumps  # noqa: E402

snapshot = build(lambda text, part: print(f"{part:4.0%} {text}"))
raw = dumps(snapshot)
target = ROOT / "src" / "petitka" / "data" / "catalog.json.gz"
target.write_bytes(gzip.compress(raw, 9, mtime=0))
slots = [slot for item in snapshot["items"].values() if "dish" in item for slot in item["dish"]["slots"]]
print(snapshot["meta"]["counts"], f"{len(raw) / 1e6:.1f} МБ → {target.stat().st_size / 1e6:.2f} МБ")
print("слотов блюд:", len(slots), "| полный список ингредиентов:", sum(slot["exact"] for slot in slots))
for slot in slots:
    if not slot["exact"]:
        print("  неполный:", slot["label"], slot["classes"], slot["grade"], len(slot["fits"]), "из", slot["count"])
