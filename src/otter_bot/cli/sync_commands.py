"""Out-of-band CLI to sync slash commands globally or to a single dev guild."""

import argparse
import asyncio
import logging
from collections.abc import Callable

import discord

from otter_bot.bot import OtterBot
from otter_bot.config import Settings

logger = logging.getLogger(__name__)


async def sync_commands(
    settings: Settings,
    *,
    guild_only: bool = False,
    bot_factory: Callable[[Settings], OtterBot] | None = None,
) -> list[str]:
    """Login over REST without opening the Gateway, sync slash commands, and close.

    When ``guild_only=False`` (default), commands are synced globally so the bot works
    across every server it belongs to. If ``settings.discord_guild_id`` is also set,
    any legacy guild-scoped commands on that guild are cleared to prevent duplicates.

    When ``guild_only=True``, global commands are copied to and synced strictly on
    ``settings.discord_guild_id`` for fast single-server dev iteration.
    """
    if guild_only and settings.discord_guild_id is None:
        raise ValueError("DISCORD_GUILD_ID is required when using --guild-only")

    bot = bot_factory(settings) if bot_factory is not None else OtterBot(settings, asset_store=None)
    async with bot:
        # Client.login() invokes OtterBot.setup_hook(), which loads Cogs onto the global tree.
        await bot.login(settings.discord_bot_token)
        if guild_only:
            assert settings.discord_guild_id is not None
            guild = discord.Object(id=settings.discord_guild_id)
            bot.tree.copy_global_to(guild=guild)
            synced = await bot.tree.sync(guild=guild)
            synced_names = [cmd.name for cmd in synced]
            logger.info(
                "Synced %d guild command(s) to guild_id=%s: %s",
                len(synced_names),
                settings.discord_guild_id,
                ", ".join(synced_names) if synced_names else "(none)",
            )
            return synced_names

        synced = await bot.tree.sync()
        synced_names = [cmd.name for cmd in synced]
        logger.info(
            "Synced %d global command(s): %s",
            len(synced_names),
            ", ".join(synced_names) if synced_names else "(none)",
        )
        if settings.discord_guild_id is not None:
            guild = discord.Object(id=settings.discord_guild_id)
            bot.tree.clear_commands(guild=guild)
            await bot.tree.sync(guild=guild)
            logger.info(
                "Cleared legacy guild-scoped commands on guild_id=%s",
                settings.discord_guild_id,
            )
        return synced_names


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sync Otter Bot slash commands with Discord.")
    parser.add_argument(
        "--guild-only",
        action="store_true",
        help="Copy and sync commands only to DISCORD_GUILD_ID (for dev testing).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """Configure logging, load settings, and sync slash commands."""
    args = _parse_args(argv)
    discord.utils.setup_logging()
    settings = Settings.from_env()
    asyncio.run(sync_commands(settings, guild_only=args.guild_only))


if __name__ == "__main__":
    main()
