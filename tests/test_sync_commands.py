"""Unit tests for the out-of-band slash-command sync CLI."""

from dataclasses import replace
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
    bot.tree.clear_commands = MagicMock()
    bot.tree.sync = AsyncMock(
        return_value=[
            SimpleNamespace(name="otter"),
            SimpleNamespace(name="otterfacts"),
            SimpleNamespace(name="hive"),
            SimpleNamespace(name="request"),
        ]
    )
    return bot


async def test_sync_commands_global_without_guild_id(sample_settings: Settings) -> None:
    settings = replace(sample_settings, discord_guild_id=None)
    bot = _make_mocked_bot(settings)

    synced = await sync_commands.sync_commands(settings, bot_factory=lambda _: bot)

    assert synced == ["otter", "otterfacts", "hive", "request"]
    bot.login.assert_awaited_once_with(settings.discord_bot_token)
    bot.tree.copy_global_to.assert_not_called()
    bot.tree.clear_commands.assert_not_called()
    bot.tree.sync.assert_awaited_once_with()
    bot.start.assert_not_awaited()
    bot.connect.assert_not_awaited()
    bot.close.assert_awaited_once()


async def test_sync_commands_global_clears_legacy_guild_commands(
    sample_settings: Settings,
) -> None:
    bot = _make_mocked_bot(sample_settings)

    synced = await sync_commands.sync_commands(sample_settings, bot_factory=lambda _: bot)

    assert synced == ["otter", "otterfacts", "hive", "request"]
    bot.tree.copy_global_to.assert_not_called()
    bot.tree.clear_commands.assert_called_once()
    cleared_guild = bot.tree.clear_commands.call_args.kwargs["guild"]
    assert isinstance(cleared_guild, discord.Object)
    assert cleared_guild.id == sample_settings.discord_guild_id
    assert bot.tree.sync.await_count == 2
    assert bot.tree.sync.await_args_list[0].kwargs == {}
    assert bot.tree.sync.await_args_list[1].kwargs["guild"].id == sample_settings.discord_guild_id
    bot.close.assert_awaited_once()


async def test_sync_commands_guild_only_mode(sample_settings: Settings) -> None:
    bot = _make_mocked_bot(sample_settings)

    synced = await sync_commands.sync_commands(
        sample_settings,
        guild_only=True,
        bot_factory=lambda _: bot,
    )

    assert synced == ["otter", "otterfacts", "hive", "request"]
    bot.tree.copy_global_to.assert_called_once()
    bot.tree.clear_commands.assert_not_called()
    bot.tree.sync.assert_awaited_once()
    assert bot.tree.sync.call_args.kwargs["guild"].id == sample_settings.discord_guild_id
    bot.close.assert_awaited_once()


async def test_sync_commands_guild_only_requires_guild_id(sample_settings: Settings) -> None:
    settings = replace(sample_settings, discord_guild_id=None)
    with pytest.raises(ValueError, match="DISCORD_GUILD_ID"):
        await sync_commands.sync_commands(settings, guild_only=True)


async def test_clear_commands_for_guild_preserves_global_commands(
    sample_settings: Settings,
) -> None:
    bot = OtterBot(sample_settings, asset_store=None)
    await bot.setup_hook()
    assert sample_settings.discord_guild_id is not None
    guild = discord.Object(id=sample_settings.discord_guild_id)
    bot.tree.copy_global_to(guild=guild)
    assert {"otter", "otterfacts", "hive", "request"} <= {
        c.name for c in bot.tree.get_commands(guild=guild)
    }

    bot.tree.clear_commands(guild=guild)
    assert bot.tree.get_commands(guild=guild) == []
    assert {"otter", "otterfacts", "hive", "request"} <= {c.name for c in bot.tree.get_commands()}


async def test_sync_commands_closes_bot_when_sync_fails(sample_settings: Settings) -> None:
    bot = _make_mocked_bot(sample_settings)
    bot.tree.sync.side_effect = RuntimeError("Discord REST failure")

    with pytest.raises(RuntimeError, match="Discord REST failure"):
        await sync_commands.sync_commands(sample_settings, bot_factory=lambda _: bot)

    bot.close.assert_awaited_once()


@pytest.mark.parametrize(("argv", "expected_guild_only"), [([], False), (["--guild-only"], True)])
def test_main_parses_args_and_runs_sync(
    sample_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    expected_guild_only: bool,
) -> None:
    setup_logging = MagicMock()
    from_env = MagicMock(return_value=sample_settings)
    fake_sync = AsyncMock(return_value=["otter"])

    monkeypatch.setattr(discord.utils, "setup_logging", setup_logging)
    monkeypatch.setattr(Settings, "from_env", from_env)
    monkeypatch.setattr(sync_commands, "sync_commands", fake_sync)

    sync_commands.main(argv)

    setup_logging.assert_called_once_with()
    from_env.assert_called_once_with()
    fake_sync.assert_awaited_once_with(sample_settings, guild_only=expected_guild_only)
