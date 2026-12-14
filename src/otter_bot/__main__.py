"""Module entrypoint for running Otter Bot."""

from __future__ import annotations

import discord

from otter_bot.assets import LocalOtterAssetStore
from otter_bot.bot import OtterBot
from otter_bot.config import Settings


def main() -> None:
    """Configure logging, validate config and assets, and run the Discord bot."""
    discord.utils.setup_logging()
    settings = Settings.from_env()
    asset_store = LocalOtterAssetStore(
        settings.assets_dir,
        manifest_path=settings.manifest_path,
    )
    bot = OtterBot(settings, asset_store=asset_store)
    bot.run(settings.discord_bot_token, log_handler=None)


if __name__ == "__main__":
    main()
