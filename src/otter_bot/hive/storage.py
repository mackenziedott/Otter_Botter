"""SQLite persistence layer for Hive games, move history, and player stats."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from otter_bot.hive.coords import Hex
from otter_bot.hive.models import Color, GameState, GameStatus, MoveRecord

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    thread_id INTEGER UNIQUE,
    board_message_id INTEGER,
    challenge_message_id INTEGER,
    creator_id INTEGER NOT NULL,
    white_player_id INTEGER,
    black_player_id INTEGER,
    challenged_user_id INTEGER,
    preferred_color TEXT,
    tournament INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    draw_offered_by INTEGER,
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS moves (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    ply INTEGER NOT NULL,
    color TEXT NOT NULL,
    piece_code TEXT,
    origin_q INTEGER,
    origin_r INTEGER,
    dest_q INTEGER,
    dest_r INTEGER,
    coord_notation TEXT NOT NULL,
    uhp_notation TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(game_id, ply)
);

CREATE INDEX IF NOT EXISTS idx_games_guild_status ON games(guild_id, status);
CREATE INDEX IF NOT EXISTS idx_games_thread ON games(thread_id);
CREATE INDEX IF NOT EXISTS idx_moves_game ON moves(game_id, ply);
"""


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True, slots=True)
class StoredGame:
    """Hydrated game row from SQLite."""

    id: int
    guild_id: int
    channel_id: int
    thread_id: int | None
    board_message_id: int | None
    challenge_message_id: int | None
    creator_id: int
    white_player_id: int | None
    black_player_id: int | None
    challenged_user_id: int | None
    preferred_color: str | None
    tournament: bool
    status: GameStatus
    draw_offered_by: int | None
    state: GameState
    created_at: str
    updated_at: str

    def player_id_for(self, color: Color) -> int | None:
        return self.white_player_id if color is Color.WHITE else self.black_player_id

    def color_for_user(self, user_id: int) -> Color | None:
        if user_id == self.white_player_id:
            return Color.WHITE
        if user_id == self.black_player_id:
            return Color.BLACK
        return None

    def is_participant(self, user_id: int) -> bool:
        return user_id in (self.white_player_id, self.black_player_id)

    @property
    def active_player_id(self) -> int | None:
        return self.player_id_for(self.state.turn)


@dataclass(frozen=True, slots=True)
class PlayerStats:
    """Aggregated W/L/D stats for a Discord user inside a guild."""

    user_id: int
    wins: int = 0
    losses: int = 0
    draws: int = 0

    @property
    def games_played(self) -> int:
        return self.wins + self.losses + self.draws

    @property
    def win_rate(self) -> float:
        return (self.wins / self.games_played) * 100.0 if self.games_played > 0 else 0.0


