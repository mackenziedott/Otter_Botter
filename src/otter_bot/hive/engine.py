"""Pure Base Hive rules engine, move generator, repetition check, and UHP export."""

from collections import deque

from otter_bot.hive.coords import (
    DIRECTIONS,
    ORIGIN,
    Hex,
    format_uhp_relative,
    hex_to_label,
    label_to_hex,
)
from otter_bot.hive.models import (
    BASE_STARTING_COUNTS,
    Color,
    GameState,
    GameStatus,
    Move,
    MoveRecord,
    Piece,
    PieceKind,
)

QUEEN_PLACEMENT_DEADLINE_TURN = 4


def _starting_hand(color: Color) -> list[Piece]:
    pieces: list[Piece] = []
    for kind, count in BASE_STARTING_COUNTS.items():
        if kind is PieceKind.QUEEN:
            pieces.append(Piece(color=color, kind=kind, number=0))
        else:
            for num in range(1, count + 1):
                pieces.append(Piece(color=color, kind=kind, number=num))
    return pieces


def new_game_state(tournament: bool = False) -> GameState:
    """Create the initial Base Hive game state."""
    return GameState(
        board={},
        hands={
            Color.WHITE: _starting_hand(Color.WHITE),
            Color.BLACK: _starting_hand(Color.BLACK),
        },
        turn=Color.WHITE,
        ply=0,
        tournament=tournament,
        status=GameStatus.IN_PROGRESS,
        position_counts={},
        last_move=None,
        consecutive_passes=0,
    )


def is_connected(hexes: set[Hex]) -> bool:
    """Return True if the set of occupied hexes forms a single connected component."""
    if len(hexes) <= 1:
        return True
    start = next(iter(hexes))
    visited = {start}
    queue = deque([start])
    while queue:
        cur = queue.popleft()
        for nxt in cur.neighbors():
            if nxt in hexes and nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return len(visited) == len(hexes)


def can_lift_piece(board: dict[Hex, list[Piece]], origin: Hex) -> bool:
    """Enforce the One Hive rule when lifting the top piece from origin."""
    stack = board.get(origin)
    if not stack:
        return False
    if len(stack) > 1:
        return True
    remaining = set(board.keys())
    remaining.discard(origin)
    return is_connected(remaining)


def _board_without_top(board: dict[Hex, list[Piece]], origin: Hex) -> dict[Hex, list[Piece]]:
    rem = {pos: list(stack) for pos, stack in board.items()}
    rem[origin].pop()
    if not rem[origin]:
        del rem[origin]
    return rem


def ground_slide_neighbors(rem: dict[Hex, list[Piece]], pos: Hex) -> list[Hex]:
    """Return valid 1-step ground slides from pos on board rem (moving piece removed).

    Enforces empty destination, sliding gate clearance, and hive contact via XOR:
    exactly one of the two shared adjacent hexes must be occupied.
    """
    results: list[Hex] = []
    for i, direction in enumerate(DIRECTIONS):
        dest = pos + direction
        if dest in rem:
            continue
        left = pos + DIRECTIONS[(i - 1) % 6]
        right = pos + DIRECTIONS[(i + 1) % 6]
        if (left in rem) != (right in rem):
            results.append(dest)
    return results


def queen_moves(rem: dict[Hex, list[Piece]], origin: Hex) -> set[Hex]:
    return set(ground_slide_neighbors(rem, origin))


def ant_moves(rem: dict[Hex, list[Piece]], origin: Hex) -> set[Hex]:
    visited = {origin}
    queue = deque([origin])
    while queue:
        cur = queue.popleft()
        for nxt in ground_slide_neighbors(rem, cur):
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    visited.discard(origin)
    return visited


