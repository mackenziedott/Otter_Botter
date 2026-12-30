"""Comprehensive unit tests for the Base Hive rules engine."""

import pytest

from otter_bot.hive.coords import ORIGIN, Hex
from otter_bot.hive.engine import (
    ant_moves,
    apply_move,
    beetle_moves,
    can_lift_piece,
    canonical_position_key,
    export_uhp_gamestring,
    grasshopper_moves,
    is_connected,
    legal_moves,
    legal_placements,
    new_game_state,
    queen_moves,
    resolve_piece_and_dest,
    spider_moves,
)
from otter_bot.hive.models import Color, GameState, GameStatus, Move, Piece, PieceKind


def _p(code: str) -> Piece:
    return Piece.from_code(code)


def _state_with(
    board: dict[Hex, list[str]],
    *,
    turn: Color = Color.WHITE,
    ply: int = 8,
    queens_placed: bool = True,
) -> GameState:
    state = new_game_state()
    state.board = {h: [_p(c) for c in stack] for h, stack in board.items()}
    state.turn = turn
    state.ply = ply
    for stack in state.board.values():
        for piece in stack:
            if piece in state.hands[piece.color]:
                state.hands[piece.color].remove(piece)
    if not queens_placed:
        # Ensure queens remain in hand if caller wants pre-queen state.
        for c in (Color.WHITE, Color.BLACK):
            q = Piece(c, PieceKind.QUEEN, 0)
            if q not in state.hands[c]:
                state.hands[c].append(q)
    return state


def test_piece_code_parsing_and_validation() -> None:
    assert _p("wQ").code == "wQ"
    assert _p("wQ").short_label == "Q"
    assert _p("bA3").code == "bA3"
    assert _p("bA3").short_label == "A3"
    for bad in ("", "wQ1", "wA", "wA0", "wA4", "wA²", "xQ", "wZ1"):
        with pytest.raises(ValueError, match=r".+"):
            Piece.from_code(bad)
    assert GameStatus.CANCELLED.uhp_state == "NotStarted"


def test_initial_placements_and_tournament_rule() -> None:
    std = new_game_state(tournament=False)
    std_moves = legal_moves(std)
    assert all(m.destination == ORIGIN for m in std_moves)
    assert {m.piece.kind for m in std_moves if m.piece is not None} == {
        PieceKind.QUEEN,
        PieceKind.ANT,
        PieceKind.SPIDER,
        PieceKind.BEETLE,
        PieceKind.GRASSHOPPER,
    }

    tourn = new_game_state(tournament=True)
    tourn_moves = legal_moves(tourn)
    assert all(m.piece is not None and m.piece.kind is not PieceKind.QUEEN for m in tourn_moves)

    # Ply 1 allows any of the 6 neighbors of I9, still no Queen in tournament mode.
    s1, r1 = apply_move(tourn, Move(_p("wA1"), ORIGIN))
    assert r1.uhp_notation == "wA1"
    assert r1.coord_notation == "wA1 I9"
    p1_moves = legal_placements(s1)
    assert {m.destination for m in p1_moves} == set(ORIGIN.neighbors())
    assert all(m.piece is not None and m.piece.kind is not PieceKind.QUEEN for m in p1_moves)


def test_queen_must_be_placed_by_turn_4_and_cannot_move_before() -> None:
    state = new_game_state()
    state, _ = apply_move(state, Move(_p("wA1"), Hex(0, 0)))
    state, _ = apply_move(state, Move(_p("bA1"), Hex(1, 0)))
    state, _ = apply_move(state, Move(_p("wA2"), Hex(-1, 0)))
    state, _ = apply_move(state, Move(_p("bA2"), Hex(2, 0)))
    state, _ = apply_move(state, Move(_p("wA3"), Hex(-2, 0)))
    state, _ = apply_move(state, Move(_p("bA3"), Hex(3, 0)))
    assert state.turn is Color.WHITE
    assert state.turn_number() == 4
    moves = legal_moves(state)
    assert moves
    assert all(m.piece == _p("wQ") for m in moves)


