"""Discord embed and message formatting helpers for Hive."""

import discord

from otter_bot.hive.coords import hex_to_label
from otter_bot.hive.engine import export_uhp_gamestring
from otter_bot.hive.models import (
    BASE_STARTING_COUNTS,
    Color,
    GameStatus,
    MoveRecord,
    Piece,
    PieceKind,
)
from otter_bot.hive.storage import PlayerStats, StoredGame

HIVE_EMBED_COLOR = 0xE5A91A  # Warm Hive gold
HIVE_DONE_COLOR = 0x5B8C5A
HIVE_CANCEL_COLOR = 0x6E7681


def board_filename(game: StoredGame) -> str:
    """Cache-busting attachment filename keyed by game ID and ply."""
    return f"hive_g{game.id}_t{game.state.ply}.png"


def format_hand(pieces: list[Piece]) -> str:
    """Summarize remaining pieces in hand (e.g. 'Qx1 · Ax3 · Sx2 · Bx2 · Gx3')."""
    if not pieces:
        return "*(none left)*"
    counts: dict[PieceKind, int] = {}
    for p in pieces:
        counts[p.kind] = counts.get(p.kind, 0) + 1
    parts = [f"`{k.value}x{counts[k]}`" for k in BASE_STARTING_COUNTS if k in counts]
    return " · ".join(parts)


def format_stacks(game: StoredGame) -> str | None:
    """Format top-to-bottom breakdown of any stacks of height > 1."""
    lines: list[str] = []
    for pos in sorted(game.state.board):
        stack = game.state.board[pos]
        if len(stack) > 1:
            top_down = " ↑ ".join(f"`{p.code}`" for p in reversed(stack))
            lines.append(f"**{hex_to_label(pos)}** (x{len(stack)}): {top_down}")
    return "\n".join(lines) if lines else None


def build_challenge_embed(game: StoredGame) -> discord.Embed:
    """Embed for a pending, cancelled, or started Hive challenge message."""
    rules_label = "Tournament (no Queen turn 1)" if game.tournament else "Standard Base Hive"
    color_pref = (game.preferred_color or "random").capitalize()

    if game.status is GameStatus.CANCELLED:
        embed = discord.Embed(
            title=f"Hive Challenge #{game.id} — Cancelled",
            description="This challenge was declined or cancelled.",
            color=HIVE_CANCEL_COLOR,
        )
        return embed

    if game.status is GameStatus.IN_PROGRESS:
        thread_link = f"<#{game.thread_id}>" if game.thread_id else "the game thread"
        embed = discord.Embed(
            title=f"Hive Game #{game.id} — Started!",
            description=(
                f"⬜ White: <@{game.white_player_id}>\n"
                f"⬛ Black: <@{game.black_player_id}>\n"
                f"Rules: {rules_label}\n\n"
                f"Play in {thread_link}!"
            ),
            color=HIVE_DONE_COLOR,
        )
        return embed

    if game.challenged_user_id is not None:
        desc = (
            f"<@{game.creator_id}> challenged <@{game.challenged_user_id}> to **Hive**!\n"
            f"Rules: {rules_label}\n"
            f"Challenger color preference: **{color_pref}**"
        )
    else:
        desc = (
            f"<@{game.creator_id}> opened a **Hive** lobby! Anyone can join.\n"
            f"Rules: {rules_label}\n"
            f"Creator color preference: **{color_pref}**"
        )

    return discord.Embed(
        title=f"Hive Challenge #{game.id}",
        description=desc,
        color=HIVE_EMBED_COLOR,
    )


def build_board_embed(game: StoredGame) -> discord.Embed:
    """Embed paired with the rendered PNG board inside a game thread."""
    state = game.state
    suffix = " [Tournament]" if game.tournament else ""
    title = f"Hive Game #{game.id}{suffix}"

    if game.status.is_finished:
        embed_color = HIVE_DONE_COLOR
        winner_color = game.status.winner_color
        if winner_color is not None:
            winner_id = game.player_id_for(winner_color)
            status_line = f"**Game Over:** {game.status.summary_text} — <@{winner_id}>!"
        else:
            status_line = f"**Game Over:** {game.status.summary_text}"
    else:
        embed_color = HIVE_EMBED_COLOR
        active_id = game.active_player_id
        turn_emoji = "⬜" if state.turn is Color.WHITE else "⬛"
        turn_num = state.turn_number()
        status_line = (
            f"{turn_emoji} **{state.turn.display_name}'s turn** (Turn {turn_num}) — <@{active_id}>"
        )
        if state.tournament and turn_num == 1:
            status_line += "\n*Tournament rule: Queen cannot be placed on turn 1.*"
        elif turn_num >= 4 and not state.queen_placed(state.turn):
            status_line += "\n*Mandatory: you must place your Queen Bee this turn!*"

    embed = discord.Embed(
        title=title,
        description=status_line,
        color=embed_color,
    )
    embed.add_field(
        name="⬜ White",
        value=f"<@{game.white_player_id}>\nHand: {format_hand(state.hands[Color.WHITE])}",
        inline=True,
    )
    embed.add_field(
        name="⬛ Black",
        value=f"<@{game.black_player_id}>\nHand: {format_hand(state.hands[Color.BLACK])}",
        inline=True,
    )

    if state.last_move is not None:
        embed.add_field(
            name="Last Move",
            value=f"`{state.last_move.coord_notation}` (UHP: `{state.last_move.uhp_notation}`)",
            inline=False,
        )

    stacks_text = format_stacks(game)
    if stacks_text is not None:
        embed.add_field(name="Stacks (top → bottom)", value=stacks_text, inline=False)

    if game.draw_offered_by is not None and not game.status.is_finished:
        embed.add_field(
            name="Draw Offered",
            value=(
                f"<@{game.draw_offered_by}> offered a draw. Opponent can Accept or Decline below."
            ),
            inline=False,
        )

    embed.set_image(url=f"attachment://{board_filename(game)}")
    embed.set_footer(text="I9-centered hex grid • Use Make Move button or /hive move")
    return embed


