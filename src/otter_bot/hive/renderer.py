"""Pillow 2x-supersampled PNG renderer for Base Hive boards."""

import math
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from otter_bot.hive.coords import ORIGIN, Hex, hex_to_label
from otter_bot.hive.models import Color, GameState, Piece, PieceKind

# Supersampling factor for crisp anti-aliased hex edges and bug icons.
_SCALE = 2
_HEX_RADIUS = 46 * _SCALE
_PADDING = 28 * _SCALE

_BG_COLOR = (30, 33, 38)  # Discord dark slate
_EMPTY_FILL = (43, 47, 54)
_EMPTY_BORDER = (72, 79, 92)
_EMPTY_TEXT = (145, 155, 170)

_WHITE_FILL = (245, 238, 219)  # Classic ivory Hive tile
_WHITE_BORDER = (196, 184, 156)
_WHITE_TEXT = (40, 38, 34)
_WHITE_COORD = (120, 112, 96)

_BLACK_FILL = (44, 47, 52)  # Classic charcoal Hive tile
_BLACK_BORDER = (104, 112, 126)
_BLACK_TEXT = (240, 242, 245)
_BLACK_COORD = (155, 162, 176)

_LAST_DEST_BORDER = (240, 180, 41)  # Gold highlight
_LAST_ORIGIN_BORDER = (180, 140, 60)

_STACK_BG = (232, 93, 74)
_STACK_TEXT = (255, 255, 255)

_BUG_COLORS: dict[PieceKind, tuple[int, int, int]] = {
    PieceKind.QUEEN: (229, 169, 26),
    PieceKind.ANT: (59, 142, 234),
    PieceKind.SPIDER: (160, 105, 58),
    PieceKind.BEETLE: (155, 107, 206),
    PieceKind.GRASSHOPPER: (75, 181, 86),
}

_SQRT3 = math.sqrt(3.0)


def _hex_to_pixel(h: Hex, radius: float) -> tuple[float, float]:
    """Pointy-topped axial hex to 2D pixel center."""
    x = radius * _SQRT3 * (h.q + h.r / 2.0)
    y = radius * 1.5 * h.r
    return x, y


def _hex_polygon(cx: float, cy: float, radius: float) -> list[tuple[float, float]]:
    """Return 6 vertices of a pointy-topped hex centered at (cx, cy)."""
    return [
        (
            cx + radius * math.cos(math.radians(60 * i - 30)),
            cy + radius * math.sin(math.radians(60 * i - 30)),
        )
        for i in range(6)
    ]


def _visible_hexes(state: GameState) -> set[Hex]:
    """All occupied hexes plus a 1-hex empty border (or I9 + neighbors when empty)."""
    if not state.board:
        return {ORIGIN, *ORIGIN.neighbors()}
    visible = set(state.board.keys())
    for pos in state.board:
        visible.update(pos.neighbors())
    return visible