def test_one_hive_rule_and_beetle_on_stack_always_liftable() -> None:
    line = {
        Hex(0, 0): [_p("wQ")],
        Hex(1, 0): [_p("bQ")],
        Hex(2, 0): [_p("bA1")],
    }
    assert is_connected(set(line))
    assert can_lift_piece(line, Hex(0, 0)) is True
    assert can_lift_piece(line, Hex(1, 0)) is False
    assert can_lift_piece(line, Hex(2, 0)) is True

    stacked = {
        Hex(0, 0): [_p("wQ")],
        Hex(1, 0): [_p("bQ"), _p("wB1")],
        Hex(2, 0): [_p("bA1")],
    }
    assert can_lift_piece(stacked, Hex(1, 0)) is True


def test_queen_ant_spider_grasshopper_and_gate_blocking() -> None:
    # Build a ring with a 1-hex gate gap at (1, 0) between (1, -1) and (0, 1).
    # wQ at (0,0) surrounded by (0,-1), (1,-1), (2,-1), (2,0), (1,1), (0,1).
    # Gap into interior hex (1, 0) is pinched by (1,-1) and (0,1) — wait, check neighbors:
    # From (0,0) -> E=(1,0): left=NE=(1,-1), right=SE=(0,1).
    board = {
        Hex(0, 0): ["wQ"],
        Hex(1, -1): ["bA1"],
        Hex(0, 1): ["bA2"],
        Hex(-1, 0): ["bQ"],
    }
    state = _state_with(board)
    rem = {k: v for k, v in state.board.items() if k != Hex(0, 0)}
    # (1, 0) is blocked by the gate (1,-1) + (0,1), and (-1,0) is occupied.
    assert Hex(1, 0) not in queen_moves(rem, Hex(0, 0))
    assert Hex(1, 0) not in ant_moves(rem, Hex(0, 0))

    # Grasshopper jumps over contiguous line of tiles including stacks.
    gh_board = {
        Hex(0, 0): ["wG1"],
        Hex(1, 0): ["bA1", "wB1"],
        Hex(2, 0): ["bQ"],
    }
    assert grasshopper_moves({k: [_p(c) for c in v] for k, v in gh_board.items()}, Hex(0, 0)) == {
        Hex(3, 0)
    }

    # Spider moves exactly 3 steps along the perimeter without backtracking.
    sp_board = {
        Hex(0, 0): ["wS1"],
        Hex(1, 0): ["wQ"],
        Hex(2, 0): ["bQ"],
    }
    sp_rem = {k: [_p(c) for c in v] for k, v in sp_board.items() if k != Hex(0, 0)}
    sp_dests = spider_moves(sp_rem, Hex(0, 0))
    assert sp_dests == {Hex(2, 1), Hex(3, -1)}


def test_beetle_climbing_and_3d_gate_rule() -> None:
    # Beetle at (0,0) trying to move E to (1,0), shoulders at NE=(1,-1) and SE=(0,1).
    # Height-1 shoulders block ground-to-ground (0->0), but allow climbing onto (1,0) at height 1.
    ground_blocked = {
        Hex(0, 0): ["wB1"],
        Hex(1, -1): ["bA1"],
        Hex(0, 1): ["bA2"],
    }
    rem_gb = {k: [_p(c) for c in v] for k, v in ground_blocked.items() if k != Hex(0, 0)}
    assert Hex(1, 0) not in beetle_moves(rem_gb, Hex(0, 0))

    climb_allowed = {
        Hex(0, 0): ["wB1"],
        Hex(1, 0): ["bQ"],
        Hex(1, -1): ["bA1"],
        Hex(0, 1): ["bA2"],
    }
    rem_ca = {k: [_p(c) for c in v] for k, v in climb_allowed.items() if k != Hex(0, 0)}
    assert Hex(1, 0) in beetle_moves(rem_ca, Hex(0, 0))

    # Height-2 shoulders block climbing onto height-1 stack (min(2,2) > max(0,1)).
    climb_blocked = {
        Hex(0, 0): ["wB1"],
        Hex(1, 0): ["bQ"],
        Hex(1, -1): ["bA1", "wB2"],
        Hex(0, 1): ["bA2", "bB2"],
    }
    rem_cb = {k: [_p(c) for c in v] for k, v in climb_blocked.items() if k != Hex(0, 0)}
    assert Hex(1, 0) not in beetle_moves(rem_cb, Hex(0, 0))


