"""Unit tests for the SQLite FeatureRequestStore."""

from pathlib import Path

import pytest

from otter_bot.hive import HiveStore, new_game_state
from otter_bot.requests import (
    MAX_DETAILS_LENGTH,
    MAX_NOTE_LENGTH,
    MAX_TITLE_LENGTH,
    FeatureRequestStore,
    RequestStatus,
)


def test_crud_filtering_guild_isolation_and_reopen(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "otter_bot.db"
    # Verify peaceful coexistence with HiveStore on the same SQLite database file.
    hive_store = HiveStore(db_path)
    hive_store.create_challenge(
        guild_id=100,
        channel_id=200,
        creator_id=1,
        challenged_user_id=2,
        preferred_color="random",
        tournament=False,
        state=new_game_state(),
    )

    store = FeatureRequestStore(db_path)
    r1 = store.add_request(
        guild_id=100,
        user_id=10,
        username="Alice",
        title="  Add Uno  ",
        details="  Card game in threads  ",
    )
    assert r1.title == "Add Uno"
    assert r1.details == "Card game in threads"
    assert r1.status is RequestStatus.OPEN
    assert r1.admin_note is None

    r2 = store.add_request(
        guild_id=100,
        user_id=20,
        username="   ",
        title="Dark mode board theme",
    )
    assert r2.username == "20"

    # Separate guild request must stay isolated.
    other = store.add_request(guild_id=999, user_id=30, username="Bob", title="Other server idea")
    assert store.get_request(100, other.id) is None

    items, total = store.list_requests(100, status=RequestStatus.OPEN)
    assert total == 2
    assert [r.id for r in items] == [r2.id, r1.id]

    updated = store.update_status(
        100,
        r1.id,
        RequestStatus.PLANNED,
        admin_note="  Great idea for v2  ",
    )
    assert updated is not None
    assert updated.status is RequestStatus.PLANNED
    assert updated.admin_note == "Great idea for v2"

    # Passing admin_note=None preserves the existing note.
    kept = store.update_status(100, r1.id, RequestStatus.DONE)
    assert kept is not None
    assert kept.admin_note == "Great idea for v2"

    # Passing empty string clears the note.
    cleared = store.update_status(100, r1.id, RequestStatus.DECLINED, admin_note="   ")
    assert cleared is not None
    assert cleared.admin_note is None

    # Wrong guild cannot update or delete.
    assert store.update_status(999, r1.id, RequestStatus.OPEN) is None
    assert store.delete_request(999, r1.id) is False

    # Filter checks & limit vs total count.
    declined, declined_total = store.list_requests(100, status=RequestStatus.DECLINED)
    assert declined_total == 1
    assert [r.id for r in declined] == [r1.id]

    limited, all_total = store.list_requests(100, status=None, limit=1)
    assert all_total == 2
    assert len(limited) == 1

    # Reopen from disk and confirm persistence + delete.
    reopened = FeatureRequestStore(db_path)
    loaded = reopened.get_request(100, r2.id)
    assert loaded is not None
    assert loaded.title == "Dark mode board theme"
    assert reopened.delete_request(100, r2.id) is True
    assert reopened.delete_request(100, r2.id) is False
    assert reopened.get_request(100, r2.id) is None


def test_validation_errors(tmp_path: Path) -> None:
    store = FeatureRequestStore(tmp_path / "otter_bot.db")

    with pytest.raises(ValueError, match="empty"):
        store.add_request(guild_id=1, user_id=1, username="A", title="   ")
    with pytest.raises(ValueError, match=str(MAX_TITLE_LENGTH)):
        store.add_request(
            guild_id=1,
            user_id=1,
            username="A",
            title="x" * (MAX_TITLE_LENGTH + 1),
        )
    with pytest.raises(ValueError, match=str(MAX_DETAILS_LENGTH)):
        store.add_request(
            guild_id=1,
            user_id=1,
            username="A",
            title="Valid",
            details="y" * (MAX_DETAILS_LENGTH + 1),
        )

    req = store.add_request(guild_id=1, user_id=1, username="A", title="Valid")
    with pytest.raises(ValueError, match=str(MAX_NOTE_LENGTH)):
        store.update_status(
            1, req.id, RequestStatus.PLANNED, admin_note="n" * (MAX_NOTE_LENGTH + 1)
        )
    with pytest.raises(ValueError, match="limit"):
        store.list_requests(1, limit=0)
    assert store.update_status(1, 9999, RequestStatus.DONE) is None
