"""Discord GroupCog for submitting and reviewing feature requests."""

import logging
from typing import TYPE_CHECKING, Literal

import discord
from discord import app_commands, ui
from discord.ext import commands

from otter_bot.requests import (
    MAX_DETAILS_LENGTH,
    MAX_NOTE_LENGTH,
    MAX_TITLE_LENGTH,
    FeatureRequest,
    FeatureRequestStore,
    RequestStatus,
)

if TYPE_CHECKING:
    from otter_bot.bot import OtterBot

logger = logging.getLogger(__name__)

EMBED_COLOR = 0x5B8C5A
_LIST_LIMIT = 20
_EMBED_DESC_LIMIT = 3900

_STATUS_COLORS: dict[RequestStatus, int] = {
    RequestStatus.OPEN: 0x3B8EEA,
    RequestStatus.PLANNED: 0xE5A91A,
    RequestStatus.DONE: 0x5B8C5A,
    RequestStatus.DECLINED: 0x6E7681,
}


def _has_manage_guild(interaction: discord.Interaction) -> bool:
    perms = interaction.permissions
    return bool(perms.manage_guild or perms.administrator)


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[: limit - 1]}…"


def _single_line(text: str, limit: int) -> str:
    return _truncate(" ".join(text.split()), limit)


def build_request_embed(req: FeatureRequest, *, heading: str | None = None) -> discord.Embed:
    """Render a single feature request as a Discord embed."""
    title_prefix = f"{heading}: " if heading else ""
    embed_title = (
        f"{req.status.badge} {title_prefix}Request #{req.id} — {_single_line(req.title, 180)}"
    )
    embed = discord.Embed(
        title=embed_title,
        description=req.details if req.details else "*No additional details provided.*",
        color=_STATUS_COLORS[req.status],
    )
    embed.add_field(name="Status", value=req.status.display_name, inline=True)
    embed.add_field(name="Submitted By", value=f"<@{req.user_id}>", inline=True)
    if req.admin_note:
        embed.add_field(name="Admin Note", value=req.admin_note, inline=False)
    embed.set_footer(text=f"Created {req.created_at} • Updated {req.updated_at}")
    return embed


def build_request_list_embed(
    items: list[FeatureRequest],
    *,
    total: int,
    status_filter: str,
) -> discord.Embed:
    """Render a paginated summary list of feature requests."""
    heading = "All" if status_filter == "all" else status_filter.capitalize()
    if not items:
        return discord.Embed(
            title=f"Feature Requests — {heading}",
            description="No matching feature requests yet. Submit one with `/request add`!",
            color=EMBED_COLOR,
        )

    lines: list[str] = []
    used = 0
    for req in items:
        line = (
            f"{req.status.badge} **#{req.id}** [{req.status.display_name}] "
            f"{_single_line(req.title, 80)} — <@{req.user_id}>"
        )
        if req.admin_note:
            line += f"\n  ↳ *Note:* {_single_line(req.admin_note, 80)}"
        projected = used + len(line) + (1 if lines else 0)
        if projected > _EMBED_DESC_LIMIT:
            break
        lines.append(line)
        used = projected

    embed = discord.Embed(
        title=f"Feature Requests — {heading}",
        description="\n".join(lines),
        color=EMBED_COLOR,
    )
    shown = len(lines)
    footer = f"Showing {shown} of {total} • Use /request view <id> for full details"
    embed.set_footer(text=footer)
    return embed


class FeatureRequestModal(ui.Modal, title="Submit a Feature Request"):
    """Modal opened when /request add is invoked without inline text."""

    title_input: ui.TextInput[ui.Modal] = ui.TextInput(
        label="Feature Title",
        max_length=MAX_TITLE_LENGTH,
        required=True,
        placeholder="Short summary of your idea",
    )
    details_input: ui.TextInput[ui.Modal] = ui.TextInput(
        label="Details (optional)",
        style=discord.TextStyle.paragraph,
        max_length=MAX_DETAILS_LENGTH,
        required=False,
        placeholder="Why is this useful or how should it work?",
    )

    def __init__(self, cog: RequestCog, *, default_details: str | None = None) -> None:
        super().__init__(timeout=900)
        self.cog = cog
        if default_details is not None:
            self.details_input.default = default_details

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog._create_and_reply(
            interaction,
            title=self.title_input.value,
            details=self.details_input.value,
        )

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        from otter_bot.bot import ERROR_REPLY_TEXT

        logger.exception(
            "Feature request modal failed (interaction_id=%s, guild_id=%s)",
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
                "Failed to send modal error reply (interaction_id=%s, guild_id=%s)",
                interaction.id,
                interaction.guild_id,
                exc_info=True,
            )


