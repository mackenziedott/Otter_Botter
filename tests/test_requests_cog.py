"""Unit tests for the /request Discord GroupCog and modal."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord

from otter_bot.bot import OtterBot
from otter_bot.cogs.requests import (
    FeatureRequestModal,
    RequestCog,
    build_request_list_embed,
)
from otter_bot.config import Settings
from otter_bot.requests import FeatureRequestStore, RequestStatus


def _make_interaction(
    *,
    user_id: int = 1001,
    guild_id: int | None = 123456789012345678,
    display_name: str = "Alice",
    manage_guild: bool = False,
    administrator: bool = False,
) -> MagicMock:
    interaction = MagicMock(spec=discord.Interaction)
    interaction.id = 1
    interaction.guild_id = guild_id
    interaction.user = MagicMock(spec=discord.Member)
    interaction.user.id = user_id
    interaction.user.display_name = display_name
    interaction.permissions = discord.Permissions(
        manage_guild=manage_guild,
        administrator=administrator,
    )
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.send_modal = AsyncMock()
    return interaction


def _make_bot_and_cog(
    tmp_path: Path,
    sample_settings: Settings,
) -> tuple[OtterBot, RequestCog, FeatureRequestStore]:
    store = FeatureRequestStore(tmp_path / "otter_bot.db")
    bot = OtterBot(sample_settings, request_store=store)
    cog = RequestCog(bot)
    return bot, cog, store


async def test_add_inline_and_modal_flow(tmp_path: Path, sample_settings: Settings) -> None:
    _, cog, store = _make_bot_and_cog(tmp_path, sample_settings)

    # Without title -> opens modal (preserving optional inline details and setting timeout).
    modal_ix = _make_interaction()
    await cog.add_cmd.callback(cog, modal_ix, title=None, details="Pre-filled details")
    modal_ix.response.send_modal.assert_awaited_once()
    modal = modal_ix.response.send_modal.call_args.args[0]
    assert isinstance(modal, FeatureRequestModal)
    assert modal.timeout == 900
    assert modal.details_input.default == "Pre-filled details"

    # Modal on_error replies ephemerally without raising.
    err_ix = _make_interaction()
    err_ix.response.is_done = MagicMock(return_value=False)
    await modal.on_error(err_ix, RuntimeError("boom"))
    assert err_ix.response.send_message.call_args.kwargs["ephemeral"] is True

    # Submitting modal saves the request.
    modal.title_input._value = "Add Chess"
    modal.details_input._value = "Play classic chess in threads"
    submit_ix = _make_interaction(display_name="Bob")
    await modal.on_submit(submit_ix)
    saved = store.get_request(sample_settings.discord_guild_id, 1)
    assert saved is not None
    assert saved.title == "Add Chess"
    assert saved.details == "Play classic chess in threads"
    assert saved.username == "Bob"
    assert "Request #1" in submit_ix.response.send_message.call_args.kwargs["embed"].title

    # Inline args work directly.
    inline_ix = _make_interaction()
    await cog.add_cmd.callback(cog, inline_ix, title="Otter GIFs", details="Animated otters")
    saved2 = store.get_request(sample_settings.discord_guild_id, 2)
    assert saved2 is not None
    assert saved2.title == "Otter GIFs"

    # Validation error sends ephemeral message.
    bad_ix = _make_interaction()
    await cog.add_cmd.callback(cog, bad_ix, title="   ", details="")
    assert bad_ix.response.send_message.call_args.kwargs["ephemeral"] is True
    assert "Invalid request" in bad_ix.response.send_message.call_args.args[0]


async def test_list_view_status_delete_and_permissions(
    tmp_path: Path,
    sample_settings: Settings,
) -> None:
    _, cog, store = _make_bot_and_cog(tmp_path, sample_settings)
    gid = sample_settings.discord_guild_id

    # Empty list embed.
    empty_ix = _make_interaction()
    await cog.list_cmd.callback(cog, empty_ix, status="open")
    assert "No matching" in empty_ix.response.send_message.call_args.kwargs["embed"].description

    r1 = store.add_request(
        guild_id=gid,
        user_id=1,
        username="Alice",
        title="Expand Hive",
        details="Add Mosquito, Ladybug, Pillbug",
    )
    other = store.add_request(guild_id=999999, user_id=2, username="Eve", title="Hidden")

    # View found vs missing / cross-guild.
    view_ix = _make_interaction()
    await cog.view_cmd.callback(cog, view_ix, request_id=r1.id)
    assert "Expand Hive" in view_ix.response.send_message.call_args.kwargs["embed"].title

    cross_ix = _make_interaction()
    await cog.view_cmd.callback(cog, cross_ix, request_id=other.id)
    assert cross_ix.response.send_message.call_args.kwargs["ephemeral"] is True
    assert "not found" in cross_ix.response.send_message.call_args.args[0]

    # Non-admin denied status and delete.
    user_ix = _make_interaction(manage_guild=False, administrator=False)
    await cog.status_cmd.callback(cog, user_ix, request_id=r1.id, status="planned", note="No")
    assert "Manage Server" in user_ix.response.send_message.call_args.args[0]
    await cog.delete_cmd.callback(cog, user_ix, request_id=r1.id)
    assert "Manage Server" in user_ix.response.send_message.call_args.args[0]
    assert store.get_request(gid, r1.id) is not None

    # Admin updates status and adds note, then clears note with empty string.
    admin_ix = _make_interaction(manage_guild=True)
    await cog.status_cmd.callback(
        cog, admin_ix, request_id=r1.id, status="planned", note="Next sprint"
    )
    updated = store.get_request(gid, r1.id)
    assert updated is not None
    assert updated.status is RequestStatus.PLANNED
    assert updated.admin_note == "Next sprint"

    list_ix = _make_interaction()
    await cog.list_cmd.callback(cog, list_ix, status="all")
    desc = list_ix.response.send_message.call_args.kwargs["embed"].description
    assert "Expand Hive" in desc
    assert "Next sprint" in desc
    assert "Hidden" not in desc

    clear_ix = _make_interaction(administrator=True)
    await cog.status_cmd.callback(cog, clear_ix, request_id=r1.id, status="done", clear_note=True)
    cleared = store.get_request(gid, r1.id)
    assert cleared is not None
    assert cleared.status is RequestStatus.DONE
    assert cleared.admin_note is None

    # Missing request on status & delete.
    miss_ix = _make_interaction(manage_guild=True)
    await cog.status_cmd.callback(cog, miss_ix, request_id=999, status="done", note=None)
    assert "not found" in miss_ix.response.send_message.call_args.args[0]
    await cog.delete_cmd.callback(cog, miss_ix, request_id=999)
    assert "not found" in miss_ix.response.send_message.call_args.args[0]

    # Admin deletes request.
    del_ix = _make_interaction(manage_guild=True)
    await cog.delete_cmd.callback(cog, del_ix, request_id=r1.id)
    assert del_ix.response.send_message.call_args.kwargs["ephemeral"] is True
    assert store.get_request(gid, r1.id) is None


async def test_guild_guard_long_list_truncation_and_setup_hook(
    tmp_path: Path,
    sample_settings: Settings,
) -> None:
    bot, cog, store = _make_bot_and_cog(tmp_path, sample_settings)

    dm_ix = _make_interaction(guild_id=None)
    await cog.add_cmd.callback(cog, dm_ix, title="DM Idea")
    await cog.list_cmd.callback(cog, dm_ix)
    await cog.view_cmd.callback(cog, dm_ix, request_id=1)
    await cog.status_cmd.callback(cog, dm_ix, request_id=1, status="done")
    await cog.delete_cmd.callback(cog, dm_ix, request_id=1)
    assert dm_ix.response.send_message.await_count == 5
    assert all(
        c.kwargs.get("ephemeral") is True for c in dm_ix.response.send_message.call_args_list
    )

    # Ensure build_request_list_embed enforces Discord's description cap cleanly.
    items = [
        store.add_request(
            guild_id=1,
            user_id=i,
            username="User",
            title=f"Request {i} " + ("A" * 100),
            details="",
        )
        for i in range(40)
    ]
    embed = build_request_list_embed(items, total=40, status_filter="open")
    assert embed.description is not None
    assert len(embed.description) <= 3900
    rendered_lines = embed.description.splitlines()
    assert embed.footer.text is not None
    assert f"Showing {len(rendered_lines)} of 40" in embed.footer.text

    # Real setup_hook registers /request alongside /otter and /hive in the guild tree,
    # and serializes cleanly via to_dict().
    await bot.setup_hook()
    guild = discord.Object(id=sample_settings.discord_guild_id)
    cmd_names = {cmd.name for cmd in bot.tree.get_commands(guild=guild)}
    assert {"otter", "hive", "request"} <= cmd_names
    request_cmd = bot.tree.get_command("request", guild=guild)
    assert request_cmd is not None
    payload = request_cmd.to_dict(bot.tree)
    sub_names = {opt["name"] for opt in payload["options"]}
    assert sub_names == {"add", "list", "view", "status", "delete"}
