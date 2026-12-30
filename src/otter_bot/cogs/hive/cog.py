"""Discord GroupCog implementing /hive commands and shared UI action handlers."""

import asyncio
import logging
import random
from io import BytesIO
from typing import TYPE_CHECKING, Literal

import discord
from discord import app_commands
from discord.ext import commands

from otter_bot.cogs.hive.presentation import (
    board_filename,
    build_board_embed,
    build_challenge_embed,
    build_games_embed,
    build_stats_embed,
    format_export_text,
    format_move_log_line,
)
from otter_bot.cogs.hive.views import (
    BoardActionView,
    ChallengeView,
    ConfirmResignView,
    MoveSelectionView,
)
from otter_bot.hive.coords import hex_to_label, hex_to_offset
from otter_bot.hive.engine import (
    apply_move,
    legal_moves,
    new_game_state,
    piece_matches_input,
    resolve_piece_and_dest,
)
from otter_bot.hive.models import Color, GameStatus, Move, MoveRecord
from otter_bot.hive.renderer import render_board
from otter_bot.hive.storage import HiveStore, StoredGame

if TYPE_CHECKING:
    from otter_bot.bot import OtterBot

logger = logging.getLogger(__name__)


@app_commands.guild_only()
class HiveCog(
    commands.GroupCog,
    group_name="hive",
    group_description="Play Base Hive in Discord",
):
    """Slash commands and persistent UI orchestration for Base Hive."""

    def __init__(self, bot: OtterBot) -> None:
        super().__init__()
        self.bot = bot
        self._locks: dict[int, asyncio.Lock] = {}
        self._board_edit_locks: dict[int, asyncio.Lock] = {}
        self._starting_games: set[int] = set()

    def _require_store(self) -> HiveStore:
        if self.bot.hive_store is None:
            raise RuntimeError("Hive store is not initialized")
        return self.bot.hive_store

    def _game_lock(self, game_id: int) -> asyncio.Lock:
        lock = self._locks.get(game_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[game_id] = lock
        return lock

    def _board_edit_lock(self, game_id: int) -> asyncio.Lock:
        lock = self._board_edit_locks.get(game_id)
        if lock is None:
            lock = asyncio.Lock()
            self._board_edit_locks[game_id] = lock
        return lock

    async def _reply_ephemeral(self, interaction: discord.Interaction, text: str) -> None:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)

    def _assign_colors(
        self,
        creator_id: int,
        joiner_id: int,
        preferred_color: str | None,
    ) -> tuple[int, int]:
        pref = (preferred_color or "random").lower()
        if pref == "white":
            return creator_id, joiner_id
        if pref == "black":
            return joiner_id, creator_id
        if random.choice((True, False)):
            return creator_id, joiner_id
        return joiner_id, creator_id

    async def _update_board_message(
        self,
        game: StoredGame,
        png_bytes: bytes | None = None,
    ) -> None:
        if game.thread_id is None or game.board_message_id is None:
            return
        async with self._board_edit_lock(game.id):
            # Re-read the latest game state so out-of-order edits cannot regress the board.
            latest = self._require_store().get_game(game.id)
            if latest is None or latest.state.ply > game.state.ply:
                return
            target = latest

            thread = self.bot.get_channel(target.thread_id) if target.thread_id else None
            if thread is None and target.thread_id is not None:
                try:
                    thread = await self.bot.fetch_channel(target.thread_id)
                except discord.HTTPException:
                    logger.warning(
                        "Could not fetch Hive thread %s", target.thread_id, exc_info=True
                    )
                    return
            if not isinstance(thread, (discord.Thread, discord.TextChannel)):
                return
            if target.board_message_id is None:
                return

            file = (
                discord.File(BytesIO(png_bytes), filename=board_filename(target))
                if png_bytes is not None
                else None
            )
            try:
                msg = await thread.fetch_message(target.board_message_id)
                if file is not None:
                    await msg.edit(
                        embed=build_board_embed(target),
                        attachments=[file],
                        view=BoardActionView(target),
                    )
                else:
                    await msg.edit(
                        embed=build_board_embed(target),
                        view=BoardActionView(target),
                    )
            except discord.HTTPException:
                logger.warning(
                    "Failed to edit pinned board message (game_id=%s, message_id=%s)",
                    target.id,
                    target.board_message_id,
                    exc_info=True,
                )
            finally:
                if file is not None:
                    file.close()

    async def _send_thread_message(self, thread_id: int | None, content: str) -> None:
        if thread_id is None:
            return
        channel = self.bot.get_channel(thread_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(thread_id)
            except discord.HTTPException:
                logger.warning("Could not fetch Hive thread %s", thread_id, exc_info=True)
                return
        if isinstance(channel, (discord.Thread, discord.TextChannel)):
            try:
                await channel.send(content)
            except discord.HTTPException:
                logger.warning("Failed to post message in Hive thread %s", thread_id, exc_info=True)

    # ------------------------------------------------------------------
    # Slash commands
    # ------------------------------------------------------------------

    @app_commands.command(name="new", description="Challenge someone or open a Hive lobby")
    @app_commands.describe(
        opponent="Optional opponent to challenge directly (leave empty for an open lobby)",
        tournament="Disable placing the Queen Bee on turn 1",
        color="Your preferred color",
    )
    async def new_game(
        self,
        interaction: discord.Interaction,
        opponent: discord.Member | None = None,
        tournament: bool = False,
        color: Literal["random", "white", "black"] = "random",
    ) -> None:
        if interaction.guild_id is None or interaction.channel_id is None:
            await self._reply_ephemeral(interaction, "Hive games can only be started in a server.")
            return
        if isinstance(interaction.channel, discord.Thread):
            await self._reply_ephemeral(
                interaction,
                "Please run `/hive new` in a regular server channel (not inside a thread).",
            )
            return
        if opponent is not None:
            if opponent.id == interaction.user.id:
                await self._reply_ephemeral(interaction, "You cannot challenge yourself to Hive.")
                return
            if opponent.bot:
                await self._reply_ephemeral(interaction, "You cannot challenge a bot right now.")
                return

        store = self._require_store()
        state = new_game_state(tournament=tournament)
        game = store.create_challenge(
            guild_id=interaction.guild_id,
            channel_id=interaction.channel_id,
            creator_id=interaction.user.id,
            challenged_user_id=opponent.id if opponent is not None else None,
            preferred_color=color,
            tournament=tournament,
            state=state,
        )

        embed = build_challenge_embed(game)
        view = ChallengeView(game)
        content = (
            f"<@{opponent.id}>, you've been challenged to Hive!" if opponent is not None else None
        )
        await interaction.response.send_message(content=content, embed=embed, view=view)
        try:
            msg = await interaction.original_response()
            store.set_challenge_message_id(game.id, msg.id)
        except discord.HTTPException:
            logger.warning(
                "Failed to save challenge_message_id for game %s", game.id, exc_info=True
            )

    @app_commands.command(name="move", description="Make a move in the current Hive game thread")
    @app_commands.describe(
        piece="Piece code (e.g. Q, A1, wB1) or bug name",
        destination="Target hex coordinate (e.g. I9, J9)",
    )
    async def move_cmd(
        self,
        interaction: discord.Interaction,
        piece: str,
        destination: str,
    ) -> None:
        store = self._require_store()
        if interaction.channel_id is None:
            await self._reply_ephemeral(interaction, "Run `/hive move` inside a Hive game thread.")
            return
        game = store.get_game_by_thread(interaction.channel_id)
        if game is None:
            await self._reply_ephemeral(
                interaction,
                "This channel isn't an active Hive game thread. Use `/hive games` to find one.",
            )
            return
        if game.status.is_finished:
            await self._reply_ephemeral(interaction, "This Hive game has already finished.")
            return
        if interaction.user.id != game.active_player_id:
            await self._reply_ephemeral(interaction, "It isn't your turn in this game.")
            return

        try:
            move = resolve_piece_and_dest(game.state, piece, destination)
        except ValueError as exc:
            await self._reply_ephemeral(interaction, f"Invalid move: {exc}")
            return

        await self.execute_move(interaction, game.id, move, from_ui=False)

    @move_cmd.autocomplete("piece")
    async def _piece_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        if self.bot.hive_store is None or interaction.channel_id is None:
            return []
        game = self.bot.hive_store.get_game_by_thread(interaction.channel_id)
        if game is None or game.status.is_finished or interaction.user.id != game.active_player_id:
            return []

        query = current.strip().lower()
        seen: dict[str, app_commands.Choice[str]] = {}
        for mv in legal_moves(game.state):
            if mv.is_pass or mv.piece is None:
                continue
            code = mv.piece.code
            if code in seen:
                continue
            origin = game.state.find_piece(mv.piece)
            action = (
                f"Place {mv.piece.short_label}"
                if origin is None
                else f"Move {mv.piece.short_label} ({hex_to_label(origin)})"
            )
            name = f"{action} — {mv.piece.kind.display_name}"
            if query and query not in name.lower() and query not in code.lower():
                continue
            seen[code] = app_commands.Choice(name=name[:100], value=code)
        return list(seen.values())[:25]

    @move_cmd.autocomplete("destination")
    async def _dest_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        if self.bot.hive_store is None or interaction.channel_id is None:
            return []
        game = self.bot.hive_store.get_game_by_thread(interaction.channel_id)
        if game is None or game.status.is_finished or interaction.user.id != game.active_player_id:
            return []

        selected_piece = str(getattr(interaction.namespace, "piece", "") or "").strip().lower()
        query = current.strip().lower()
        dest_map: dict[str, tuple[int, int]] = {}
        for mv in legal_moves(game.state):
            if mv.is_pass or mv.piece is None or mv.destination is None:
                continue
            if selected_piece and not piece_matches_input(mv.piece, selected_piece):
                continue
            label = hex_to_label(mv.destination)
            if label in dest_map:
                continue
            if query and not label.lower().startswith(query):
                continue
            dest_map[label] = hex_to_offset(mv.destination)
        ordered = sorted(dest_map, key=lambda lbl: dest_map[lbl])
        return [app_commands.Choice(name=lbl, value=lbl) for lbl in ordered[:25]]

    @app_commands.command(name="board", description="Refresh and display the current Hive board")
    async def board_cmd(self, interaction: discord.Interaction) -> None:
        store = self._require_store()
        if interaction.channel_id is None:
            await self._reply_ephemeral(interaction, "Run `/hive board` inside a Hive game thread.")
            return
        game = store.get_game_by_thread(interaction.channel_id)
        if game is None:
            await self._reply_ephemeral(interaction, "No Hive game found for this thread.")
            return

        await interaction.response.defer()
        png_bytes = render_board(game.state)
        file = discord.File(BytesIO(png_bytes), filename=board_filename(game))
        try:
            embed = build_board_embed(game)
            await interaction.followup.send(embed=embed, file=file)
        finally:
            file.close()

    @app_commands.command(name="stats", description="Show Hive stats or the server leaderboard")
    @app_commands.describe(user="Optional player to inspect (leave blank for leaderboard)")
    async def stats_cmd(
        self,
        interaction: discord.Interaction,
        user: discord.Member | None = None,
    ) -> None:
        if interaction.guild_id is None:
            await self._reply_ephemeral(interaction, "Stats are only available in a server.")
            return
        store = self._require_store()
        if user is not None:
            stats = store.get_player_stats(interaction.guild_id, user.id)
            embed = build_stats_embed(user=user, stats=stats, leaderboard=None)
        else:
            leaderboard = store.get_leaderboard(interaction.guild_id, limit=10)
            embed = build_stats_embed(user=None, stats=None, leaderboard=leaderboard)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="export", description="Export a Hive game in UHP notation")
    @app_commands.describe(game_id="Optional game ID (defaults to the current thread)")
    async def export_cmd(
        self,
        interaction: discord.Interaction,
        game_id: int | None = None,
    ) -> None:
        store = self._require_store()
        if game_id is not None:
            game = store.get_game(game_id)
        elif interaction.channel_id is not None:
            game = store.get_game_by_thread(interaction.channel_id)
        else:
            game = None

        if game is None or (
            interaction.guild_id is not None and game.guild_id != interaction.guild_id
        ):
            await self._reply_ephemeral(
                interaction,
                "Could not find that Hive game. Specify `game_id` or run inside a game thread.",
            )
            return
        if game.status is GameStatus.CANCELLED:
            await self._reply_ephemeral(interaction, "Cannot export a cancelled challenge.")
            return

        moves = store.list_moves(game.id)
        export_text = format_export_text(game, moves)
        if len(export_text) <= 1900:
            await interaction.response.send_message(
                f"**Hive Game #{game.id} Export**\n```\n{export_text}\n```",
                ephemeral=True,
            )
            return

        file = discord.File(
            BytesIO(export_text.encode("utf-8")),
            filename=f"hive_game_{game.id}.txt",
        )
        try:
            await interaction.response.send_message(
                content=f"**Hive Game #{game.id} Export**",
                file=file,
                ephemeral=True,
            )
        finally:
            file.close()

    @app_commands.command(name="games", description="List active Hive games in this server")
    @app_commands.describe(mine_only="Show only games you are playing in")
    async def games_cmd(
        self,
        interaction: discord.Interaction,
        mine_only: bool = False,
    ) -> None:
        if interaction.guild_id is None:
            await self._reply_ephemeral(interaction, "Active games are only listed in a server.")
            return
        store = self._require_store()
        user_filter = interaction.user.id if mine_only else None
        games = store.list_active_games(interaction.guild_id, user_id=user_filter)
        await interaction.response.send_message(embed=build_games_embed(games, mine_only=mine_only))

    # ------------------------------------------------------------------
    # Shared UI / persistent DynamicItem handlers
    # ------------------------------------------------------------------

    async def _start_game_from_challenge(
        self,
        interaction: discord.Interaction,
        game: StoredGame,
        joiner_id: int,
    ) -> None:
        store = self._require_store()
        white_id, black_id = self._assign_colors(game.creator_id, joiner_id, game.preferred_color)

        challenge_msg = interaction.message
        if challenge_msg is None:
            await self._reply_ephemeral(interaction, "Could not locate challenge message.")
            return

        thread_name = f"Hive #{game.id}"
        try:
            thread = await challenge_msg.create_thread(name=thread_name)
        except discord.HTTPException:
            logger.exception("Failed to create thread for Hive game %s", game.id)
            await self._reply_ephemeral(
                interaction,
                "Could not create a game thread. Ensure I have **Create Public Threads**.",
            )
            return

        state = new_game_state(tournament=game.tournament)
        draft_game = StoredGame(
            id=game.id,
            guild_id=game.guild_id,
            channel_id=game.channel_id,
            thread_id=thread.id,
            board_message_id=None,
            challenge_message_id=challenge_msg.id,
            creator_id=game.creator_id,
            white_player_id=white_id,
            black_player_id=black_id,
            challenged_user_id=game.challenged_user_id,
            preferred_color=game.preferred_color,
            tournament=game.tournament,
            status=GameStatus.IN_PROGRESS,
            draw_offered_by=None,
            state=state,
            created_at=game.created_at,
            updated_at=game.updated_at,
        )

        try:
            png_bytes = render_board(state)
            file = discord.File(BytesIO(png_bytes), filename=board_filename(draft_game))
            try:
                board_msg = await thread.send(
                    embed=build_board_embed(draft_game),
                    file=file,
                    view=BoardActionView(draft_game),
                )
            finally:
                file.close()

            async with self._game_lock(game.id):
                updated = store.activate_game(
                    game_id=game.id,
                    white_player_id=white_id,
                    black_player_id=black_id,
                    thread_id=thread.id,
                    board_message_id=board_msg.id,
                    state=state,
                )
        except Exception:
            logger.exception(
                "Failed to initialize Hive game %s in thread %s; cleaning up orphaned thread",
                game.id,
                thread.id,
            )
            try:
                await thread.delete()
            except discord.HTTPException:
                logger.warning("Could not delete orphaned thread %s", thread.id, exc_info=True)
            await self._reply_ephemeral(
                interaction,
                "Could not start the Hive game. Check my **Send Messages in Threads** and "
                "**Attach Files** permissions and try again.",
            )
            return

        try:
            await board_msg.pin()
        except discord.Forbidden:
            logger.warning(
                "Missing Manage Messages permission to pin board in thread %s (game_id=%s)",
                thread.id,
                game.id,
            )
        except discord.HTTPException:
            logger.warning("Failed to pin board message for game %s", game.id, exc_info=True)

        try:
            await challenge_msg.edit(embed=build_challenge_embed(updated), view=None)
        except discord.HTTPException:
            logger.warning("Failed to edit challenge message for game %s", game.id, exc_info=True)

        try:
            await thread.send(
                f"🎮 **Hive Game #{updated.id}** started! "
                f"⬜ <@{white_id}> vs ⬛ <@{black_id}>\n"
                f"⬜ <@{white_id}>, you're up first — "
                "click **Make Move** above or run `/hive move`!"
            )
        except discord.HTTPException:
            logger.warning(
                "Failed to send opening turn ping in thread %s", thread.id, exc_info=True
            )

        await interaction.followup.send(f"Game started! Head to <#{thread.id}>.", ephemeral=True)

    async def handle_challenge_accept(
        self,
        interaction: discord.Interaction,
        game_id: int,
    ) -> None:
        async with self._game_lock(game_id):
            store = self._require_store()
            game = store.get_game(game_id)
            if (
                game is None
                or game.status is not GameStatus.PENDING
                or game_id in self._starting_games
            ):
                await self._reply_ephemeral(interaction, "This challenge is no longer active.")
                return
            if interaction.user.id != game.challenged_user_id:
                await self._reply_ephemeral(
                    interaction, "Only the challenged player can accept this challenge."
                )
                return
            self._starting_games.add(game_id)

        try:
            await interaction.response.defer(ephemeral=True)
            await self._start_game_from_challenge(interaction, game, interaction.user.id)
        finally:
            self._starting_games.discard(game_id)

    async def handle_challenge_join(
        self,
        interaction: discord.Interaction,
        game_id: int,
    ) -> None:
        async with self._game_lock(game_id):
            store = self._require_store()
            game = store.get_game(game_id)
            if (
                game is None
                or game.status is not GameStatus.PENDING
                or game_id in self._starting_games
            ):
                await self._reply_ephemeral(interaction, "This lobby is no longer open.")
                return
            if interaction.user.id == game.creator_id:
                await self._reply_ephemeral(interaction, "You can't join your own lobby.")
                return
            self._starting_games.add(game_id)

        try:
            await interaction.response.defer(ephemeral=True)
            await self._start_game_from_challenge(interaction, game, interaction.user.id)
        finally:
            self._starting_games.discard(game_id)

    async def handle_challenge_decline(
        self,
        interaction: discord.Interaction,
        game_id: int,
    ) -> None:
        async with self._game_lock(game_id):
            store = self._require_store()
            game = store.get_game(game_id)
            if game is None or game.status is not GameStatus.PENDING:
                await self._reply_ephemeral(interaction, "This challenge is no longer active.")
                return
            allowed = {game.creator_id}
            if game.challenged_user_id is not None:
                allowed.add(game.challenged_user_id)
            if interaction.user.id not in allowed:
                await self._reply_ephemeral(
                    interaction, "Only the challenger or opponent can cancel this challenge."
                )
                return

            updated = store.cancel_challenge(game.id)
            assert updated is not None
            await interaction.response.edit_message(
                embed=build_challenge_embed(updated),
                view=None,
            )

    async def handle_open_move_picker(
        self,
        interaction: discord.Interaction,
        game_id: int,
    ) -> None:
        store = self._require_store()
        game = store.get_game(game_id)
        if game is None or game.status.is_finished:
            await self._reply_ephemeral(interaction, "This game is no longer active.")
            return
        if interaction.user.id != game.active_player_id:
            await self._reply_ephemeral(interaction, "It isn't your turn yet!")
            return
        view = MoveSelectionView(
            self, game_id=game.id, player_id=interaction.user.id, state=game.state
        )
        await interaction.response.send_message(
            content=(
                f"**Turn {game.state.turn_number()} ({game.state.turn.display_name})**"
                " — pick your move:"
            ),
            view=view,
            ephemeral=True,
        )

    async def execute_move(
        self,
        interaction: discord.Interaction,
        game_id: int,
        move: Move,
        *,
        from_ui: bool,
    ) -> None:
        async with self._game_lock(game_id):
            store = self._require_store()
            game = store.get_game(game_id)
            if game is None or game.status.is_finished:
                await self._reply_ephemeral(interaction, "This game has already finished.")
                return
            if interaction.user.id != game.active_player_id:
                await self._reply_ephemeral(interaction, "It is no longer your turn.")
                return

            try:
                next_state, record = apply_move(game.state, move)
            except ValueError as exc:
                await self._reply_ephemeral(interaction, f"Illegal move: {exc}")
                return

            applied_records: list[MoveRecord] = [record]
            # Auto-apply forced pass(es) when the next player has no legal moves.
            while next_state.status is GameStatus.IN_PROGRESS:
                next_moves = legal_moves(next_state)
                if len(next_moves) == 1 and next_moves[0].is_pass:
                    next_state, pass_rec = apply_move(next_state, next_moves[0])
                    applied_records.append(pass_rec)
                else:
                    break

            updated = store.record_turn(
                game_id=game.id,
                new_state=next_state,
                move_records=applied_records,
            )

        confirm_text = f"Played `{record.coord_notation}`!"
        if from_ui:
            await interaction.response.edit_message(content=confirm_text, view=None)
        else:
            await interaction.response.send_message(confirm_text, ephemeral=True)

        png_bytes = render_board(updated.state)
        await self._update_board_message(updated, png_bytes)
        await self._send_thread_message(
            updated.thread_id,
            format_move_log_line(updated, applied_records),
        )

    async def handle_offer_draw(
        self,
        interaction: discord.Interaction,
        game_id: int,
    ) -> None:
        async with self._game_lock(game_id):
            store = self._require_store()
            game = store.get_game(game_id)
            if game is None or game.status.is_finished:
                await self._reply_ephemeral(interaction, "This game has already finished.")
                return
            if not game.is_participant(interaction.user.id):
                await self._reply_ephemeral(
                    interaction, "Only players in this game can offer a draw."
                )
                return
            if game.draw_offered_by == interaction.user.id:
                await self._reply_ephemeral(interaction, "You already have a pending draw offer.")
                return
            if game.draw_offered_by is not None:
                await self._reply_ephemeral(
                    interaction,
                    "Your opponent already offered a draw — use Accept Draw below.",
                )
                return

            updated = store.set_draw_offer(game.id, interaction.user.id)

        await interaction.response.send_message("Draw offer sent to your opponent.", ephemeral=True)
        await self._update_board_message(updated)
        opponent_id = (
            updated.black_player_id
            if interaction.user.id == updated.white_player_id
            else updated.white_player_id
        )
        await self._send_thread_message(
            updated.thread_id,
            f"🤝 <@{interaction.user.id}> offered a draw — "
            f"<@{opponent_id}>, accept or decline on the board.",
        )

    async def handle_respond_draw(
        self,
        interaction: discord.Interaction,
        game_id: int,
        *,
        accept: bool,
    ) -> None:
        async with self._game_lock(game_id):
            store = self._require_store()
            game = store.get_game(game_id)
            if game is None or game.status.is_finished:
                await self._reply_ephemeral(interaction, "This game has already finished.")
                return
            if not game.is_participant(interaction.user.id):
                await self._reply_ephemeral(interaction, "Only players in this game can respond.")
                return
            if game.draw_offered_by is None:
                await self._reply_ephemeral(interaction, "There is no pending draw offer.")
                return
            if interaction.user.id == game.draw_offered_by:
                await self._reply_ephemeral(
                    interaction, "Only your opponent can accept or decline your draw offer."
                )
                return

            if accept:
                updated = store.finish_game(
                    game_id=game.id,
                    status=GameStatus.DRAW_AGREEMENT,
                    state=game.state,
                )
            else:
                updated = store.set_draw_offer(game.id, None)

        if accept:
            await interaction.response.send_message("Draw accepted!", ephemeral=True)
            msg = (
                f"🏁 **Draw by agreement** between <@{updated.white_player_id}> "
                f"and <@{updated.black_player_id}>. GG!"
            )
        else:
            await interaction.response.send_message("Draw declined.", ephemeral=True)
            msg = f"<@{interaction.user.id}> declined the draw offer. Game continues!"

        await self._update_board_message(updated)
        await self._send_thread_message(updated.thread_id, msg)

    async def handle_open_resign_confirm(
        self,
        interaction: discord.Interaction,
        game_id: int,
    ) -> None:
        store = self._require_store()
        game = store.get_game(game_id)
        if game is None or game.status.is_finished:
            await self._reply_ephemeral(interaction, "This game has already finished.")
            return
        if not game.is_participant(interaction.user.id):
            await self._reply_ephemeral(interaction, "Only players in this game can resign.")
            return
        view = ConfirmResignView(self, game_id=game.id, player_id=interaction.user.id)
        await interaction.response.send_message(
            "Are you sure you want to resign this Hive game?",
            view=view,
            ephemeral=True,
        )

    async def handle_resign_confirm(
        self,
        interaction: discord.Interaction,
        game_id: int,
    ) -> None:
        async with self._game_lock(game_id):
            store = self._require_store()
            game = store.get_game(game_id)
            if game is None or game.status.is_finished:
                await self._reply_ephemeral(interaction, "This game has already finished.")
                return
            color = game.color_for_user(interaction.user.id)
            if color is None:
                await self._reply_ephemeral(interaction, "Only players in this game can resign.")
                return

            status = GameStatus.WHITE_RESIGN if color is Color.WHITE else GameStatus.BLACK_RESIGN
            updated = store.finish_game(game_id=game.id, status=status, state=game.state)

        await interaction.response.edit_message(content="You resigned the game.", view=None)

        winner_id = updated.player_id_for(color.opponent)
        await self._update_board_message(updated)
        await self._send_thread_message(
            updated.thread_id,
            f"🏳️ <@{interaction.user.id}> ({color.display_name}) resigned — "
            f"**<@{winner_id}> wins!** GG!",
        )