def _row_to_game(row: sqlite3.Row) -> StoredGame:
    return StoredGame(
        id=int(row["id"]),
        guild_id=int(row["guild_id"]),
        channel_id=int(row["channel_id"]),
        thread_id=int(row["thread_id"]) if row["thread_id"] is not None else None,
        board_message_id=(
            int(row["board_message_id"]) if row["board_message_id"] is not None else None
        ),
        challenge_message_id=(
            int(row["challenge_message_id"]) if row["challenge_message_id"] is not None else None
        ),
        creator_id=int(row["creator_id"]),
        white_player_id=(
            int(row["white_player_id"]) if row["white_player_id"] is not None else None
        ),
        black_player_id=(
            int(row["black_player_id"]) if row["black_player_id"] is not None else None
        ),
        challenged_user_id=(
            int(row["challenged_user_id"]) if row["challenged_user_id"] is not None else None
        ),
        preferred_color=row["preferred_color"],
        tournament=bool(row["tournament"]),
        status=GameStatus(row["status"]),
        draw_offered_by=(
            int(row["draw_offered_by"]) if row["draw_offered_by"] is not None else None
        ),
        state=GameState.from_dict(json.loads(row["state_json"])),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _row_to_move(row: sqlite3.Row) -> MoveRecord:
    origin = (
        Hex(int(row["origin_q"]), int(row["origin_r"]))
        if row["origin_q"] is not None and row["origin_r"] is not None
        else None
    )
    destination = (
        Hex(int(row["dest_q"]), int(row["dest_r"]))
        if row["dest_q"] is not None and row["dest_r"] is not None
        else None
    )
    return MoveRecord(
        ply=int(row["ply"]),
        color=Color(row["color"]),
        coord_notation=str(row["coord_notation"]),
        uhp_notation=str(row["uhp_notation"]),
        origin=origin,
        destination=destination,
        piece_code=row["piece_code"],
    )


class HiveStore:
    """SQLite-backed store for Hive challenges, active games, moves, and stats."""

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

    def create_challenge(
        self,
        *,
        guild_id: int,
        channel_id: int,
        creator_id: int,
        challenged_user_id: int | None,
        preferred_color: str,
        tournament: bool,
        state: GameState,
    ) -> StoredGame:
        """Create a pending direct challenge or open lobby game."""
        now = _utcnow_iso()
        pending_state = state.clone()
        pending_state.status = GameStatus.PENDING
        state_json = json.dumps(pending_state.to_dict())
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO games (
                    guild_id, channel_id, creator_id, challenged_user_id,
                    preferred_color, tournament, status, state_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    guild_id,
                    channel_id,
                    creator_id,
                    challenged_user_id,
                    preferred_color,
                    int(tournament),
                    GameStatus.PENDING.value,
                    state_json,
                    now,
                    now,
                ),
            )
            game_id = int(cur.lastrowid) if cur.lastrowid is not None else 0
            row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        assert row is not None
        return _row_to_game(row)

    def set_challenge_message_id(self, game_id: int, message_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE games SET challenge_message_id = ?, updated_at = ? WHERE id = ?",
                (message_id, _utcnow_iso(), game_id),
            )

    def get_game(self, game_id: int) -> StoredGame | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        return _row_to_game(row) if row is not None else None

    def get_game_by_thread(self, thread_id: int) -> StoredGame | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM games WHERE thread_id = ?", (thread_id,)).fetchone()
        return _row_to_game(row) if row is not None else None

    def activate_game(
        self,
        *,
        game_id: int,
        white_player_id: int,
        black_player_id: int,
        thread_id: int,
        board_message_id: int,
        state: GameState,
    ) -> StoredGame:
        """Transition a pending challenge to an active game inside a thread."""
        active_state = state.clone()
        active_state.status = GameStatus.IN_PROGRESS
        now = _utcnow_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE games
                SET white_player_id = ?,
                    black_player_id = ?,
                    thread_id = ?,
                    board_message_id = ?,
                    status = ?,
                    draw_offered_by = NULL,
                    state_json = ?,
                    updated_at = ?
                WHERE id = ? AND status = ?
                """,
                (
                    white_player_id,
                    black_player_id,
                    thread_id,
                    board_message_id,
                    GameStatus.IN_PROGRESS.value,
                    json.dumps(active_state.to_dict()),
                    now,
                    game_id,
                    GameStatus.PENDING.value,
                ),
            )
            if cur.rowcount != 1:
                raise RuntimeError(f"Game {game_id} is not in pending state")
            row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        assert row is not None
        return _row_to_game(row)

    def record_turn(
        self,
        *,
        game_id: int,
        new_state: GameState,
        move_records: list[MoveRecord],
    ) -> StoredGame:
        """Atomically persist the updated state and one or more move records (e.g. auto-pass)."""
        now = _utcnow_iso()
        with self._connect() as conn:
            for record in move_records:
                conn.execute(
                    """
                    INSERT INTO moves (
                        game_id, ply, color, piece_code,
                        origin_q, origin_r, dest_q, dest_r,
                        coord_notation, uhp_notation, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        game_id,
                        record.ply,
                        record.color.value,
                        record.piece_code,
                        record.origin.q if record.origin is not None else None,
                        record.origin.r if record.origin is not None else None,
                        record.destination.q if record.destination is not None else None,
                        record.destination.r if record.destination is not None else None,
                        record.coord_notation,
                        record.uhp_notation,
                        now,
                    ),
                )
            cur = conn.execute(
                """
                UPDATE games
                SET status = ?,
                    draw_offered_by = NULL,
                    state_json = ?,
                    updated_at = ?
                WHERE id = ? AND status = ?
                """,
                (
                    new_state.status.value,
                    json.dumps(new_state.to_dict()),
                    now,
                    game_id,
                    GameStatus.IN_PROGRESS.value,
                ),
            )
            if cur.rowcount != 1:
                raise RuntimeError(f"Game {game_id} is no longer in progress")
            row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        assert row is not None
        return _row_to_game(row)

    def set_draw_offer(self, game_id: int, user_id: int | None) -> StoredGame:
        with self._connect() as conn:
            conn.execute(
                "UPDATE games SET draw_offered_by = ?, updated_at = ? WHERE id = ?",
                (user_id, _utcnow_iso(), game_id),
            )
            row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        assert row is not None
        return _row_to_game(row)

    def finish_game(
        self,
        *,
        game_id: int,
        status: GameStatus,
        state: GameState,
    ) -> StoredGame:
        """Mark a game finished (e.g. resignation, mutual draw, cancelled challenge)."""
        updated = state.clone()
        updated.status = status
        now = _utcnow_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE games
                SET status = ?,
                    draw_offered_by = NULL,
                    state_json = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (status.value, json.dumps(updated.to_dict()), now, game_id),
            )
            row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        assert row is not None
        return _row_to_game(row)

    def cancel_challenge(self, game_id: int) -> StoredGame | None:
        now = _utcnow_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT state_json FROM games WHERE id = ? AND status = ?",
                (game_id, GameStatus.PENDING.value),
            ).fetchone()
            if row is None:
                return None
            state = GameState.from_dict(json.loads(row["state_json"]))
            state.status = GameStatus.CANCELLED
            conn.execute(
                """
                UPDATE games
                SET status = ?, draw_offered_by = NULL, state_json = ?, updated_at = ?
                WHERE id = ? AND status = ?
                """,
                (
                    GameStatus.CANCELLED.value,
                    json.dumps(state.to_dict()),
                    now,
                    game_id,
                    GameStatus.PENDING.value,
                ),
            )
            updated = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        return _row_to_game(updated) if updated is not None else None

    def list_moves(self, game_id: int) -> list[MoveRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM moves WHERE game_id = ? ORDER BY ply ASC",
                (game_id,),
            ).fetchall()
        return [_row_to_move(row) for row in rows]

    def list_active_games(
        self,
        guild_id: int,
        user_id: int | None = None,
    ) -> list[StoredGame]:
        """List in-progress games in a guild, optionally filtered to a participant."""
        with self._connect() as conn:
            if user_id is None:
                rows = conn.execute(
                    """
                    SELECT * FROM games
                    WHERE guild_id = ? AND status = ?
                    ORDER BY updated_at DESC, id DESC
                    """,
                    (guild_id, GameStatus.IN_PROGRESS.value),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM games
                    WHERE guild_id = ? AND status = ?
                      AND (white_player_id = ? OR black_player_id = ?)
                    ORDER BY updated_at DESC, id DESC
                    """,
                    (guild_id, GameStatus.IN_PROGRESS.value, user_id, user_id),
                ).fetchall()
        return [_row_to_game(row) for row in rows]

    def _compute_all_stats(self, guild_id: int) -> dict[int, PlayerStats]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT white_player_id, black_player_id, status
                FROM games
                WHERE guild_id = ?
                  AND status NOT IN (?, ?, ?)
                """,
                (
                    guild_id,
                    GameStatus.PENDING.value,
                    GameStatus.IN_PROGRESS.value,
                    GameStatus.CANCELLED.value,
                ),
            ).fetchall()

        totals: dict[int, list[int]] = {}  # user_id -> [wins, losses, draws]
        for row in rows:
            white_id = row["white_player_id"]
            black_id = row["black_player_id"]
            if white_id is None or black_id is None:
                continue
            status = GameStatus(row["status"])
            totals.setdefault(int(white_id), [0, 0, 0])
            totals.setdefault(int(black_id), [0, 0, 0])
            if status.winner_color is Color.WHITE:
                totals[int(white_id)][0] += 1
                totals[int(black_id)][1] += 1
            elif status.winner_color is Color.BLACK:
                totals[int(black_id)][0] += 1
                totals[int(white_id)][1] += 1
            elif status.is_draw:
                totals[int(white_id)][2] += 1
                totals[int(black_id)][2] += 1

        return {
            uid: PlayerStats(user_id=uid, wins=w, losses=losses, draws=d)
            for uid, (w, losses, d) in totals.items()
        }

    def get_player_stats(self, guild_id: int, user_id: int) -> PlayerStats:
        return self._compute_all_stats(guild_id).get(user_id, PlayerStats(user_id=user_id))

    def get_leaderboard(self, guild_id: int, limit: int = 10) -> list[PlayerStats]:
        all_stats = list(self._compute_all_stats(guild_id).values())
        all_stats.sort(key=lambda s: (s.wins, s.win_rate, -s.losses, s.draws), reverse=True)
        return all_stats[:limit]
