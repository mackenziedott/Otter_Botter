"""Core data models and JSON serialization for Base Hive."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from otter_bot.hive.coords import Hex, hex_to_label


class Color(StrEnum):
    """Player color."""

    WHITE = "w"
    BLACK = "b"

    @property
    def opponent(self) -> Color:
        return Color.BLACK if self is Color.WHITE else Color.WHITE

    @property
    def display_name(self) -> str:
        return "White" if self is Color.WHITE else "Black"


class PieceKind(StrEnum):
    """Base Hive piece types."""

    QUEEN = "Q"
    ANT = "A"
    SPIDER = "S"
    BEETLE = "B"
    GRASSHOPPER = "G"

    @property
    def display_name(self) -> str:
        return _KIND_NAMES[self]

    @property
    def starting_count(self) -> int:
        return BASE_STARTING_COUNTS[self]


BASE_STARTING_COUNTS: dict[PieceKind, int] = {
    PieceKind.QUEEN: 1,
    PieceKind.ANT: 3,
    PieceKind.SPIDER: 2,
    PieceKind.BEETLE: 2,
    PieceKind.GRASSHOPPER: 3,
}

_KIND_NAMES: dict[PieceKind, str] = {
    PieceKind.QUEEN: "Queen Bee",
    PieceKind.ANT: "Soldier Ant",
    PieceKind.SPIDER: "Spider",
    PieceKind.BEETLE: "Beetle",
    PieceKind.GRASSHOPPER: "Grasshopper",
}


@dataclass(frozen=True, slots=True, order=True)
class Piece:
    """A single Hive tile. Queen uses number=0 ('wQ'); others use 1..N ('wA1')."""

    color: Color
    kind: PieceKind
    number: int = 0

    @property
    def code(self) -> str:
        if self.kind is PieceKind.QUEEN:
            return f"{self.color.value}{self.kind.value}"
        return f"{self.color.value}{self.kind.value}{self.number}"

    @property
    def short_label(self) -> str:
        """Colorless piece label for rendering on a tile (e.g. 'Q', 'A1')."""
        if self.kind is PieceKind.QUEEN:
            return self.kind.value
        return f"{self.kind.value}{self.number}"

    @classmethod
    def from_code(cls, code: str) -> Piece:
        """Parse a canonical piece code such as 'wQ' or 'bA2'."""
        stripped = code.strip()
        if len(stripped) < 2:
            raise ValueError(f"Invalid piece code: {code!r}")
        color = Color(stripped[0].lower())
        kind = PieceKind(stripped[1].upper())
        suffix = stripped[2:]
        if kind is PieceKind.QUEEN:
            if suffix:
                raise ValueError(f"Queen piece code must not have a number: {code!r}")
            return cls(color=color, kind=kind, number=0)
        if not (suffix.isascii() and suffix.isdigit()) or int(suffix) <= 0:
            raise ValueError(f"Piece code must include positive number: {code!r}")
        num = int(suffix)
        if num > kind.starting_count:
            raise ValueError(f"Piece number out of range for {kind.display_name}: {code!r}")
        return cls(color=color, kind=kind, number=num)


@dataclass(frozen=True, slots=True)
class Move:
    """A placement, movement, or forced pass."""

    piece: Piece | None
    destination: Hex | None
    is_pass: bool = False

    @classmethod
    def pass_move(cls) -> Move:
        return cls(piece=None, destination=None, is_pass=True)

    def coord_notation(self, origin: Hex | None = None) -> str:
        if self.is_pass or self.piece is None or self.destination is None:
            return "pass"
        dest_label = hex_to_label(self.destination)
        if origin is None:
            return f"{self.piece.code} {dest_label}"
        return f"{self.piece.code} {hex_to_label(origin)}->{dest_label}"


class GameStatus(StrEnum):
    """Lifecycle and terminal states of a Hive match."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    WHITE_WIN = "white_win"
    BLACK_WIN = "black_win"
    DRAW_SIMULTANEOUS = "draw_simultaneous"
    DRAW_REPETITION = "draw_repetition"
    DRAW_STALEMATE = "draw_stalemate"
    DRAW_AGREEMENT = "draw_agreement"
    WHITE_RESIGN = "white_resign"
    BLACK_RESIGN = "black_resign"
    CANCELLED = "cancelled"

    @property
    def is_finished(self) -> bool:
        return self not in (GameStatus.PENDING, GameStatus.IN_PROGRESS)

    @property
    def winner_color(self) -> Color | None:
        if self in (GameStatus.WHITE_WIN, GameStatus.BLACK_RESIGN):
            return Color.WHITE
        if self in (GameStatus.BLACK_WIN, GameStatus.WHITE_RESIGN):
            return Color.BLACK
        return None

    @property
    def is_draw(self) -> bool:
        return self in (
            GameStatus.DRAW_SIMULTANEOUS,
            GameStatus.DRAW_REPETITION,
            GameStatus.DRAW_STALEMATE,
            GameStatus.DRAW_AGREEMENT,
        )

    @property
    def uhp_state(self) -> str:
        if self in (GameStatus.PENDING, GameStatus.CANCELLED):
            return "NotStarted"
        if self is GameStatus.IN_PROGRESS:
            return "InProgress"
        if self.winner_color is Color.WHITE:
            return "WhiteWins"
        if self.winner_color is Color.BLACK:
            return "BlackWins"
        return "Draw"

    @property
    def summary_text(self) -> str:
        labels = {
            GameStatus.PENDING: "Waiting for opponent",
            GameStatus.IN_PROGRESS: "In progress",
            GameStatus.WHITE_WIN: "White wins (Black Queen surrounded)",
            GameStatus.BLACK_WIN: "Black wins (White Queen surrounded)",
            GameStatus.DRAW_SIMULTANEOUS: "Draw (both Queens surrounded simultaneously)",
            GameStatus.DRAW_REPETITION: "Draw (threefold repetition)",
            GameStatus.DRAW_STALEMATE: "Draw (mutual stalemate — consecutive passes)",
            GameStatus.DRAW_AGREEMENT: "Draw (by agreement)",
            GameStatus.WHITE_RESIGN: "Black wins (White resigned)",
            GameStatus.BLACK_RESIGN: "White wins (Black resigned)",
            GameStatus.CANCELLED: "Cancelled",
        }
        return labels[self]