def test_placement_respects_beetle_top_color() -> None:
    # White Beetle sitting atop Black Queen makes the hex count as WHITE for placement!
    state = _state_with(
        {
            Hex(0, 0): ["wQ"],
            Hex(1, 0): ["bQ", "wB1"],
        },
        turn=Color.WHITE,
        ply=6,
    )
    squares = {m.destination for m in legal_placements(state)}
    assert Hex(2, 0) in squares  # Adjacent only to wB1-covered bQ!


def test_win_simultaneous_draw_and_repetition_draw() -> None:
    # White wins by sliding wA1 from (-1, 1) -> (0, 1) to surround Black Queen at (1, 0).
    simple = {
        Hex(1, 0): ["bQ"],
        Hex(0, 0): ["wQ"],
        Hex(1, -1): ["bA1"],
        Hex(2, -1): ["bA2"],
        Hex(2, 0): ["bA3"],
        Hex(1, 1): ["bS1"],
        Hex(-1, 1): ["wA1"],
    }
    s_win = _state_with(simple, turn=Color.WHITE, ply=12)
    finished, rec = apply_move(s_win, Move(_p("wA1"), Hex(0, 1)))
    assert finished.status is GameStatus.WHITE_WIN
    assert rec.uhp_notation.startswith("wA1 ")

    # Simultaneous draw: placing a piece at (0, 1) surrounds both wQ at (0,0) and bQ at (1,0).
    both = {
        Hex(0, 0): ["wQ"],
        Hex(1, 0): ["bQ"],
        Hex(1, -1): ["bA1"],
        Hex(2, -1): ["bA2"],
        Hex(2, 0): ["bA3"],
        Hex(1, 1): ["bS1"],
        Hex(0, -1): ["wS1"],
        Hex(-1, 0): ["wS2"],
        Hex(-1, 1): ["wA1"],
        Hex(-2, 1): ["wA2"],
    }
    s_both = _state_with(both, turn=Color.WHITE, ply=16)
    s_draw, _ = apply_move(s_both, Move(_p("wA2"), Hex(0, 1)))
    assert s_draw.status is GameStatus.DRAW_SIMULTANEOUS

    # Translation-invariant threefold repetition via oscillation.
    osc = _state_with({Hex(0, 0): ["wQ"], Hex(1, 0): ["bQ"]}, turn=Color.WHITE, ply=4)
    osc_k = canonical_position_key(osc)
    osc.position_counts[osc_k] = 1
    osc, _ = apply_move(osc, Move(_p("wQ"), Hex(1, -1)))
    osc, _ = apply_move(osc, Move(_p("bQ"), Hex(2, -1)))  # same relative vector: count == 2
    assert osc.status is GameStatus.IN_PROGRESS
    osc, _ = apply_move(osc, Move(_p("wQ"), Hex(1, 0)))
    osc, _ = apply_move(osc, Move(_p("bQ"), Hex(2, 0)))  # same relative vector: count == 3
    assert osc.status is GameStatus.DRAW_REPETITION


