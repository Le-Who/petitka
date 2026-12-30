"""База механик честно показывает, что известно и откуда."""

import importlib.util
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT / "src" / "petitka" / "data" / "mechanics.json").read_text(encoding="utf-8"))
FACTS = BASE["facts"]
MODULES = {"neighbors", "kitchen", "travel", "collections", "flowers", "farm", "time", "import"}
STATUSES = {"confirmed", "reported", "disputed", "unknown"}
KINDS = {"official", "guide", "wiki", "datamined", "community", "beta"}


def _publishers(fact: dict) -> set[str]:
    """Две страницы одного сайта считаются одним источником, бета не считается."""
    return {urlsplit(source["url"]).netloc for source in fact["sources"] if source["kind"] != "beta"}


def _document() -> str:
    spec = importlib.util.spec_from_file_location("build_mechanics_doc", ROOT / "tools" / "build_mechanics_doc.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.render(BASE)


def test_ids_are_unique():
    ids = [fact["id"] for fact in FACTS]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("fact", FACTS, ids=lambda fact: fact["id"])
def test_fact_is_complete(fact):
    assert set(fact) == {"id", "module", "title", "text", "status", "value", "sources", "note"}
    assert fact["module"] in MODULES
    assert fact["status"] in STATUSES
    assert re.search("[а-яё]", fact["title"]) and re.search("[а-яё]", fact["text"])
    assert not re.search("[—–!]", fact["title"] + fact["text"] + fact["note"])
    assert fact["sources"]
    for source in fact["sources"]:
        assert urlsplit(source["url"]).scheme == "https"
        assert source["title"]
        assert source["kind"] in KINDS
        assert source["date"] is None or date.fromisoformat(source["date"]) <= date.fromisoformat(BASE["checked"])


@pytest.mark.parametrize("fact", [f for f in FACTS if f["status"] == "confirmed"], ids=lambda fact: fact["id"])
def test_confirmed_needs_official_or_two_independent_sources(fact):
    official = any(source["kind"] == "official" for source in fact["sources"])
    assert official or len(_publishers(fact)) >= 2


@pytest.mark.parametrize("fact", [f for f in FACTS if f["status"] == "disputed"], ids=lambda fact: fact["id"])
def test_disputed_explains_what_the_app_does(fact):
    assert fact["note"]


@pytest.mark.parametrize("fact", [f for f in FACTS if f["status"] == "unknown"], ids=lambda fact: fact["id"])
def test_unknown_gives_no_value(fact):
    assert fact["value"] is None


def test_every_module_has_facts():
    assert {fact["module"] for fact in FACTS} == MODULES


def test_document_matches_the_base():
    assert (ROOT / "docs" / "mechanics.md").read_text(encoding="utf-8") == _document()
