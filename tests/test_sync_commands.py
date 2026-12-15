"""Unit tests for the out-of-band guild slash-command sync CLI."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from otter_bot.bot import OtterBot
from otter_bot.cli import sync_commands
from otter_bot.config import Settings


def _make_mocked_bot(settings: Settings) -> OtterBot:
    bot = OtterBot(settings, asset_store=None)
    bot.login = AsyncMock()
    bot.close = AsyncMock()
    bot.load_extension = AsyncMock()
    bot.start = AsyncMock()
    bot.connect = AsyncMock()
    bot.run = MagicMock()
    bot.tree.copy_global_to = MagicMock()
    bot.tree.sync = AsyncMock(return_value=[SimpleNamespace(name="otter")])
    return bot


async def test_sync_guild_commands_uses_rest_login_and_closes_without_gateway(
    sample_settings: Settings,
) -> None:
    bot = _make_mocked_bot(sample_settings)

    synced = await sync_commands.sync_guild_commands(
        sample_settings,
        bot_factory=lambda _: bot,
    )

    assert synced == ["otter"]
    bot.login.assert_awaited_once_with(sample_settings.discord_bot_token)
    bot.load_extension.assert_not_awaited()
    bot.tree.copy_global_to.assert_not_called()
    bot.tree.sync.assert_awaited_once()
    called_guild = bot.tree.sync.call_args.kwargs["guild"]
    assert isinstance(called_guild, discord.Object)
    assert called_guild.id == sample_settings.discord_guild_id
    bot.start.assert_not_awaited()
    bot.connect.assert_not_awaited()
    bot.run.assert_not_called()
    bot.close.assert_awaited_once()


async def test_sync_guild_commands_closes_bot_when_sync_fails(
    sample_settings: Settings,
) -> None:
    bot = _make_mocked_bot(sample_settings)
    bot.tree.sync.side_effect = RuntimeError("Discord REST failure")

    with pytest.raises(RuntimeError, match="Discord REST failure"):
        await sync_commands.sync_guild_commands(
            sample_settings,
            bot_factory=lambda _: bot,
        )

    bot.close.assert_awaited_once()


def test_main_configures_logging_loads_settings_and_runs_sync(
    sample_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup_logging = MagicMock()
    from_env = MagicMock(return_value=sample_settings)
    fake_sync = AsyncMock(return_value=["otter"])

    monkeypatch.setattr(discord.utils, "setup_logging", setup_logging)
    monkeypatch.setattr(Settings, "from_env", from_env)
    monkeypatch.setattr(sync_commands, "sync_guild_commands", fake_sync)

    sync_commands.main()

    setup_logging.assert_called_once_with()
    from_env.assert_called_once_with()
    fake_sync.assert_awaited_once_with(sample_settings)
