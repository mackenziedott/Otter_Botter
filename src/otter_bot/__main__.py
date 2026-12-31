"""Module entrypoint for running Otter Bot."""

import discord

from otter_bot.assets import LocalOtterAssetStore
from otter_bot.bot import OtterBot
from otter_bot.config import Settings
from otter_bot.facts import LocalOtterFactStore
from otter_bot.hive import HiveStore
from otter_bot.requests import FeatureRequestStore


def main() -> None:
    """Configure logging, validate config and assets, and run the Discord bot."""
    discord.utils.setup_logging()
    settings = Settings.from_env()
    asset_store = LocalOtterAssetStore(
        settings.assets_dir,
        manifest_path=settings.manifest_path,
    )
    fact_store = LocalOtterFactStore(settings.facts_path)
    hive_store = HiveStore(settings.hive_db_path)
    request_store = FeatureRequestStore(settings.hive_db_path)
    bot = OtterBot(
        settings,
        asset_store=asset_store,
        fact_store=fact_store,
        hive_store=hive_store,
        request_store=request_store,
    )
    bot.run(settings.discord_bot_token, log_handler=None)


if __name__ == "__main__":
    main()
