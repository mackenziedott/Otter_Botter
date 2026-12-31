"""Unit tests for OtterBot setup_hook and error handling."""

import logging
from unittest.mock import AsyncMock, MagicMock, call

import discord
import pytest
from discord import app_commands

from otter_bot.bot import ERROR_REPLY_TEXT, OtterBot
from otter_bot.config import Settings


async def test_setup_hook_loads_cogs_and_copies_to_guild_without_sync(
    sample_settings: Settings,
) -> None:
    bot = OtterBot(sample_settings, asset_store=None)
    bot.load_extension = AsyncMock()
    bot.tree.copy_global_to = MagicMock()
    bot.tree.sync = AsyncMock()

    await bot.setup_hook()

    assert bot.load_extension.await_args_list == [
        call("otter_bot.cogs.otter"),
        call("otter_bot.cogs.hive"),
        call("otter_bot.cogs.requests"),
    ]
    bot.tree.copy_global_to.assert_called_once()
    called_guild = bot.tree.copy_global_to.call_args.kwargs["guild"]
    assert isinstance(called_guild, discord.Object)
    assert called_guild.id == sample_settings.discord_guild_id
    bot.tree.sync.assert_not_awaited()
    assert bot.intents.message_content is False


async def test_on_app_command_error_uses_send_message_when_not_done(
    sample_settings: Settings,
    mock_interaction: MagicMock,
) -> None:
    bot = OtterBot(sample_settings, asset_store=None)
    mock_interaction.response.is_done.return_value = False

    await bot.on_app_command_error(mock_interaction, app_commands.AppCommandError("boom"))

    mock_interaction.response.send_message.assert_awaited_once_with(
        ERROR_REPLY_TEXT, ephemeral=True
    )
    mock_interaction.followup.send.assert_not_awaited()


async def test_on_app_command_error_uses_followup_when_already_done(
    sample_settings: Settings,
    mock_interaction: MagicMock,
) -> None:
    bot = OtterBot(sample_settings, asset_store=None)
    mock_interaction.response.is_done.return_value = True

    await bot.on_app_command_error(mock_interaction, app_commands.AppCommandError("boom"))

    mock_interaction.followup.send.assert_awaited_once_with(ERROR_REPLY_TEXT, ephemeral=True)
    mock_interaction.response.send_message.assert_not_awaited()


async def test_on_app_command_error_swallows_secondary_http_exception(
    sample_settings: Settings,
    mock_interaction: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    bot = OtterBot(sample_settings, asset_store=None)
    mock_interaction.response.is_done.return_value = False
    mock_interaction.response.send_message.side_effect = discord.HTTPException(
        MagicMock(status=404, reason="Not Found"),
        "Unknown interaction",
    )

    with caplog.at_level(logging.WARNING):
        await bot.on_app_command_error(mock_interaction, app_commands.AppCommandError("boom"))

    mock_interaction.response.send_message.assert_awaited_once_with(
        ERROR_REPLY_TEXT, ephemeral=True
    )
    assert "Failed to send ephemeral error reply" in caplog.text
