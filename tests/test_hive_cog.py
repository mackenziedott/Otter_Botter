"""Unit tests for the HiveCog slash commands, UI views, and thread lifecycle."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord

from otter_bot.bot import OtterBot
from otter_bot.cogs.hive import HiveCog
from otter_bot.cogs.hive.presentation import format_export_text
from otter_bot.cogs.hive.views import (
    PERSISTENT_DYNAMIC_ITEMS,
    BoardActionView,
    MoveSelectionView,
)
from otter_bot.config import Settings
from otter_bot.hive.coords import Hex
from otter_bot.hive.engine import new_game_state
from otter_bot.hive.models import Color, GameStatus, Move, Piece
from otter_bot.hive.storage import HiveStore


def _make_interaction(
    *,
    user_id: int = 1001,
    guild_id: int = 123456789012345678,
    channel_id: int = 555,
    display_name: str = "Alice",
) -> MagicMock:
    interaction = MagicMock(spec=discord.Interaction)
    interaction.id = 1
    interaction.guild_id = guild_id
    interaction.channel_id = channel_id
    interaction.user = MagicMock(spec=discord.Member)
    interaction.user.id = user_id
    interaction.user.bot = False
    interaction.user.display_name = display_name
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.edit_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.response.is_done = MagicMock(return_value=False)
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    interaction.original_response = AsyncMock(return_value=MagicMock(id=777))
    interaction.namespace = MagicMock()
    interaction.namespace.piece = ""
    return interaction


def _make_bot_and_cog(
    tmp_path: Path, sample_settings: Settings
) -> tuple[OtterBot, HiveCog, HiveStore]:
    store = HiveStore(tmp_path / "hive.db")
    bot = OtterBot(sample_settings, hive_store=store)
    cog = HiveCog(bot)
    return bot, cog, store


async def test_new_challenge_validation_and_accept_creates_thread(
    tmp_path: Path,
    sample_settings: Settings,
) -> None:
    _, cog, store = _make_bot_and_cog(tmp_path, sample_settings)

    # Self-challenge rejected.
    self_member = MagicMock(spec=discord.Member, id=1001, bot=False)
    ix = _make_interaction(user_id=1001)
    await cog.new_game.callback(cog, ix, opponent=self_member)
    assert "yourself" in ix.response.send_message.call_args.args[0]

    # Bot challenge rejected.
    bot_member = MagicMock(spec=discord.Member, id=2002, bot=True)
    ix_bot = _make_interaction(user_id=1001)
    await cog.new_game.callback(cog, ix_bot, opponent=bot_member)
    assert "bot" in ix_bot.response.send_message.call_args.args[0]

    # Valid direct challenge.
    opp = MagicMock(spec=discord.Member, id=2002, bot=False)
    ix_ok = _make_interaction(user_id=1001)
    await cog.new_game.callback(cog, ix_ok, opponent=opp, tournament=True, color="white")
    assert ix_ok.response.send_message.await_count == 1
    games = store.get_leaderboard(sample_settings.discord_guild_id)
    assert games == []
    created = store.get_game(1)
    assert created is not None
    assert created.status is GameStatus.PENDING

    # Accept challenge creates public thread, pins board (gracefully handling Forbidden).
    thread = MagicMock(spec=discord.Thread)
    thread.id = 888
    board_msg = MagicMock(spec=discord.Message)
    board_msg.id = 999
    board_msg.pin = AsyncMock(
        side_effect=discord.Forbidden(
            MagicMock(status=403, reason="Forbidden"), "No Manage Messages"
        )
    )
    thread.send = AsyncMock(return_value=board_msg)
    challenge_msg = MagicMock(spec=discord.Message)
    challenge_msg.id = 777
    challenge_msg.create_thread = AsyncMock(return_value=thread)
    challenge_msg.edit = AsyncMock()

    accept_ix = _make_interaction(user_id=2002)
    accept_ix.message = challenge_msg
    await cog.handle_challenge_accept(accept_ix, created.id)

    active = store.get_game(created.id)
    assert active is not None
    assert active.status is GameStatus.IN_PROGRESS
    assert active.thread_id == 888
    assert active.board_message_id == 999
    assert active.white_player_id == 1001
    assert active.black_player_id == 2002
    challenge_msg.create_thread.assert_awaited_once()
    board_msg.pin.assert_awaited_once()
    challenge_msg.edit.assert_awaited_once()


async def test_move_command_autocomplete_draw_and_resign(
    tmp_path: Path,
    sample_settings: Settings,
) -> None:
    bot, cog, store = _make_bot_and_cog(tmp_path, sample_settings)
    g = store.create_challenge(
        guild_id=sample_settings.discord_guild_id,
        channel_id=10,
        creator_id=1001,
        challenged_user_id=2002,
        preferred_color="white",
        tournament=False,
        state=new_game_state(),
    )
    store.activate_game(
        game_id=g.id,
        white_player_id=1001,
        black_player_id=2002,
        thread_id=888,
        board_message_id=999,
        state=new_game_state(),
    )

    thread = MagicMock(spec=discord.Thread)
    board_msg = MagicMock(spec=discord.Message)
    board_msg.edit = AsyncMock()
    thread.fetch_message = AsyncMock(return_value=board_msg)
    thread.send = AsyncMock()
    bot.get_channel = MagicMock(return_value=thread)

    # Autocomplete pieces and destinations for active player.
    auto_ix = _make_interaction(user_id=1001, channel_id=888)
    piece_choices = await cog._piece_autocomplete(auto_ix, "q")
    assert any(c.value == "wQ" for c in piece_choices)
    auto_ix.namespace.piece = "wQ"
    dest_choices = await cog._dest_autocomplete(auto_ix, "I")
    assert [c.value for c in dest_choices] == ["I9"]

    # Play wQ I9 via /hive move.
    mv_ix = _make_interaction(user_id=1001, channel_id=888)
    await cog.move_cmd.callback(cog, mv_ix, piece="wQ", destination="I9")
    after = store.get_game(g.id)
    assert after is not None
    assert after.state.ply == 1
    assert after.state.turn is Color.BLACK
    board_msg.edit.assert_awaited_once()
    assert len(board_msg.edit.call_args.kwargs["attachments"]) == 1
    thread.send.assert_awaited_once()

    # Offer draw -> Accept draw buttons show up on view -> Decline -> Resign.
    offer_ix = _make_interaction(user_id=1001, channel_id=888)
    await cog.handle_offer_draw(offer_ix, g.id)
    offered = store.get_game(g.id)
    assert offered is not None
    assert offered.draw_offered_by == 1001
    assert len(BoardActionView(offered).children) == 5

    decline_ix = _make_interaction(user_id=2002, channel_id=888)
    await cog.handle_respond_draw(decline_ix, g.id, accept=False)
    assert store.get_game(g.id).draw_offered_by is None  # type: ignore[union-attr]

    # Resign.
    resign_ix = _make_interaction(user_id=2002, channel_id=888)
    await cog.handle_resign_confirm(resign_ix, g.id)
    done = store.get_game(g.id)
    assert done is not None
    assert done.status is GameStatus.BLACK_RESIGN
    assert len(BoardActionView(done).children) == 0

    # /hive stats, /hive games, /hive export.
    stats_ix = _make_interaction(user_id=1001, channel_id=888)
    await cog.stats_cmd.callback(cog, stats_ix, user=None)
    assert "Leaderboard" in stats_ix.response.send_message.call_args.kwargs["embed"].title

    games_ix = _make_interaction(user_id=1001, channel_id=888)
    await cog.games_cmd.callback(cog, games_ix, mine_only=False)
    assert games_ix.response.send_message.await_count == 1

    export_ix = _make_interaction(user_id=1001, channel_id=888)
    await cog.export_cmd.callback(cog, export_ix, game_id=g.id)
    sent_text = export_ix.response.send_message.call_args.args[0]
    assert "Base;WhiteWins;" in sent_text
    assert format_export_text(done, store.list_moves(g.id))


async def test_move_selection_view_pagination_and_dynamic_items(
    tmp_path: Path,
    sample_settings: Settings,
) -> None:
    _, cog, _ = _make_bot_and_cog(tmp_path, sample_settings)
    assert len(PERSISTENT_DYNAMIC_ITEMS) == 8

    # Construct a large line so an Ant has > 25 legal perimeter destinations.
    state = new_game_state()
    state.board = {
        Hex(0, 0): [Piece.from_code("wQ")],
        Hex(1, 0): [Piece.from_code("bQ")],
        Hex(2, 0): [Piece.from_code("wA2")],
        Hex(3, 0): [Piece.from_code("bA1")],
        Hex(4, 0): [Piece.from_code("wA3")],
        Hex(5, 0): [Piece.from_code("bA2")],
        Hex(6, 0): [Piece.from_code("wS1")],
        Hex(7, 0): [Piece.from_code("bS1")],
        Hex(8, 0): [Piece.from_code("wS2")],
        Hex(9, 0): [Piece.from_code("bS2")],
        Hex(10, 0): [Piece.from_code("wG1")],
        Hex(11, 0): [Piece.from_code("bG1")],
        Hex(12, 0): [Piece.from_code("wA1")],
    }
    state.hands[Color.WHITE] = []
    state.hands[Color.BLACK] = []
    state.turn = Color.WHITE
    state.ply = 14

    view = MoveSelectionView(cog, game_id=1, player_id=1001, state=state)
    assert len(view.moves_by_piece["wA1"][1]) > 25

    pick_piece_ix = _make_interaction(user_id=1001)
    pick_piece_ix.data = {"values": ["wA1"]}
    await view._on_piece_selected(pick_piece_ix)
    assert view.selected_code == "wA1"
    # Piece select + destination select + Prev + Next buttons.
    assert len(view.children) == 4

    next_ix = _make_interaction(user_id=1001)
    await view._on_next_page(next_ix)
    assert view.page == 1

    prev_ix = _make_interaction(user_id=1001)
    await view._on_prev_page(prev_ix)
    assert view.page == 0


async def test_auto_pass_applied_and_board_cmd(
    tmp_path: Path,
    sample_settings: Settings,
) -> None:
    bot, cog, store = _make_bot_and_cog(tmp_path, sample_settings)
    # Line: wQ(-1,0) - bQ(0,0) - wA1(1,0) - wA2(2,0). Both hands empty.
    # Black's bQ is pinned by One Hive rule; after White moves wA2 -> (0,-1),
    # bQ is still pinned, so Black is auto-passed back to White!
    state = new_game_state()
    state.board = {
        Hex(-1, 0): [Piece.from_code("wQ")],
        Hex(0, 0): [Piece.from_code("bQ")],
        Hex(1, 0): [Piece.from_code("wA1")],
        Hex(2, 0): [Piece.from_code("wA2")],
    }
    state.hands[Color.WHITE] = []
    state.hands[Color.BLACK] = []
    state.turn = Color.WHITE
    state.ply = 20

    g = store.create_challenge(
        guild_id=sample_settings.discord_guild_id,
        channel_id=10,
        creator_id=1001,
        challenged_user_id=2002,
        preferred_color="white",
        tournament=False,
        state=state,
    )
    store.activate_game(
        game_id=g.id,
        white_player_id=1001,
        black_player_id=2002,
        thread_id=888,
        board_message_id=999,
        state=state,
    )
    thread = MagicMock(spec=discord.Thread)
    board_msg = MagicMock(spec=discord.Message)
    board_msg.edit = AsyncMock()
    thread.fetch_message = AsyncMock(return_value=board_msg)
    thread.send = AsyncMock()
    bot.get_channel = MagicMock(return_value=thread)

    mv_ix = _make_interaction(user_id=1001, channel_id=888)
    await cog.execute_move(mv_ix, g.id, Move(Piece.from_code("wA2"), Hex(0, -1)), from_ui=False)

    after = store.get_game(g.id)
    assert after is not None
    # White move + auto-applied Black forced pass -> ply 22, White's turn again.
    assert after.state.ply == 22
    assert after.state.turn is Color.WHITE
    recorded = store.list_moves(g.id)
    assert [r.uhp_notation for r in recorded] == ["wA2 wQ/", "pass"]
    assert "passed" in thread.send.call_args.args[0]

    board_ix = _make_interaction(user_id=1001, channel_id=888)
    await cog.board_cmd.callback(cog, board_ix)
    board_ix.response.defer.assert_awaited_once()
    board_ix.followup.send.assert_awaited_once()
    assert bot.hive_store is store


async def test_lobby_join_decline_draw_accept_and_ui_flows(
    tmp_path: Path,
    sample_settings: Settings,
) -> None:
    import re

    from otter_bot.cogs.hive import setup as hive_setup
    from otter_bot.cogs.hive.presentation import (
        build_board_embed,
        build_challenge_embed,
        build_games_embed,
        build_stats_embed,
        format_hand,
        format_move_log_line,
        format_stacks,
    )
    from otter_bot.cogs.hive.views import (
        AcceptDrawButton,
        ChallengeAcceptButton,
        ChallengeDeclineButton,
        ChallengeJoinButton,
        ChallengeView,
        ConfirmResignView,
        DeclineDrawButton,
        MakeMoveButton,
        OfferDrawButton,
        ResignButton,
    )
    from otter_bot.hive.models import MoveRecord

    bot, cog, store = _make_bot_and_cog(tmp_path, sample_settings)
    await hive_setup(bot)

    # Open lobby creation & decline/cancel.
    lobby_ix = _make_interaction(user_id=1001)
    await cog.new_game.callback(cog, lobby_ix, opponent=None, tournament=False, color="black")
    lobby = store.get_game(1)
    assert lobby is not None
    assert len(ChallengeView(lobby).children) == 2

    # Creator cannot join own lobby.
    self_join = _make_interaction(user_id=1001)
    await cog.handle_challenge_join(self_join, lobby.id)
    assert "own lobby" in self_join.response.send_message.call_args.args[0]

    # Stranger cannot cancel.
    bad_cancel = _make_interaction(user_id=9999)
    await cog.handle_challenge_decline(bad_cancel, lobby.id)
    assert "Only the challenger" in bad_cancel.response.send_message.call_args.args[0]

    # Open lobby joined by player 2002 (creator preferred black -> 2002 is white).
    thread = MagicMock(spec=discord.Thread)
    thread.id = 444
    board_msg = MagicMock(spec=discord.Message)
    board_msg.id = 555
    board_msg.pin = AsyncMock()
    board_msg.edit = AsyncMock()
    thread.send = AsyncMock(return_value=board_msg)
    thread.fetch_message = AsyncMock(return_value=board_msg)
    challenge_msg = MagicMock(spec=discord.Message)
    challenge_msg.id = 333
    challenge_msg.create_thread = AsyncMock(return_value=thread)
    challenge_msg.edit = AsyncMock()
    bot.get_channel = MagicMock(return_value=thread)

    join_ix = _make_interaction(user_id=2002)
    join_ix.message = challenge_msg
    await cog.handle_challenge_join(join_ix, lobby.id)
    active = store.get_game(lobby.id)
    assert active is not None
    assert active.white_player_id == 2002
    assert active.black_player_id == 1001

    # Open move picker via handler + pick destination.
    picker_ix = _make_interaction(user_id=2002, channel_id=444)
    await cog.handle_open_move_picker(picker_ix, active.id)
    view = picker_ix.response.send_message.call_args.kwargs["view"]
    assert isinstance(view, MoveSelectionView)

    wrong_user_ix = _make_interaction(user_id=1001, channel_id=444)
    assert await view.interaction_check(wrong_user_ix) is False

    pick_piece_ix = _make_interaction(user_id=2002, channel_id=444)
    pick_piece_ix.data = {"values": ["wQ"]}
    await view._on_piece_selected(pick_piece_ix)
    pick_dest_ix = _make_interaction(user_id=2002, channel_id=444)
    pick_dest_ix.data = {"values": ["I9"]}
    await view._on_dest_selected(pick_dest_ix)
    after_mv = store.get_game(active.id)
    assert after_mv is not None
    assert after_mv.state.ply == 1

    # Offer and accept mutual draw.
    offer_ix = _make_interaction(user_id=2002, channel_id=444)
    await cog.handle_offer_draw(offer_ix, active.id)
    dup_offer_ix = _make_interaction(user_id=2002, channel_id=444)
    await cog.handle_offer_draw(dup_offer_ix, active.id)
    accept_draw_ix = _make_interaction(user_id=1001, channel_id=444)
    await cog.handle_respond_draw(accept_draw_ix, active.id, accept=True)
    drawn = store.get_game(active.id)
    assert drawn is not None
    assert drawn.status is GameStatus.DRAW_AGREEMENT

    # Resign confirm view interaction check + cancel path.
    resign_view = ConfirmResignView(cog, active.id, player_id=1001)
    bad_resign_ix = _make_interaction(user_id=2002)
    assert await resign_view.interaction_check(bad_resign_ix) is False
    cancel_resign_ix = _make_interaction(user_id=1001)
    await resign_view.cancel.callback(cancel_resign_ix)
    cancel_resign_ix.response.edit_message.assert_awaited_once()

    # DynamicItem from_custom_id and callback dispatch (missing cog guard).
    no_cog_ix = _make_interaction(user_id=1001)
    no_cog_ix.client = MagicMock()
    no_cog_ix.client.get_cog = MagicMock(return_value=None)
    for cls, action in (
        (ChallengeAcceptButton, "accept"),
        (ChallengeDeclineButton, "decline"),
        (ChallengeJoinButton, "join"),
        (MakeMoveButton, "move"),
        (OfferDrawButton, "draw"),
        (ResignButton, "resign"),
        (AcceptDrawButton, "draw_accept"),
        (DeclineDrawButton, "draw_decline"),
    ):
        match = re.fullmatch(rf"hive:{action}:(?P<game_id>\d+)", f"hive:{action}:42")
        assert match is not None
        item = await cls.from_custom_id(no_cog_ix, MagicMock(), match)
        await item.callback(no_cog_ix)
        assert no_cog_ix.response.send_message.called

    # Presentation edge cases: empty hand, stacks, cancelled challenge, user stats, games, export.
    assert format_hand([]) == "*(none left)*"
    drawn.state.board[Hex(0, 0)] = [Piece.from_code("wQ"), Piece.from_code("bB1")]
    assert format_stacks(drawn) is not None
    assert "Draw" in build_board_embed(drawn).description  # type: ignore[operator]
    assert "GG" in format_move_log_line(
        drawn,
        [MoveRecord(ply=0, color=Color.WHITE, coord_notation="wQ I9", uhp_notation="wQ")],
    )
    cancelled = store.create_challenge(
        guild_id=sample_settings.discord_guild_id,
        channel_id=10,
        creator_id=1001,
        challenged_user_id=2002,
        preferred_color="random",
        tournament=False,
        state=new_game_state(),
    )
    c_done = store.cancel_challenge(cancelled.id)
    assert c_done is not None
    assert "Cancelled" in build_challenge_embed(c_done).title  # type: ignore[operator]

    stats_user_ix = _make_interaction(user_id=1001)
    target = MagicMock(spec=discord.Member, id=1001, display_name="Alice")
    await cog.stats_cmd.callback(cog, stats_user_ix, user=target)
    assert "Alice" in stats_user_ix.response.send_message.call_args.kwargs["embed"].title

    assert "No active games" in build_games_embed([], mine_only=True).description  # type: ignore[operator]
    assert "No completed" in build_stats_embed(None, None, []).description  # type: ignore[operator]
    # Wrong-channel guards.
    bad_move_ix = _make_interaction(user_id=1001, channel_id=12345)
    await cog.move_cmd.callback(cog, bad_move_ix, piece="wQ", destination="I9")
    bad_board_ix = _make_interaction(user_id=1001, channel_id=12345)
    await cog.board_cmd.callback(cog, bad_board_ix)
    bad_export_ix = _make_interaction(user_id=1001, channel_id=12345)
    await cog.export_cmd.callback(cog, bad_export_ix, game_id=None)
    # Decline flow by creator.
    c2 = store.create_challenge(
        guild_id=sample_settings.discord_guild_id,
        channel_id=10,
        creator_id=1001,
        challenged_user_id=2002,
        preferred_color="random",
        tournament=False,
        state=new_game_state(),
    )
    decline_ix = _make_interaction(user_id=1001)
    await cog.handle_challenge_decline(decline_ix, c2.id)
    assert store.get_game(c2.id).status is GameStatus.CANCELLED  # type: ignore[union-attr]


async def test_new_in_thread_rejected_and_start_failure_recovers(
    tmp_path: Path,
    sample_settings: Settings,
) -> None:
    bot, cog, store = _make_bot_and_cog(tmp_path, sample_settings)

    # /hive new inside a thread must be rejected before creating a challenge.
    thread_ix = _make_interaction(user_id=1001)
    thread_ix.channel = MagicMock(spec=discord.Thread)
    await cog.new_game.callback(cog, thread_ix, opponent=None)
    assert "thread" in thread_ix.response.send_message.call_args.args[0].lower()
    assert store.get_game(1) is None

    # Create valid challenge, then fail thread.send -> orphan thread deleted, game stays pending.
    opp = MagicMock(spec=discord.Member, id=2002, bot=False)
    ix_ok = _make_interaction(user_id=1001)
    ix_ok.channel = MagicMock(spec=discord.TextChannel)
    await cog.new_game.callback(cog, ix_ok, opponent=opp)
    created = store.get_game(1)
    assert created is not None

    bad_thread = MagicMock(spec=discord.Thread)
    bad_thread.id = 601
    bad_thread.send = AsyncMock(
        side_effect=discord.Forbidden(MagicMock(status=403, reason="Forbidden"), "No Send")
    )
    bad_thread.delete = AsyncMock()
    challenge_msg = MagicMock(spec=discord.Message)
    challenge_msg.id = 600
    challenge_msg.create_thread = AsyncMock(return_value=bad_thread)
    challenge_msg.edit = AsyncMock()

    accept_ix = _make_interaction(user_id=2002)
    accept_ix.message = challenge_msg
    await cog.handle_challenge_accept(accept_ix, created.id)
    bad_thread.delete.assert_awaited_once()
    still_pending = store.get_game(created.id)
    assert still_pending is not None
    assert still_pending.status is GameStatus.PENDING
    assert created.id not in cog._starting_games

    # Cross-guild export & cancelled game export rejected; long export sends file attachment.
    other_guild_ix = _make_interaction(user_id=1001, guild_id=999999)
    await cog.export_cmd.callback(cog, other_guild_ix, game_id=created.id)
    assert "Could not find" in other_guild_ix.response.send_message.call_args.args[0]

    store.cancel_challenge(created.id)
    cancelled_ix = _make_interaction(user_id=1001, guild_id=sample_settings.discord_guild_id)
    await cog.export_cmd.callback(cog, cancelled_ix, game_id=created.id)
    assert "cancelled" in cancelled_ix.response.send_message.call_args.args[0].lower()

    # Non-participant draw/resign auth guards.
    g2 = store.create_challenge(
        guild_id=sample_settings.discord_guild_id,
        channel_id=10,
        creator_id=1001,
        challenged_user_id=2002,
        preferred_color="white",
        tournament=False,
        state=new_game_state(),
    )
    store.activate_game(
        game_id=g2.id,
        white_player_id=1001,
        black_player_id=2002,
        thread_id=701,
        board_message_id=702,
        state=new_game_state(),
    )
    stranger_ix = _make_interaction(user_id=9999)
    await cog.handle_offer_draw(stranger_ix, g2.id)
    await cog.handle_open_resign_confirm(stranger_ix, g2.id)
    assert stranger_ix.response.send_message.await_count == 2

    # Real setup_hook registers /hive in guild tree.
    await bot.setup_hook()
    guild = discord.Object(id=sample_settings.discord_guild_id)
    cmd_names = {cmd.name for cmd in bot.tree.get_commands(guild=guild)}
    assert "hive" in cmd_names
    assert "otter" in cmd_names
