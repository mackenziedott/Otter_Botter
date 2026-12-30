"""Unit tests for axial hex coordinates, I9-centered labels, and UHP directions."""

import pytest

from otter_bot.hive.coords import (
    DIRECTIONS,
    ORIGIN,
    Hex,
    format_uhp_relative,
    hex_to_label,
    hex_to_offset,
    label_to_hex,
    offset_to_hex,
)


def test_hex_math_and_neighbors() -> None:
    h = Hex(2, -1)
    assert h.s == -1
    assert h + Hex(-1, 2) == Hex(1, 1)
    assert h - Hex(1, 0) == Hex(1, -1)
    assert h.distance(ORIGIN) == 2
    assert len(h.neighbors()) == 6
    assert all(h.distance(n) == 1 for n in h.neighbors())
    assert all(h.neighbor(i) == h.neighbors()[i] for i in range(6))
    assert Hex.from_key(h.to_key()) == h


def test_origin_and_default_grid_labels() -> None:
    assert hex_to_label(ORIGIN) == "I9"
    assert label_to_hex("I9") == ORIGIN
    assert label_to_hex("i9") == ORIGIN
    assert label_to_hex("  j9 ") == Hex(1, 0)
    assert hex_to_label(offset_to_hex(-8, -8)) == "A1"
    assert hex_to_label(offset_to_hex(8, 8)) == "Q17"


def test_bijective_round_trip_including_overflow() -> None:
    for r in range(-30, 31):
        for q in range(-30, 31):
            h = Hex(q, r)
            col, row = hex_to_offset(h)
            assert offset_to_hex(col, row) == h
            label = hex_to_label(h)
            assert label_to_hex(label) == h
            assert label_to_hex(label.lower()) == h


@pytest.mark.parametrize("bad_label", ["", "I", "9", "A1B", "123", "A_1", "--A1"])
def test_label_to_hex_rejects_malformed_labels(bad_label: str) -> None:
    with pytest.raises(ValueError, match="Invalid"):
        label_to_hex(bad_label)


def test_format_uhp_relative_all_six_directions() -> None:
    ref = ORIGIN
    expected = {
        Hex(1, 0): "wQ-",
        Hex(-1, 0): "-wQ",
        Hex(1, -1): "wQ/",
        Hex(-1, 1): "/wQ",
        Hex(0, 1): "wQ\\",
        Hex(0, -1): "\\wQ",
    }
    for d in DIRECTIONS:
        dest = ref + d
        assert format_uhp_relative(dest, ref, "wQ") == expected[d]

    with pytest.raises(ValueError, match="not adjacent"):
        format_uhp_relative(Hex(2, 0), ORIGIN, "wQ")