def spider_moves(rem: dict[Hex, list[Piece]], origin: Hex) -> set[Hex]:
    destinations: set[Hex] = set()

    def _dfs(cur: Hex, depth: int, path: set[Hex]) -> None:
        if depth == 3:
            destinations.add(cur)
            return
        for nxt in ground_slide_neighbors(rem, cur):
            if nxt not in path:
                path.add(nxt)
                _dfs(nxt, depth + 1, path)
                path.remove(nxt)

    _dfs(origin, 0, {origin})
    return destinations


def grasshopper_moves(board: dict[Hex, list[Piece]], origin: Hex) -> set[Hex]:
    destinations: set[Hex] = set()
    for direction in DIRECTIONS:
        cur = origin + direction
        jumped = 0
        while cur in board:
            jumped += 1
            cur = cur + direction
        if jumped >= 1:
            destinations.add(cur)
    return destinations


def beetle_moves(rem: dict[Hex, list[Piece]], origin: Hex) -> set[Hex]:
    h_from = len(rem.get(origin, ()))
    destinations: set[Hex] = set()
    for i, direction in enumerate(DIRECTIONS):
        dest = origin + direction
        h_to = len(rem.get(dest, ()))
        left = origin + DIRECTIONS[(i - 1) % 6]
        right = origin + DIRECTIONS[(i + 1) % 6]
        h_left = len(rem.get(left, ()))
        h_right = len(rem.get(right, ()))

        # Ground-to-ground requires maintaining contact with the hive.
        if h_from == 0 and h_to == 0 and h_left == 0 and h_right == 0:
            continue
        # 3D gate rule: blocked if both shoulders stand strictly taller than max(from, to).
        if min(h_left, h_right) > max(h_from, h_to):
            continue
        destinations.add(dest)
    return destinations


def _placement_squares(state: GameState) -> set[Hex]:
    if state.ply == 0:
        return {ORIGIN}
    if state.ply == 1:
        return set(ORIGIN.neighbors())

    candidates: set[Hex] = set()
    for pos in state.board:
        for nxt in pos.neighbors():
            if nxt not in state.board:
                candidates.add(nxt)

    color = state.turn
    opponent = color.opponent
    valid: set[Hex] = set()
    for sq in candidates:
        touches_friendly = False
        touches_opponent = False
        for nxt in sq.neighbors():
            stack = state.board.get(nxt)
            if not stack:
                continue
            top_color = stack[-1].color
            if top_color is color:
                touches_friendly = True
            elif top_color is opponent:
                touches_opponent = True
                break
        if touches_friendly and not touches_opponent:
            valid.add(sq)
    return valid


def _next_hand_pieces(state: GameState) -> list[Piece]:
    """Return one canonical unplayed piece per kind (lowest available number)."""
    hand = state.hands[state.turn]
    by_kind: dict[PieceKind, Piece] = {}
    for piece in sorted(hand):
        if piece.kind not in by_kind:
            by_kind[piece.kind] = piece

    queen = Piece(color=state.turn, kind=PieceKind.QUEEN, number=0)
    turn_num = state.turn_number()

    # Tournament rule: no Queen on turn 1.
    if state.tournament and turn_num == 1:
        by_kind.pop(PieceKind.QUEEN, None)

    # Mandatory Queen placement by turn 4.
    if turn_num >= QUEEN_PLACEMENT_DEADLINE_TURN and queen in hand:
        return [queen]

    return [by_kind[k] for k in BASE_STARTING_COUNTS if k in by_kind]


def legal_placements(state: GameState) -> list[Move]:
    """Return all legal placement moves for the active player."""
    if not state.hands[state.turn]:
        return []
    squares = sorted(_placement_squares(state))
    if not squares:
        return []
    pieces = _next_hand_pieces(state)
    return [Move(piece=p, destination=sq) for p in pieces for sq in squares]