@app_commands.guild_only()
class RequestCog(
    commands.GroupCog,
    group_name="request",
    group_description="Submit and review feature requests",
):
    """Slash command group for collecting and triaging feature requests."""

    def __init__(self, bot: OtterBot) -> None:
        super().__init__()
        self.bot = bot

    def _require_store(self) -> FeatureRequestStore:
        if self.bot.request_store is None:
            raise RuntimeError("Feature request store is not initialized")
        return self.bot.request_store

    async def _create_and_reply(
        self,
        interaction: discord.Interaction,
        *,
        title: str,
        details: str,
    ) -> None:
        if interaction.guild_id is None:
            await interaction.response.send_message(
                "Feature requests can only be submitted in a server.",
                ephemeral=True,
            )
            return

        store = self._require_store()
        try:
            req = store.add_request(
                guild_id=interaction.guild_id,
                user_id=interaction.user.id,
                username=interaction.user.display_name,
                title=title,
                details=details,
            )
        except ValueError as exc:
            await interaction.response.send_message(f"Invalid request: {exc}", ephemeral=True)
            return

        embed = build_request_embed(req, heading="Submitted")
        await interaction.response.send_message(embed=embed)
        logger.info(
            "Saved feature request (id=%d, guild_id=%s, user_id=%s)",
            req.id,
            req.guild_id,
            req.user_id,
        )

    @app_commands.command(name="add", description="Submit a feature request for review")
    @app_commands.describe(
        title="Short summary (leave blank to open a form)",
        details="Optional extra details",
    )
    async def add_cmd(
        self,
        interaction: discord.Interaction,
        title: app_commands.Range[str, 1, MAX_TITLE_LENGTH] | None = None,
        details: app_commands.Range[str, 0, MAX_DETAILS_LENGTH] | None = None,
    ) -> None:
        """Open a modal if title is omitted; otherwise save the request immediately."""
        if interaction.guild_id is None:
            await interaction.response.send_message(
                "Feature requests can only be submitted in a server.",
                ephemeral=True,
            )
            return
        if title is None:
            await interaction.response.send_modal(
                FeatureRequestModal(self, default_details=details)
            )
            return
        await self._create_and_reply(interaction, title=title, details=details or "")

    @app_commands.command(name="list", description="List submitted feature requests")
    @app_commands.describe(status="Filter requests by status (defaults to open)")
    async def list_cmd(
        self,
        interaction: discord.Interaction,
        status: Literal["open", "planned", "done", "declined", "all"] = "open",
    ) -> None:
        """Show recent feature requests matching the selected status filter."""
        if interaction.guild_id is None:
            await interaction.response.send_message(
                "Feature requests are only available in a server.",
                ephemeral=True,
            )
            return
        store = self._require_store()
        status_enum = None if status == "all" else RequestStatus(status)
        items, total = store.list_requests(
            interaction.guild_id,
            status=status_enum,
            limit=_LIST_LIMIT,
        )
        embed = build_request_list_embed(items, total=total, status_filter=status)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="view", description="View full details of a feature request")
    @app_commands.describe(request_id="ID number of the feature request")
    async def view_cmd(
        self,
        interaction: discord.Interaction,
        request_id: app_commands.Range[int, 1],
    ) -> None:
        """Display full details for a single feature request."""
        if interaction.guild_id is None:
            await interaction.response.send_message(
                "Feature requests are only available in a server.",
                ephemeral=True,
            )
            return
        store = self._require_store()
        req = store.get_request(interaction.guild_id, request_id)
        if req is None:
            await interaction.response.send_message(
                f"Feature request #{request_id} was not found.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(embed=build_request_embed(req))

    @app_commands.command(
        name="status",
        description="Update the status or note on a feature request (Manage Server required)",
    )
    @app_commands.describe(
        request_id="ID number of the feature request",
        status="New review status",
        note="Optional admin note",
        clear_note="Set True to clear any existing admin note",
    )
    async def status_cmd(
        self,
        interaction: discord.Interaction,
        request_id: app_commands.Range[int, 1],
        status: Literal["open", "planned", "done", "declined"],
        note: app_commands.Range[str, 0, MAX_NOTE_LENGTH] | None = None,
        clear_note: bool = False,
    ) -> None:
        """Update a feature request's review status and optional admin note."""
        if interaction.guild_id is None:
            await interaction.response.send_message(
                "Feature requests are only available in a server.",
                ephemeral=True,
            )
            return
        if not _has_manage_guild(interaction):
            await interaction.response.send_message(
                "You need **Manage Server** permission to update feature request statuses.",
                ephemeral=True,
            )
            return

        store = self._require_store()
        effective_note = "" if clear_note else note
        try:
            updated = store.update_status(
                interaction.guild_id,
                request_id,
                RequestStatus(status),
                admin_note=effective_note,
            )
        except ValueError as exc:
            await interaction.response.send_message(f"Invalid note: {exc}", ephemeral=True)
            return

        if updated is None:
            await interaction.response.send_message(
                f"Feature request #{request_id} was not found.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            embed=build_request_embed(updated, heading="Updated")
        )
        logger.info(
            "Updated feature request (id=%d, guild_id=%s, status=%s, actor=%s)",
            updated.id,
            updated.guild_id,
            updated.status.value,
            interaction.user.id,
        )

    @app_commands.command(
        name="delete",
        description="Delete a feature request (Manage Server required)",
    )
    @app_commands.describe(request_id="ID number of the feature request to delete")
    async def delete_cmd(
        self,
        interaction: discord.Interaction,
        request_id: app_commands.Range[int, 1],
    ) -> None:
        """Delete a feature request from the database."""
        if interaction.guild_id is None:
            await interaction.response.send_message(
                "Feature requests are only available in a server.",
                ephemeral=True,
            )
            return
        if not _has_manage_guild(interaction):
            await interaction.response.send_message(
                "You need **Manage Server** permission to delete feature requests.",
                ephemeral=True,
            )
            return

        store = self._require_store()
        deleted = store.delete_request(interaction.guild_id, request_id)
        if not deleted:
            await interaction.response.send_message(
                f"Feature request #{request_id} was not found.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            f"Deleted feature request **#{request_id}**.",
            ephemeral=True,
        )
        logger.info(
            "Deleted feature request (id=%d, guild_id=%s, actor=%s)",
            request_id,
            interaction.guild_id,
            interaction.user.id,
        )


async def setup(bot: OtterBot) -> None:
    """Register RequestCog on the bot instance."""
    await bot.add_cog(RequestCog(bot))