@dataclass(frozen=True, slots=True)
class MoveRecord:
    """Recorded move persisted in SQLite and kept as last_move in GameState."""

    ply: int
    color: Color
    coord_notation: str
    uhp_notation: str
    origin: Hex | None = None
    destination: Hex | None = None
    piece_code: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ply": self.ply,
            "color": self.color.value,
            "coord_notation": self.coord_notation,
            "uhp_notation": self.uhp_notation,
            "origin": [self.origin.q, self.origin.r] if self.origin is not None else None,
            "destination": (
                [self.destination.q, self.destination.r] if self.destination is not None else None
            ),
            "piece_code": self.piece_code,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MoveRecord:
        origin_raw = data.get("origin")
        dest_raw = data.get("destination")
        return cls(
            ply=int(data["ply"]),
            color=Color(data["color"]),
            coord_notation=str(data["coord_notation"]),
            uhp_notation=str(data["uhp_notation"]),
            origin=Hex(int(origin_raw[0]), int(origin_raw[1])) if origin_raw is not None else None,
            destination=Hex(int(dest_raw[0]), int(dest_raw[1])) if dest_raw is not None else None,
            piece_code=data.get("piece_code"),
        )


@dataclass(slots=True)
class GameState:
    """Complete serializable state of a Base Hive game."""

    board: dict[Hex, list[Piece]]
    hands: dict[Color, list[Piece]]
    turn: Color = Color.WHITE
    ply: int = 0
    tournament: bool = False
    status: GameStatus = GameStatus.IN_PROGRESS
    position_counts: dict[str, int] = field(default_factory=dict)
    last_move: MoveRecord | None = None
    consecutive_passes: int = 0

    def clone(self) -> GameState:
        """Return a deep copy of mutable collections."""
        return GameState(
            board={pos: list(stack) for pos, stack in self.board.items()},
            hands={color: list(pieces) for color, pieces in self.hands.items()},
            turn=self.turn,
            ply=self.ply,
            tournament=self.tournament,
            status=self.status,
            position_counts=dict(self.position_counts),
            last_move=self.last_move,
            consecutive_passes=self.consecutive_passes,
        )

    def find_piece(self, piece: Piece) -> Hex | None:
        """Return the hex containing piece (anywhere in a stack), or None if in hand."""
        for pos, stack in self.board.items():
            if piece in stack:
                return pos
        return None

    def top_piece(self, pos: Hex) -> Piece | None:
        """Return the topmost piece at pos, or None if empty."""
        stack = self.board.get(pos)
        return stack[-1] if stack else None

    def queen_placed(self, color: Color) -> bool:
        """Return True if color's Queen Bee is currently on the board."""
        queen = Piece(color=color, kind=PieceKind.QUEEN, number=0)
        return queen not in self.hands[color]

    def turn_number(self) -> int:
        """Return the 1-indexed turn number for the active player."""
        return (self.ply // 2) + 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "board": {pos.to_key(): [p.code for p in stack] for pos, stack in self.board.items()},
            "hands": {
                color.value: [p.code for p in pieces] for color, pieces in self.hands.items()
            },
            "turn": self.turn.value,
            "ply": self.ply,
            "tournament": self.tournament,
            "status": self.status.value,
            "position_counts": dict(self.position_counts),
            "last_move": self.last_move.to_dict() if self.last_move is not None else None,
            "consecutive_passes": self.consecutive_passes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GameState:
        board = {
            Hex.from_key(k): [Piece.from_code(code) for code in codes]
            for k, codes in data["board"].items()
        }
        hands = {
            Color(color_str): [Piece.from_code(code) for code in codes]
            for color_str, codes in data["hands"].items()
        }
        last_move_raw = data.get("last_move")
        return cls(
            board=board,
            hands=hands,
            turn=Color(data["turn"]),
            ply=int(data["ply"]),
            tournament=bool(data.get("tournament", False)),
            status=GameStatus(data["status"]),
            position_counts={str(k): int(v) for k, v in data.get("position_counts", {}).items()},
            last_move=MoveRecord.from_dict(last_move_raw) if last_move_raw is not None else None,
            consecutive_passes=int(data.get("consecutive_passes", 0)),
        )