def legal_piece_movements(state: GameState) -> list[Move]:
    """Return all legal movement moves for the active player's pieces on the board."""
    if not state.queen_placed(state.turn):
        return []
    moves: list[Move] = []
    for origin in sorted(state.board):
        stack = state.board[origin]
        top = stack[-1]
        if top.color is not state.turn:
            continue
        if not can_lift_piece(state.board, origin):
            continue
        rem = _board_without_top(state.board, origin)
        if top.kind is PieceKind.QUEEN:
            dests = queen_moves(rem, origin)
        elif top.kind is PieceKind.ANT:
            dests = ant_moves(rem, origin)
        elif top.kind is PieceKind.SPIDER:
            dests = spider_moves(rem, origin)
        elif top.kind is PieceKind.GRASSHOPPER:
            dests = grasshopper_moves(state.board, origin)
        elif top.kind is PieceKind.BEETLE:
            dests = beetle_moves(rem, origin)
        else:  # pragma: no cover - defensive for future expansions
            dests = set()
        for dest in sorted(dests):
            moves.append(Move(piece=top, destination=dest))
    return moves


def legal_moves(state: GameState) -> list[Move]:
    """Return all legal moves for the active player, or [pass] if none exist."""
    if state.status is not GameStatus.IN_PROGRESS:
        return []
    moves = legal_placements(state) + legal_piece_movements(state)
    return moves if moves else [Move.pass_move()]


def canonical_position_key(state: GameState) -> str:
    """Translation-normalized board + active turn key for threefold repetition detection."""
    if not state.board:
        return f"{state.turn.value}|"
    min_q = min(h.q for h in state.board)
    min_r = min(h.r for h in state.board)
    entries = sorted(
        (h.q - min_q, h.r - min_r, "/".join(p.code for p in stack))
        for h, stack in state.board.items()
    )
    body = ";".join(f"{q},{r}:{codes}" for q, r, codes in entries)
    return f"{state.turn.value}|{body}"


def is_queen_surrounded(board: dict[Hex, list[Piece]], color: Color) -> bool:
    """Return True if color's Queen Bee is on the board and all 6 neighbors are occupied."""
    queen = Piece(color=color, kind=PieceKind.QUEEN, number=0)
    for pos, stack in board.items():
        if queen in stack:
            return all(nxt in board for nxt in pos.neighbors())
    return False


def format_uhp_move(state: GameState, move: Move) -> str:
    """Format a legal move in Universal Hive Protocol (UHP) notation."""
    if move.is_pass or move.piece is None or move.destination is None:
        return "pass"
    dest = move.destination
    if not state.board:
        return move.piece.code

    origin = state.find_piece(move.piece)
    ref_board = _board_without_top(state.board, origin) if origin is not None else state.board

    # Climbing onto an occupied stack references the top piece underneath directly.
    target_stack = ref_board.get(dest)
    if target_stack:
        return f"{move.piece.code} {target_stack[-1].code}"

    for nxt in sorted(dest.neighbors()):
        stack = ref_board.get(nxt)
        if stack:
            return f"{move.piece.code} {format_uhp_relative(dest, nxt, stack[-1].code)}"

    raise ValueError(f"Destination {dest} has no adjacent reference piece on the board")


def _evaluate_terminal_status(state: GameState) -> GameStatus:
    white_surrounded = is_queen_surrounded(state.board, Color.WHITE)
    black_surrounded = is_queen_surrounded(state.board, Color.BLACK)
    if white_surrounded and black_surrounded:
        return GameStatus.DRAW_SIMULTANEOUS
    if black_surrounded:
        return GameStatus.WHITE_WIN
    if white_surrounded:
        return GameStatus.BLACK_WIN
    if state.consecutive_passes >= 2:
        return GameStatus.DRAW_STALEMATE
    pos_key = canonical_position_key(state)
    if state.position_counts.get(pos_key, 0) >= 3:
        return GameStatus.DRAW_REPETITION
    return GameStatus.IN_PROGRESS


