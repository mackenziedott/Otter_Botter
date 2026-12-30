"""Unit tests for the SQLite HiveStore persistence layer."""

from pathlib import Path

from otter_bot.hive.coords import ORIGIN, Hex
from otter_bot.hive.engine import apply_move, new_game_state
from otter_bot.hive.models import GameStatus, Move, Piece
from otter_bot.hive.storage import HiveStore


def test_store_challenge_lifecycle_and_reopen_persistence(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "hive.db"
    store = HiveStore(db_path)

    challenge = store.create_challenge(
        guild_id=100,
        channel_id=200,
        creator_id=1,
        challenged_user_id=2,
        preferred_color="white",
        tournament=True,
        state=new_game_state(tournament=True),
    )
    assert challenge.status is GameStatus.PENDING
    assert challenge.tournament is True
    store.set_challenge_message_id(challenge.id, 999)

    active = store.activate_game(
        game_id=challenge.id,
        white_player_id=1,
        black_player_id=2,
        thread_id=300,
        board_message_id=400,
        state=new_game_state(tournament=True),
    )
    assert active.status is GameStatus.IN_PROGRESS
    assert store.get_game_by_thread(300) is not None

    s1, r1 = apply_move(active.state, Move(Piece.from_code("wA1"), ORIGIN))
    s2, r2 = apply_move(s1, Move(Piece.from_code("bA1"), Hex(1, 0)))
    store.set_draw_offer(active.id, 1)
    updated = store.record_turn(game_id=active.id, new_state=s2, move_records=[r1, r2])
    assert updated.draw_offered_by is None
    assert updated.state.ply == 2

    # Re-open SQLite file in a brand-new HiveStore instance.
    reopened = HiveStore(db_path)
    loaded = reopened.get_game(active.id)
    assert loaded is not None
    assert loaded.state.ply == 2
    assert len(reopened.list_moves(active.id)) == 2
    assert len(reopened.list_active_games(100)) == 1
    assert len(reopened.list_active_games(100, user_id=2)) == 1
    assert len(reopened.list_active_games(100, user_id=999)) == 0


def test_store_stats_leaderboard_and_cancel(tmp_path: Path) -> None:
    store = HiveStore(tmp_path / "hive.db")

    # Cancelled challenge must not count in stats.
    c = store.create_challenge(
        guild_id=1,
        channel_id=10,
        creator_id=11,
        challenged_user_id=None,
        preferred_color="random",
        tournament=False,
        state=new_game_state(),
    )
    cancelled = store.cancel_challenge(c.id)
    assert cancelled is not None
    assert cancelled.status is GameStatus.CANCELLED

    # Player 11 beats Player 22 once, then draws Player 22 once.
    g1 = store.create_challenge(
        guild_id=1,
        channel_id=10,
        creator_id=11,
        challenged_user_id=22,
        preferred_color="white",
        tournament=False,
        state=new_game_state(),
    )
    store.activate_game(
        game_id=g1.id,
        white_player_id=11,
        black_player_id=22,
        thread_id=101,
        board_message_id=201,
        state=new_game_state(),
    )
    store.finish_game(game_id=g1.id, status=GameStatus.WHITE_WIN, state=new_game_state())

    g2 = store.create_challenge(
        guild_id=1,
        channel_id=10,
        creator_id=11,
        challenged_user_id=22,
        preferred_color="black",
        tournament=False,
        state=new_game_state(),
    )
    store.activate_game(
        game_id=g2.id,
        white_player_id=22,
        black_player_id=11,
        thread_id=102,
        board_message_id=202,
        state=new_game_state(),
    )
    store.finish_game(game_id=g2.id, status=GameStatus.DRAW_AGREEMENT, state=new_game_state())

    p11 = store.get_player_stats(1, 11)
    assert (p11.wins, p11.losses, p11.draws) == (1, 0, 1)
    assert p11.games_played == 2
    assert p11.win_rate == 50.0

    lb = store.get_leaderboard(1)
    assert [s.user_id for s in lb] == [11, 22]
    assert store.get_player_stats(1, 999).games_played == 0

    # Atomic cancel_challenge refuses already-finished or active games.
    assert store.cancel_challenge(g1.id) is None
    assert store.cancel_challenge(99999) is None