def format_move_log_line(game: StoredGame, applied_records: list[MoveRecord]) -> str:
    """Concise 1-line turn summary posted in the thread to ping the next player."""
    parts: list[str] = []
    for rec in applied_records:
        player_id = game.player_id_for(rec.color)
        emoji = "⬜" if rec.color is Color.WHITE else "⬛"
        if rec.coord_notation == "pass":
            parts.append(f"{emoji} <@{player_id}> had no legal moves and **passed**")
        else:
            parts.append(f"{emoji} <@{player_id}> played `{rec.coord_notation}`")

    summary = " • ".join(parts)
    if game.status.is_finished:
        winner_color = game.status.winner_color
        if winner_color is not None:
            winner_id = game.player_id_for(winner_color)
            return f"{summary}\n🏁 **{game.status.summary_text}** — GG <@{winner_id}>!"
        return f"{summary}\n🏁 **{game.status.summary_text}** — GG!"

    next_id = game.active_player_id
    return f"{summary} → <@{next_id}>, your turn ({game.state.turn.display_name})!"


def build_stats_embed(
    user: discord.abc.User | None,
    stats: PlayerStats | None,
    leaderboard: list[PlayerStats] | None,
) -> discord.Embed:
    """Format either individual player stats or the guild leaderboard."""
    if user is not None and stats is not None:
        embed = discord.Embed(
            title=f"Hive Stats — {user.display_name}",
            color=HIVE_EMBED_COLOR,
        )
        embed.add_field(name="Wins", value=str(stats.wins), inline=True)
        embed.add_field(name="Losses", value=str(stats.losses), inline=True)
        embed.add_field(name="Draws", value=str(stats.draws), inline=True)
        embed.add_field(
            name="Games Played",
            value=f"{stats.games_played} ({stats.win_rate:.1f}% win rate)",
            inline=False,
        )
        return embed

    if not leaderboard:
        return discord.Embed(
            title="Hive Leaderboard",
            description="No completed Hive games recorded yet. Start one with `/hive new`!",
            color=HIVE_EMBED_COLOR,
        )

    lines = [
        f"**{idx}.** <@{s.user_id}> — **{s.wins}W** / {s.losses}L / {s.draws}D ({s.win_rate:.0f}%)"
        for idx, s in enumerate(leaderboard, start=1)
    ]
    return discord.Embed(
        title="Hive Leaderboard",
        description="\n".join(lines),
        color=HIVE_EMBED_COLOR,
    )


def build_games_embed(games: list[StoredGame], *, mine_only: bool) -> discord.Embed:
    """List active games with thread links."""
    title = "Your Active Hive Games" if mine_only else "Active Hive Games"
    if not games:
        return discord.Embed(
            title=title,
            description="No active games found. Start one with `/hive new`!",
            color=HIVE_EMBED_COLOR,
        )

    lines: list[str] = []
    for g in games:
        link = f"<#{g.thread_id}>" if g.thread_id else f"Game #{g.id}"
        turn_tag = f"{g.state.turn.display_name}'s turn (<@{g.active_player_id}>)"
        badge = " [T]" if g.tournament else ""
        lines.append(
            f"**#{g.id}{badge}** {link} — "
            f"⬜ <@{g.white_player_id}> vs ⬛ <@{g.black_player_id}> • {turn_tag}"
        )
    return discord.Embed(
        title=title,
        description="\n".join(lines[:20]),
        color=HIVE_EMBED_COLOR,
    )


def format_export_text(game: StoredGame, moves: list[MoveRecord]) -> str:
    """Format UHP GameString and numbered coordinate move list."""
    uhp = export_uhp_gamestring(game.state, moves)
    coord_lines: list[str] = []
    for idx in range(0, len(moves), 2):
        turn_no = (idx // 2) + 1
        white_mv = moves[idx].coord_notation
        black_mv = moves[idx + 1].coord_notation if idx + 1 < len(moves) else ""
        row = f"{turn_no:>2}. {white_mv}"
        if black_mv:
            row += f"  |  {black_mv}"
        coord_lines.append(row)
    moves_block = "\n".join(coord_lines) if coord_lines else "(no moves played yet)"
    return f"UHP GameString:\n{uhp}\n\nCoordinate Log:\n{moves_block}"
