"""SQLite persistence layer for user-submitted feature requests."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

MAX_TITLE_LENGTH = 120
MAX_DETAILS_LENGTH = 1000
MAX_NOTE_LENGTH = 500

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS feature_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    username TEXT NOT NULL,
    title TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    admin_note TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_feature_requests_guild_status
    ON feature_requests(guild_id, status, id DESC);
"""


class RequestStatus(StrEnum):
    """Review status for a submitted feature request."""

    OPEN = "open"
    PLANNED = "planned"
    DONE = "done"
    DECLINED = "declined"

    @property
    def display_name(self) -> str:
        return self.value.capitalize()

    @property
    def badge(self) -> str:
        badges = {
            RequestStatus.OPEN: "🆕",
            RequestStatus.PLANNED: "📌",
            RequestStatus.DONE: "✅",
            RequestStatus.DECLINED: "🚫",
        }
        return badges[self]


@dataclass(frozen=True, slots=True)
class FeatureRequest:
    """Hydrated feature request row from SQLite."""

    id: int
    guild_id: int
    user_id: int
    username: str
    title: str
    details: str
    status: RequestStatus
    admin_note: str | None
    created_at: str
    updated_at: str


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _row_to_request(row: sqlite3.Row) -> FeatureRequest:
    return FeatureRequest(
        id=int(row["id"]),
        guild_id=int(row["guild_id"]),
        user_id=int(row["user_id"]),
        username=str(row["username"]),
        title=str(row["title"]),
        details=str(row["details"]),
        status=RequestStatus(row["status"]),
        admin_note=row["admin_note"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


class FeatureRequestStore:
    """SQLite-backed store for server feature requests (shares the bot's DB file)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA_SQL)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def add_request(
        self,
        *,
        guild_id: int,
        user_id: int,
        username: str,
        title: str,
        details: str = "",
    ) -> FeatureRequest:
        """Validate and insert a new open feature request."""
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Feature request title cannot be empty.")
        if len(clean_title) > MAX_TITLE_LENGTH:
            raise ValueError(f"Title must be at most {MAX_TITLE_LENGTH} characters.")

        clean_details = details.strip()
        if len(clean_details) > MAX_DETAILS_LENGTH:
            raise ValueError(f"Details must be at most {MAX_DETAILS_LENGTH} characters.")

        clean_username = username.strip() or str(user_id)
        now = _utcnow_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO feature_requests (
                    guild_id, user_id, username, title, details, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    guild_id,
                    user_id,
                    clean_username,
                    clean_title,
                    clean_details,
                    RequestStatus.OPEN.value,
                    now,
                    now,
                ),
            )
            request_id = int(cur.lastrowid) if cur.lastrowid is not None else 0
            row = conn.execute(
                "SELECT * FROM feature_requests WHERE id = ?",
                (request_id,),
            ).fetchone()
        assert row is not None
        return _row_to_request(row)

    def get_request(self, guild_id: int, request_id: int) -> FeatureRequest | None:
        """Fetch a single feature request scoped to guild_id."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM feature_requests WHERE guild_id = ? AND id = ?",
                (guild_id, request_id),
            ).fetchone()
        return _row_to_request(row) if row is not None else None

    def list_requests(
        self,
        guild_id: int,
        *,
        status: RequestStatus | None = None,
        limit: int = 20,
    ) -> tuple[list[FeatureRequest], int]:
        """Return (requests, total_count) for guild_id ordered newest-first."""
        if limit < 1:
            raise ValueError("limit must be a positive integer.")
        with self._connect() as conn:
            if status is None:
                total_row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM feature_requests WHERE guild_id = ?",
                    (guild_id,),
                ).fetchone()
                rows = conn.execute(
                    """
                    SELECT * FROM feature_requests
                    WHERE guild_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (guild_id, limit),
                ).fetchall()
            else:
                total_row = conn.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM feature_requests
                    WHERE guild_id = ? AND status = ?
                    """,
                    (guild_id, status.value),
                ).fetchone()
                rows = conn.execute(
                    """
                    SELECT * FROM feature_requests
                    WHERE guild_id = ? AND status = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (guild_id, status.value, limit),
                ).fetchall()
        total = int(total_row["cnt"]) if total_row is not None else 0
        return [_row_to_request(row) for row in rows], total

    def update_status(
        self,
        guild_id: int,
        request_id: int,
        status: RequestStatus,
        *,
        admin_note: str | None = None,
    ) -> FeatureRequest | None:
        """Update status (and optionally admin_note; empty string clears the note)."""
        now = _utcnow_iso()
        if admin_note is not None:
            clean_note = admin_note.strip()
            if len(clean_note) > MAX_NOTE_LENGTH:
                raise ValueError(f"Admin note must be at most {MAX_NOTE_LENGTH} characters.")
            stored_note: str | None = clean_note if clean_note else None
            update_note = True
        else:
            stored_note = None
            update_note = False

        with self._connect() as conn:
            if update_note:
                cur = conn.execute(
                    """
                    UPDATE feature_requests
                    SET status = ?, admin_note = ?, updated_at = ?
                    WHERE guild_id = ? AND id = ?
                    """,
                    (status.value, stored_note, now, guild_id, request_id),
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE feature_requests
                    SET status = ?, updated_at = ?
                    WHERE guild_id = ? AND id = ?
                    """,
                    (status.value, now, guild_id, request_id),
                )
            if cur.rowcount != 1:
                return None
            row = conn.execute(
                "SELECT * FROM feature_requests WHERE guild_id = ? AND id = ?",
                (guild_id, request_id),
            ).fetchone()
        return _row_to_request(row) if row is not None else None

    def delete_request(self, guild_id: int, request_id: int) -> bool:
        """Delete a feature request scoped to guild_id. Returns True if a row was deleted."""
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM feature_requests WHERE guild_id = ? AND id = ?",
                (guild_id, request_id),
            )
        return cur.rowcount > 0
