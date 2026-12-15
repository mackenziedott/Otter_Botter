"""Slash command extension for serving random bundled otter pictures."""

import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

if TYPE_CHECKING:
    from otter_bot.bot import OtterBot

logger = logging.getLogger(__name__)

EMBED_TITLE = "Random Otter"
EMBED_COLOR = 0x5B8C5A


def _format_attribution(author: str | None, license_name: str | None) -> str | None:
    if author and license_name:
        return f"Photo: {author} ({license_name})"
    if author:
        return f"Photo: {author}"
    return None


class OtterCog(commands.Cog):
    """Provides the /otter slash command."""

    def __init__(self, bot: OtterBot) -> None:
        self.bot = bot

    @app_commands.command(name="otter", description="Post a random otter picture")
    async def otter(self, interaction: discord.Interaction) -> None:
        """Defer the interaction and reply with a random bundled otter photo."""
        await interaction.response.defer()

        if self.bot.asset_store is None:
            raise RuntimeError("Asset store is not initialized")

        asset = self.bot.asset_store.pick_random()
        file = discord.File(asset.path, filename=asset.filename)
        try:
            embed = discord.Embed(title=EMBED_TITLE, color=EMBED_COLOR)
            embed.set_image(url=file.uri)

            footer_text = _format_attribution(asset.author, asset.license)
            if footer_text is not None:
                embed.set_footer(text=footer_text)

            await interaction.followup.send(embed=embed, file=file)
        finally:
            file.close()
        logger.info(
            "Served /otter (interaction_id=%s, guild_id=%s, filename=%s, size_bytes=%d)",
            interaction.id,
            interaction.guild_id,
            asset.filename,
            asset.size_bytes,
        )


async def setup(bot: OtterBot) -> None:
    """Register OtterCog on the bot instance."""
    await bot.add_cog(OtterCog(bot))