def test_forced_pass_and_stalemate_and_uhp_export() -> None:
    # White has no hand pieces and its only piece (wQ) is trapped by bQ?
    # Surround wQ completely with black pieces; White has empty hand, Black moves -> White passes.
    # Or construct directly via empty hand + completely blocked piece.
    trapped = _state_with(
        {
            Hex(0, 0): ["wQ"],
            Hex(1, 0): ["bQ"],
            Hex(-1, 0): ["bA1"],
            Hex(0, -1): ["bA2"],
            Hex(1, -1): ["bA3"],
            Hex(-1, 1): ["bS1"],
            Hex(0, 1): ["bS2"],
        },
        turn=Color.WHITE,
        ply=22,
    )
    trapped.hands[Color.WHITE] = []
    trapped.hands[Color.BLACK] = []
    assert legal_moves(trapped) == [Move.pass_move()]
    after_pass, pass_rec = apply_move(trapped, Move.pass_move())
    assert pass_rec.uhp_notation == "pass"
    assert after_pass.consecutive_passes == 1

    # Serialization round-trip & UHP export.
    restored = GameState.from_dict(after_pass.to_dict())
    assert restored.board == after_pass.board
    assert restored.hands == after_pass.hands
    assert restored.last_move == pass_rec
    uhp = export_uhp_gamestring(restored, [pass_rec])
    assert uhp.startswith("Base;BlackWins;Black[12];pass")


def test_draw_stalemate_beetle_uhp_stack_and_ambiguity() -> None:
    # True stalemate: neither Queen surrounded, both hands empty, only top piece pinned by One Hive.
    pinned = _state_with(
        {
            Hex(-1, 0): ["wA1", "bB1"],
            Hex(0, 0): ["wQ"],
            Hex(1, 0): ["bQ"],
        },
        turn=Color.WHITE,
        ply=22,
    )
    pinned.hands[Color.WHITE] = []
    pinned.hands[Color.BLACK] = []
    pinned.consecutive_passes = 0
    assert legal_moves(pinned) == [Move.pass_move()]
    after1, rec1 = apply_move(pinned, Move.pass_move())
    assert rec1.uhp_notation == "pass"
    assert after1.status is GameStatus.IN_PROGRESS
    assert after1.consecutive_passes == 1

    # Flip turn on a symmetric pinned state with consecutive_passes=1 -> DRAW_STALEMATE.
    after1.board = {
        Hex(-1, 0): [_p("bA1"), _p("wB1")],
        Hex(0, 0): [_p("bQ")],
        Hex(1, 0): [_p("wQ")],
    }
    after1.turn = Color.BLACK
    assert legal_moves(after1) == [Move.pass_move()]
    after2, _ = apply_move(after1, Move.pass_move())
    assert after2.status is GameStatus.DRAW_STALEMATE

    # Beetle climbing onto occupied hex produces UHP stack notation 'wB1 bQ'.
    climb = _state_with({Hex(0, 0): ["wQ", "wB1"], Hex(1, 0): ["bQ"]}, turn=Color.WHITE, ply=6)
    _, climb_rec = apply_move(climb, Move(_p("wB1"), Hex(1, 0)))
    assert climb_rec.uhp_notation == "wB1 bQ"

    # Ambiguous fuzzy piece input rejected clearly.
    ambig = _state_with(
        {Hex(0, 0): ["wQ"], Hex(1, 0): ["bQ"], Hex(-1, 0): ["wA1"], Hex(-1, 1): ["wA2"]},
        turn=Color.WHITE,
        ply=8,
    )
    with pytest.raises(ValueError, match="Ambiguous piece"):
        resolve_piece_and_dest(ambig, "ant", "I10")


def test_resolve_piece_and_dest_flexible_inputs() -> None:
    state = new_game_state()
    assert resolve_piece_and_dest(state, "wQ", "I9") == Move(_p("wQ"), ORIGIN)
    assert resolve_piece_and_dest(state, "Q", "i9") == Move(_p("wQ"), ORIGIN)
    assert resolve_piece_and_dest(state, "queen", "I9") == Move(_p("wQ"), ORIGIN)
    assert resolve_piece_and_dest(state, "ant", "I9") == Move(_p("wA1"), ORIGIN)
    with pytest.raises(ValueError, match=r"Pass is only allowed"):
        resolve_piece_and_dest(state, "pass", "I9")
    with pytest.raises(ValueError, match="No legal move"):
        resolve_piece_and_dest(state, "wQ", "J9")
