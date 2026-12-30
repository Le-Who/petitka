"""Общие заготовки: приложение с настоящим справочником, пустой папкой данных и остановленными часами."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from petitka.app import App

NOON = datetime(2026, 12, 30, 11, 0, tzinfo=UTC)  # 12:00 на европейском сервере, зима, день


@pytest.fixture
def app(tmp_path):
    core = App(tmp_path, now=lambda: NOON)
    yield core
    core.close()
