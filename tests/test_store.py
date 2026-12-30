"""Хранилище: неизвестное не равно нулю, любую правку можно отменить, копия переносится целиком."""

import pytest

from petitka.store import BackupError, Store


@pytest.fixture
def store():
    made = Store(":memory:")
    yield made
    made.close()


def put(store, item, qty, label="правка"):
    with store.change(label) as change:
        change.put("stock", item, {"qty": qty})
    return change.id


def test_missing_record_is_unknown_and_zero_is_zero(store):
    put(store, "crop.1", 0)
    assert store.get("stock", "crop.1").data["qty"] == 0
    assert store.get("stock", "crop.2") is None


def test_undo_returns_previous_values_for_the_whole_change(store):
    put(store, "crop.1", 5)
    with store.change("импорт", "screenshot") as change:
        change.put("stock", "crop.1", {"qty": 7})
        change.put("stock", "crop.2", {"qty": 3})
    store.undo(change.id)
    assert store.get("stock", "crop.1").data["qty"] == 5
    assert store.get("stock", "crop.2") is None


def test_undo_keeps_values_that_were_corrected_later(store):
    first = put(store, "crop.1", 5)
    put(store, "crop.1", 9)
    result = store.undo(first)
    assert store.get("stock", "crop.1").data["qty"] == 9
    assert result["kept"] == [{"kind": "stock", "key": "crop.1"}]


def test_second_undo_changes_nothing(store):
    put(store, "crop.1", 5)
    change = put(store, "crop.1", 6)
    store.undo(change)
    assert store.undo(change)["status"] == "already"
    assert store.get("stock", "crop.1").data["qty"] == 5


def test_failed_change_leaves_old_data(store):
    put(store, "crop.1", 5)
    with pytest.raises(RuntimeError), store.change("сбой") as change:
        change.put("stock", "crop.1", {"qty": 1})
        raise RuntimeError
    assert store.get("stock", "crop.1").data["qty"] == 5
    assert [row["label"] for row in store.history()] == ["правка"]


def test_data_survives_restart(tmp_path):
    first = Store(tmp_path / "p.sqlite3")
    put(first, "crop.1", 5)
    first.close()
    second = Store(tmp_path / "p.sqlite3")
    assert second.get("stock", "crop.1").data["qty"] == 5
    second.close()


def test_backup_moves_everything_to_another_computer(tmp_path, store):
    with store.change("снимок", "screenshot", observed_at="2026-12-29T10:00:00+00:00") as change:
        change.put("stock", "crop.1", {"qty": 5}, confidence=0.7)
    copy = store.backup(tmp_path / "копия.petitka").read_bytes()
    other = Store(tmp_path / "other.sqlite3")
    put(other, "crop.9", 1)
    result = other.restore(copy)
    record = other.get("stock", "crop.1")
    assert (record.data["qty"], record.observed_at, record.source, record.confidence) == (5, "2026-12-29T10:00:00+00:00", "screenshot", 0.7)
    assert other.get("stock", "crop.9") is None
    other.undo(result["change"])
    assert other.get("stock", "crop.9").data["qty"] == 1
    other.close()


@pytest.mark.parametrize("content", [b"", b"not a zip", b"PK\x03\x04broken"])
def test_broken_backup_is_refused_and_changes_nothing(store, content):
    put(store, "crop.1", 5)
    with pytest.raises(BackupError):
        store.restore(content)
    assert store.get("stock", "crop.1").data["qty"] == 5
