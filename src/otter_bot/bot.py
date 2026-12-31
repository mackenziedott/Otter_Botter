"""Discord Gateway bot shell for Otter Bot."""

import logging

import discord
from discord import app_commands
from discord.ext import commands

from otter_bot.assets import LocalOtterAssetStore
from otter_bot.config import Settings
from otter_bot.facts import LocalOtterFactStore
from otter_bot.hive import HiveStore
from otter_bot.requests import FeatureRequestStore

logger = logging.getLogger(__name__)

ERROR_REPLY_TEXT = "Could not complete that otter command right now. Please try again."


class OtterBot(commands.Bot):
    """Discord bot managing Cog extensions and guild-scoped application commands."""

    def __init__(
        self,
        settings: Settings,
        asset_store: LocalOtterAssetStore | None = None,
        fact_store: LocalOtterFactStore | None = None,
        hive_store: HiveStore | None = None,
        request_store: FeatureRequestStore | None = None,
    ) -> None:
        intents = discord.Intents.default()
        intents.message_content = False
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
        )
        self.settings = settings
        self.asset_store = asset_store
        self.fact_store = fact_store
        self.hive_store = hive_store
        self.request_store = request_store
        self.tree.on_error = self.on_app_command_error

    async def setup_hook(self) -> None:
        """Load Cog extensions and bind commands to the target guild in memory."""
        await self.load_extension("otter_bot.cogs.otter")
        await self.load_extension("otter_bot.cogs.hive")
        await self.load_extension("otter_bot.cogs.requests")
        guild = discord.Object(id=self.settings.discord_guild_id)
        self.tree.copy_global_to(guild=guild)

    async def on_ready(self) -> None:
        """Log connection readiness."""
        asset_count = self.asset_store.count() if self.asset_store is not None else 0
        fact_count = self.fact_store.count() if self.fact_store is not None else 0
        logger.info(
            "Connected as %s (guild_id=%s, bundled_otters=%d, bundled_facts=%d)",
            self.user,
            self.settings.discord_guild_id,
            asset_count,
            fact_count,
        )

    async def on_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        """Log application command errors and send an ephemeral fallback reply."""
        logger.exception(
            "App command failed (interaction_id=%s, guild_id=%s)",
            interaction.id,
            interaction.guild_id,
            exc_info=error,
        )
        try:
            if interaction.response.is_done():
                await interaction.followup.send(ERROR_REPLY_TEXT, ephemeral=True)
            else:
                await interaction.response.send_message(ERROR_REPLY_TEXT, ephemeral=True)
        except discord.HTTPException:
            logger.warning(
                "Failed to send ephemeral error reply (interaction_id=%s, guild_id=%s)",
                interaction.id,
                interaction.guild_id,
                exc_info=True,
            )
