"""Hive slash command and persistent UI extension."""

from typing import TYPE_CHECKING

from otter_bot.cogs.hive.cog import HiveCog
from otter_bot.cogs.hive.views import PERSISTENT_DYNAMIC_ITEMS

if TYPE_CHECKING:
    from otter_bot.bot import OtterBot


async def setup(bot: OtterBot) -> None:
    """Register HiveCog and persistent DynamicItem button templates."""
    await bot.add_cog(HiveCog(bot))
    bot.add_dynamic_items(*PERSISTENT_DYNAMIC_ITEMS)


__all__ = ["HiveCog", "setup"]