def _draw_bug_icon(
    draw: ImageDraw.ImageDraw,
    kind: PieceKind,
    cx: float,
    cy: float,
    size: float,
    color: tuple[int, int, int],
) -> None:
    """Draw a clean geometric silhouette icon representing each Base Hive bug."""
    w = max(2, int(size * 0.14))
    if kind is PieceKind.QUEEN:
        # Crown / bee body with stripes and wings
        draw.ellipse(
            (cx - size * 0.8, cy - size * 0.35, cx + size * 0.8, cy + size * 0.1),
            outline=color,
            width=w,
        )
        draw.ellipse(
            (cx - size * 0.42, cy - size * 0.55, cx + size * 0.42, cy + size * 0.65), fill=color
        )
        stripe = (30, 26, 20)
        for dy in (-0.1, 0.18, 0.42):
            draw.line(
                (cx - size * 0.35, cy + size * dy, cx + size * 0.35, cy + size * dy),
                fill=stripe,
                width=max(2, w // 2),
            )
    elif kind is PieceKind.ANT:
        # Three segmented ovals + antennae/legs
        draw.ellipse(
            (cx - size * 0.22, cy - size * 0.62, cx + size * 0.22, cy - size * 0.2), fill=color
        )
        draw.ellipse(
            (cx - size * 0.18, cy - size * 0.22, cx + size * 0.18, cy + size * 0.18), fill=color
        )
        draw.ellipse(
            (cx - size * 0.28, cy + size * 0.14, cx + size * 0.28, cy + size * 0.68), fill=color
        )
        for dy in (-0.15, 0.05, 0.25):
            draw.line(
                (
                    cx - size * 0.55,
                    cy + size * (dy + 0.1),
                    cx + size * 0.55,
                    cy + size * (dy + 0.1),
                ),
                fill=color,
                width=max(2, w // 2),
            )
    elif kind is PieceKind.SPIDER:
        # Round body + 8 radiating legs
        draw.ellipse(
            (cx - size * 0.28, cy - size * 0.22, cx + size * 0.28, cy + size * 0.48), fill=color
        )
        draw.ellipse(
            (cx - size * 0.2, cy - size * 0.45, cx + size * 0.2, cy - size * 0.1), fill=color
        )
        for side in (-1, 1):
            for ang in (-0.55, -0.18, 0.18, 0.55):
                x1 = cx + side * size * 0.68
                y1 = cy + size * ang
                draw.line((cx, cy + size * (ang * 0.25), x1, y1), fill=color, width=max(2, w // 2))
    elif kind is PieceKind.BEETLE:
        # Armored carapace shell with center seam and horns
        draw.ellipse(
            (cx - size * 0.48, cy - size * 0.45, cx + size * 0.48, cy + size * 0.58), fill=color
        )
        draw.line(
            (cx, cy - size * 0.45, cx, cy + size * 0.55), fill=(40, 28, 56), width=max(2, w // 2)
        )
        draw.line(
            (cx - size * 0.18, cy - size * 0.42, cx - size * 0.34, cy - size * 0.72),
            fill=color,
            width=w,
        )
        draw.line(
            (cx + size * 0.18, cy - size * 0.42, cx + size * 0.34, cy - size * 0.72),
            fill=color,
            width=w,
        )
    elif kind is PieceKind.GRASSHOPPER:
        # Slender angled body + folded long hind legs
        draw.polygon(
            [
                (cx, cy - size * 0.62),
                (cx + size * 0.22, cy - size * 0.15),
                (cx + size * 0.12, cy + size * 0.62),
                (cx - size * 0.12, cy + size * 0.62),
                (cx - size * 0.22, cy - size * 0.15),
            ],
            fill=color,
        )
        for side in (-1, 1):
            draw.line(
                [
                    (cx + side * size * 0.12, cy + size * 0.05),
                    (cx + side * size * 0.62, cy - size * 0.35),
                    (cx + side * size * 0.42, cy + size * 0.58),
                ],
                fill=color,
                width=max(2, w),
            )


def _draw_centered_text(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int],
) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text((cx - tw / 2 - bbox[0], cy - th / 2 - bbox[1]), text, font=font, fill=fill)


def _draw_tile(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    hex_pos: Hex,
    stack: list[Piece],
    is_last_dest: bool,
    piece_font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    coord_font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    badge_font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> None:
    top = stack[-1]
    if top.color is Color.WHITE:
        fill, border, text_color, coord_color = (
            _WHITE_FILL,
            _WHITE_BORDER,
            _WHITE_TEXT,
            _WHITE_COORD,
        )
    else:
        fill, border, text_color, coord_color = (
            _BLACK_FILL,
            _BLACK_BORDER,
            _BLACK_TEXT,
            _BLACK_COORD,
        )

    outer = _hex_polygon(cx, cy, _HEX_RADIUS - 3 * _SCALE)
    draw.polygon(outer, fill=fill, outline=border, width=3 * _SCALE)

    if is_last_dest:
        highlight = _hex_polygon(cx, cy, _HEX_RADIUS - 4 * _SCALE)
        draw.polygon(highlight, outline=_LAST_DEST_BORDER, width=4 * _SCALE)

    bug_color = _BUG_COLORS[top.kind]
    _draw_bug_icon(draw, top.kind, cx, cy - 12 * _SCALE, 16 * _SCALE, bug_color)
    _draw_centered_text(draw, cx, cy + 12 * _SCALE, top.short_label, piece_font, text_color)
    _draw_centered_text(draw, cx, cy + 27 * _SCALE, hex_to_label(hex_pos), coord_font, coord_color)

    if len(stack) > 1:
        bx = cx + 19 * _SCALE
        by = cy - 22 * _SCALE
        br = 11 * _SCALE
        draw.ellipse(
            (bx - br, by - br, bx + br, by + br),
            fill=_STACK_BG,
            outline=_BG_COLOR,
            width=2 * _SCALE,
        )
        _draw_centered_text(draw, bx, by, f"x{len(stack)}", badge_font, _STACK_TEXT)


def render_board(state: GameState) -> bytes:
    """Render the current Hive board state as a tightly cropped PNG byte string."""
    visible = _visible_hexes(state)
    centers = {pos: _hex_to_pixel(pos, _HEX_RADIUS) for pos in visible}

    min_x = min(x for x, _ in centers.values()) - _HEX_RADIUS - _PADDING
    max_x = max(x for x, _ in centers.values()) + _HEX_RADIUS + _PADDING
    min_y = min(y for _, y in centers.values()) - _HEX_RADIUS - _PADDING
    max_y = max(y for _, y in centers.values()) + _HEX_RADIUS + _PADDING

    width = max(1, math.ceil(max_x - min_x))
    height = max(1, math.ceil(max_y - min_y))

    img = Image.new("RGB", (width, height), _BG_COLOR)
    draw = ImageDraw.Draw(img)

    empty_font = ImageFont.load_default(size=13 * _SCALE)
    piece_font = ImageFont.load_default(size=14 * _SCALE)
    coord_font = ImageFont.load_default(size=10 * _SCALE)
    badge_font = ImageFont.load_default(size=10 * _SCALE)

    last_dest = state.last_move.destination if state.last_move is not None else None
    last_origin = state.last_move.origin if state.last_move is not None else None

    # Draw empty border hexes first.
    for pos in sorted(visible):
        if pos in state.board:
            continue
        cx, cy = centers[pos][0] - min_x, centers[pos][1] - min_y
        poly = _hex_polygon(cx, cy, _HEX_RADIUS - 3 * _SCALE)
        border = _LAST_ORIGIN_BORDER if pos == last_origin else _EMPTY_BORDER
        border_w = 3 * _SCALE if pos == last_origin else 1.5 * _SCALE
        draw.polygon(poly, fill=_EMPTY_FILL, outline=border, width=int(border_w))
        _draw_centered_text(draw, cx, cy, hex_to_label(pos), empty_font, _EMPTY_TEXT)

    # Draw occupied tiles on top.
    for pos in sorted(state.board):
        cx, cy = centers[pos][0] - min_x, centers[pos][1] - min_y
        _draw_tile(
            draw,
            cx,
            cy,
            pos,
            state.board[pos],
            is_last_dest=(pos == last_dest),
            piece_font=piece_font,
            coord_font=coord_font,
            badge_font=badge_font,
        )

    out_size = (max(1, width // _SCALE), max(1, height // _SCALE))
    final_img = img.resize(out_size, Image.Resampling.LANCZOS)
    buf = BytesIO()
    final_img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
