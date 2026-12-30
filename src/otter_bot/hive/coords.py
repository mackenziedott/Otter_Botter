"""Axial hex coordinates, I9-centered alphanumeric labels, and UHP directions."""

import re
from dataclasses import dataclass

COL_CENTER = 8  # Column index 8 == 'I' (spans A..Q for 17x17 default grid)
ROW_CENTER = 9  # Row 9 at r=0 (spans 1..17 for 17x17 default grid)

_LABEL_RE = re.compile(r"^(-?[A-Za-z]+)(-?\d+)$")


@dataclass(frozen=True, slots=True, order=True)
class Hex:
    """Pointy-topped axial hex coordinate (q, r) with implicit s = -q - r."""

    q: int
    r: int

    @property
    def s(self) -> int:
        """Third cube coordinate."""
        return -self.q - self.r

    def __add__(self, other: Hex) -> Hex:
        return Hex(self.q + other.q, self.r + other.r)

    def __sub__(self, other: Hex) -> Hex:
        return Hex(self.q - other.q, self.r - other.r)

    def neighbor(self, direction: int) -> Hex:
        """Return the adjacent hex in direction index (0..5 clockwise from East)."""
        return self + DIRECTIONS[direction % 6]

    def neighbors(self) -> tuple[Hex, Hex, Hex, Hex, Hex, Hex]:
        """Return all 6 adjacent hexes in clockwise order starting East."""
        return (
            Hex(self.q + 1, self.r),
            Hex(self.q, self.r + 1),
            Hex(self.q - 1, self.r + 1),
            Hex(self.q - 1, self.r),
            Hex(self.q, self.r - 1),
            Hex(self.q + 1, self.r - 1),
        )

    def distance(self, other: Hex) -> int:
        """Return hex grid distance between self and other."""
        dq = self.q - other.q
        dr = self.r - other.r
        return (abs(dq) + abs(dq + dr) + abs(dr)) // 2

    def to_key(self) -> str:
        """Serialize as compact 'q,r' string key."""
        return f"{self.q},{self.r}"

    @classmethod
    def from_key(cls, key: str) -> Hex:
        """Parse a compact 'q,r' string key."""
        q_str, r_str = key.split(",", 1)
        return cls(int(q_str), int(r_str))


# Clockwise pointy-topped directions starting East (0=E, 1=SE, 2=SW, 3=W, 4=NW, 5=NE).
DIRECTIONS: tuple[Hex, ...] = (
    Hex(1, 0),
    Hex(0, 1),
    Hex(-1, 1),
    Hex(-1, 0),
    Hex(0, -1),
    Hex(1, -1),
)

ORIGIN = Hex(0, 0)

# UHP relative direction formatting from delta = dest - ref.
_UHP_DELTAS: dict[Hex, tuple[str, bool]] = {
    Hex(1, 0): ("-", True),  # ref-
    Hex(-1, 0): ("-", False),  # -ref
    Hex(1, -1): ("/", True),  # ref/
    Hex(-1, 1): ("/", False),  # /ref
    Hex(0, 1): ("\\", True),  # ref\
    Hex(0, -1): ("\\", False),  # \ref
}


def hex_to_offset(h: Hex) -> tuple[int, int]:
    """Convert axial hex coordinates to odd-r offset (col, row)."""
    col = h.q + (h.r - (h.r & 1)) // 2
    row = h.r
    return col, row


def offset_to_hex(col: int, row: int) -> Hex:
    """Convert odd-r offset (col, row) to axial hex coordinates."""
    q = col - (row - (row & 1)) // 2
    r = row
    return Hex(q, r)


def _int_to_col(index: int) -> str:
    """Bijective Excel-style column label with '-A', '-B', ... overflow below 0."""
    if index < 0:
        return "-" + _int_to_col(-index - 1)
    chars: list[str] = []
    n = index
    while True:
        n, rem = divmod(n, 26)
        chars.append(chr(ord("A") + rem))
        if n == 0:
            break
        n -= 1
    return "".join(reversed(chars))


def _col_to_int(label: str) -> int:
    """Inverse of _int_to_col (case-insensitive)."""
    upper = label.upper()
    if upper.startswith("-"):
        rest = upper[1:]
        if not rest or not rest.isalpha() or not rest.isascii():
            raise ValueError(f"Invalid column label: {label!r}")
        return -_col_to_int(rest) - 1
    if not upper or not upper.isalpha() or not upper.isascii():
        raise ValueError(f"Invalid column label: {label!r}")
    value = 0
    for ch in upper:
        value = value * 26 + (ord(ch) - ord("A") + 1)
    return value - 1


def hex_to_label(h: Hex) -> str:
    """Format axial hex coordinates as an I9-centered alphanumeric label."""
    col, row = hex_to_offset(h)
    return f"{_int_to_col(col + COL_CENTER)}{row + ROW_CENTER}"


def label_to_hex(label: str) -> Hex:
    """Parse an I9-centered alphanumeric label (case-insensitive) into a Hex."""
    match = _LABEL_RE.match(label.strip())
    if match is None:
        raise ValueError(f"Invalid hex coordinate label: {label!r}")
    col_str, row_str = match.groups()
    col = _col_to_int(col_str) - COL_CENTER
    row = int(row_str) - ROW_CENTER
    return offset_to_hex(col, row)


def format_uhp_relative(dest: Hex, ref_hex: Hex, ref_code: str) -> str:
    """Format dest relative to adjacent ref_hex using UHP edge notation."""
    delta = dest - ref_hex
    entry = _UHP_DELTAS.get(delta)
    if entry is None:
        raise ValueError(f"{dest} is not adjacent to {ref_hex}")
    symbol, is_suffix = entry
    return f"{ref_code}{symbol}" if is_suffix else f"{symbol}{ref_code}"