def apply_move(state: GameState, move: Move) -> tuple[GameState, MoveRecord]:
    """Validate and apply move, returning the updated GameState and MoveRecord."""
    if state.status is not GameStatus.IN_PROGRESS:
        raise ValueError(f"Cannot apply move when game is {state.status.value}")

    allowed = legal_moves(state)
    if move not in allowed:
        raise ValueError(f"Illegal move: {move.coord_notation()}")

    next_state = state.clone()
    uhp = format_uhp_move(state, move)
    origin: Hex | None = None

    if move.is_pass or move.piece is None or move.destination is None:
        coord_text = "pass"
        next_state.consecutive_passes += 1
        piece_code = None
    else:
        piece = move.piece
        dest = move.destination
        piece_code = piece.code
        origin = next_state.find_piece(piece)
        if origin is None:
            next_state.hands[state.turn].remove(piece)
        else:
            next_state.board[origin].pop()
            if not next_state.board[origin]:
                del next_state.board[origin]
        next_state.board.setdefault(dest, []).append(piece)
        coord_text = move.coord_notation(origin=origin)
        next_state.consecutive_passes = 0

    record = MoveRecord(
        ply=state.ply,
        color=state.turn,
        coord_notation=coord_text,
        uhp_notation=uhp,
        origin=origin,
        destination=move.destination,
        piece_code=piece_code,
    )
    next_state.ply = state.ply + 1
    next_state.turn = state.turn.opponent
    next_state.last_move = record

    pos_key = canonical_position_key(next_state)
    next_state.position_counts[pos_key] = next_state.position_counts.get(pos_key, 0) + 1
    next_state.status = _evaluate_terminal_status(next_state)
    return next_state, record


def piece_matches_input(piece: Piece, raw: str) -> bool:
    """Return True if raw user text identifies piece (code, short label, letter, or name)."""
    token = raw.strip().lower()
    if not token:
        return False
    if token == piece.code.lower() or token == piece.short_label.lower():
        return True
    # Allow bare kind letter, full name, or common shorthand ('ant', 'queen').
    if token == piece.kind.value.lower():
        return True
    if token == piece.kind.display_name.lower():
        return True
    return (piece.kind is PieceKind.QUEEN and token == "queen") or (
        piece.kind is PieceKind.ANT and token == "ant"
    )


def resolve_piece_and_dest(state: GameState, piece_input: str, dest_input: str) -> Move:
    """Resolve user-supplied piece and destination strings into a legal Move."""
    if piece_input.strip().lower() == "pass":
        pass_move = Move.pass_move()
        if pass_move in legal_moves(state):
            return pass_move
        raise ValueError("Pass is only allowed when you have no legal moves.")

    dest = label_to_hex(dest_input)
    allowed = legal_moves(state)
    matches = [
        m for m in allowed if not m.is_pass and m.piece is not None and m.destination == dest
    ]
    if not matches:
        raise ValueError(f"No legal move to {hex_to_label(dest)}.")

    exact = [
        m
        for m in matches
        if m.piece is not None
        and piece_input.strip().lower() in (m.piece.code.lower(), m.piece.short_label.lower())
    ]
    if len(exact) == 1:
        return exact[0]

    fuzzy = [
        m for m in matches if m.piece is not None and piece_matches_input(m.piece, piece_input)
    ]
    if len(fuzzy) == 1:
        return fuzzy[0]
    if len(fuzzy) > 1:
        options = ", ".join(m.piece.short_label for m in fuzzy if m.piece is not None)
        raise ValueError(
            f"Ambiguous piece '{piece_input}' for {hex_to_label(dest)}. Matches: {options}"
        )
    raise ValueError(f"Piece '{piece_input}' cannot legally move to {hex_to_label(dest)}.")


def export_uhp_gamestring(state: GameState, moves: list[MoveRecord]) -> str:
    """Format full match as a standard Universal Hive Protocol GameString."""
    parts = [
        "Base",
        state.status.uhp_state,
        f"{state.turn.display_name}[{state.turn_number()}]",
    ]
    parts.extend(m.uhp_notation for m in moves)
    return ";".join(parts)
