"""Out-of-band CLI to sync slash commands to the target Discord guild."""

import asyncio
import logging
from collections.abc import Callable

import discord

from otter_bot.bot import OtterBot
from otter_bot.config import Settings

logger = logging.getLogger(__name__)


async def sync_guild_commands(
    settings: Settings,
    bot_factory: Callable[[Settings], OtterBot] | None = None,
) -> list[str]:
    """Login over REST without opening the Gateway, sync guild commands, and close."""
    bot = bot_factory(settings) if bot_factory is not None else OtterBot(settings, asset_store=None)
    async with bot:
        # Client.login() invokes OtterBot.setup_hook(), which loads Cogs and
        # copies global commands to the target guild tree in memory.
        await bot.login(settings.discord_bot_token)
        guild = discord.Object(id=settings.discord_guild_id)
        synced = await bot.tree.sync(guild=guild)

    synced_names = [cmd.name for cmd in synced]
    logger.info(
        "Synced %d command(s) to guild_id=%s: %s",
        len(synced_names),
        settings.discord_guild_id,
        ", ".join(synced_names) if synced_names else "(none)",
    )
    return synced_names


def main() -> None:
    """Configure logging, load settings, and sync guild slash commands."""
    discord.utils.setup_logging()
    settings = Settings.from_env()
    asyncio.run(sync_guild_commands(settings))


if __name__ == "__main__":
    main()
