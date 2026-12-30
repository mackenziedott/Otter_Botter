"""Unit tests for the Pillow PNG Hive board renderer."""

from io import BytesIO

from PIL import Image

from otter_bot.hive.coords import ORIGIN, Hex
from otter_bot.hive.engine import apply_move, new_game_state
from otter_bot.hive.models import Move, Piece
from otter_bot.hive.renderer import render_board


def _assert_valid_png(png_bytes: bytes) -> tuple[int, int]:
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(BytesIO(png_bytes)) as img:
        assert img.format == "PNG"
        assert img.width > 100
        assert img.height > 100
        return img.size


def test_render_empty_board() -> None:
    state = new_game_state()
    w, h = _assert_valid_png(render_board(state))
    assert w > 0
    assert h > 0


def test_render_all_bug_types_stack_badge_and_last_move() -> None:
    state = new_game_state()
    state, _ = apply_move(state, Move(Piece.from_code("wQ"), ORIGIN))
    state, _ = apply_move(state, Move(Piece.from_code("bQ"), Hex(1, 0)))
    state, _ = apply_move(state, Move(Piece.from_code("wA1"), Hex(-1, 0)))
    state, _ = apply_move(state, Move(Piece.from_code("bS1"), Hex(2, 0)))
    state, _ = apply_move(state, Move(Piece.from_code("wG1"), Hex(-1, 1)))
    state, _ = apply_move(state, Move(Piece.from_code("bB1"), Hex(2, -1)))
    # Climb beetle onto White Queen (0, 0) so the stack-height badge path executes.
    state, _ = apply_move(state, Move(Piece.from_code("wB1"), Hex(0, -1)))
    state, _ = apply_move(state, Move(Piece.from_code("bG1"), Hex(3, -1)))
    state, _ = apply_move(state, Move(Piece.from_code("wB1"), Hex(0, 0)))

    empty_w, empty_h = _assert_valid_png(render_board(new_game_state()))
    full_w, full_h = _assert_valid_png(render_board(state))
    assert full_w > empty_w or full_h > empty_h
