"""Persistent DynamicItem buttons and ephemeral interactive views for Hive."""

import re
from typing import TYPE_CHECKING, Self

import discord
from discord import ui

from otter_bot.hive.coords import hex_to_label, hex_to_offset
from otter_bot.hive.engine import legal_moves
from otter_bot.hive.models import GameState, Move, Piece
from otter_bot.hive.storage import StoredGame

if TYPE_CHECKING:
    from otter_bot.cogs.hive.cog import HiveCog

_PAGE_SIZE = 25


def _get_hive_cog(interaction: discord.Interaction) -> HiveCog | None:
    client = interaction.client
    get_cog = getattr(client, "get_cog", None)
    if get_cog is None:
        return None
    cog = get_cog("HiveCog")
    return cog  # type: ignore[return-value]


class ChallengeAcceptButton(ui.DynamicItem[ui.Button], template=r"hive:accept:(?P<game_id>\d+)"):
    def __init__(self, game_id: int) -> None:
        self.game_id = game_id
        super().__init__(
            ui.Button(
                label="Accept",
                style=discord.ButtonStyle.success,
                custom_id=f"hive:accept:{game_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: ui.Item[object],
        match: re.Match[str],
    ) -> Self:
        return cls(game_id=int(match.group("game_id")))

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = _get_hive_cog(interaction)
        if cog is None:
            await interaction.response.send_message(
                "Hive is currently unavailable.", ephemeral=True
            )
            return
        await cog.handle_challenge_accept(interaction, self.game_id)


class ChallengeDeclineButton(ui.DynamicItem[ui.Button], template=r"hive:decline:(?P<game_id>\d+)"):
    def __init__(self, game_id: int) -> None:
        self.game_id = game_id
        super().__init__(
            ui.Button(
                label="Decline / Cancel",
                style=discord.ButtonStyle.secondary,
                custom_id=f"hive:decline:{game_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: ui.Item[object],
        match: re.Match[str],
    ) -> Self:
        return cls(game_id=int(match.group("game_id")))

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = _get_hive_cog(interaction)
        if cog is None:
            await interaction.response.send_message(
                "Hive is currently unavailable.", ephemeral=True
            )
            return
        await cog.handle_challenge_decline(interaction, self.game_id)


class ChallengeJoinButton(ui.DynamicItem[ui.Button], template=r"hive:join:(?P<game_id>\d+)"):
    def __init__(self, game_id: int) -> None:
        self.game_id = game_id
        super().__init__(
            ui.Button(
                label="Join Game",
                style=discord.ButtonStyle.primary,
                custom_id=f"hive:join:{game_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: ui.Item[object],
        match: re.Match[str],
    ) -> Self:
        return cls(game_id=int(match.group("game_id")))

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = _get_hive_cog(interaction)
        if cog is None:
            await interaction.response.send_message(
                "Hive is currently unavailable.", ephemeral=True
            )
            return
        await cog.handle_challenge_join(interaction, self.game_id)


class MakeMoveButton(ui.DynamicItem[ui.Button], template=r"hive:move:(?P<game_id>\d+)"):
    def __init__(self, game_id: int) -> None:
        self.game_id = game_id
        super().__init__(
            ui.Button(
                label="Make Move",
                style=discord.ButtonStyle.primary,
                custom_id=f"hive:move:{game_id}",
                row=0,
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: ui.Item[object],
        match: re.Match[str],
    ) -> Self:
        return cls(game_id=int(match.group("game_id")))

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = _get_hive_cog(interaction)
        if cog is None:
            await interaction.response.send_message(
                "Hive is currently unavailable.", ephemeral=True
            )
            return
        await cog.handle_open_move_picker(interaction, self.game_id)


class OfferDrawButton(ui.DynamicItem[ui.Button], template=r"hive:draw:(?P<game_id>\d+)"):
    def __init__(self, game_id: int) -> None:
        self.game_id = game_id
        super().__init__(
            ui.Button(
                label="Offer Draw",
                style=discord.ButtonStyle.secondary,
                custom_id=f"hive:draw:{game_id}",
                row=0,
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: ui.Item[object],
        match: re.Match[str],
    ) -> Self:
        return cls(game_id=int(match.group("game_id")))

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = _get_hive_cog(interaction)
        if cog is None:
            await interaction.response.send_message(
                "Hive is currently unavailable.", ephemeral=True
            )
            return
        await cog.handle_offer_draw(interaction, self.game_id)


class ResignButton(ui.DynamicItem[ui.Button], template=r"hive:resign:(?P<game_id>\d+)"):
    def __init__(self, game_id: int) -> None:
        self.game_id = game_id
        super().__init__(
            ui.Button(
                label="Resign",
                style=discord.ButtonStyle.danger,
                custom_id=f"hive:resign:{game_id}",
                row=0,
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: ui.Item[object],
        match: re.Match[str],
    ) -> Self:
        return cls(game_id=int(match.group("game_id")))

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = _get_hive_cog(interaction)
        if cog is None:
            await interaction.response.send_message(
                "Hive is currently unavailable.", ephemeral=True
            )
            return
        await cog.handle_open_resign_confirm(interaction, self.game_id)


class AcceptDrawButton(ui.DynamicItem[ui.Button], template=r"hive:draw_accept:(?P<game_id>\d+)"):
    def __init__(self, game_id: int) -> None:
        self.game_id = game_id
        super().__init__(
            ui.Button(
                label="Accept Draw",
                style=discord.ButtonStyle.success,
                custom_id=f"hive:draw_accept:{game_id}",
                row=1,
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: ui.Item[object],
        match: re.Match[str],
    ) -> Self:
        return cls(game_id=int(match.group("game_id")))

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = _get_hive_cog(interaction)
        if cog is None:
            await interaction.response.send_message(
                "Hive is currently unavailable.", ephemeral=True
            )
            return
        await cog.handle_respond_draw(interaction, self.game_id, accept=True)


class DeclineDrawButton(ui.DynamicItem[ui.Button], template=r"hive:draw_decline:(?P<game_id>\d+)"):
    def __init__(self, game_id: int) -> None:
        self.game_id = game_id
        super().__init__(
            ui.Button(
                label="Decline Draw",
                style=discord.ButtonStyle.secondary,
                custom_id=f"hive:draw_decline:{game_id}",
                row=1,
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: ui.Item[object],
        match: re.Match[str],
    ) -> Self:
        return cls(game_id=int(match.group("game_id")))

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = _get_hive_cog(interaction)
        if cog is None:
            await interaction.response.send_message(
                "Hive is currently unavailable.", ephemeral=True
            )
            return
        await cog.handle_respond_draw(interaction, self.game_id, accept=False)


PERSISTENT_DYNAMIC_ITEMS: tuple[type[ui.DynamicItem[ui.Button]], ...] = (
    ChallengeAcceptButton,
    ChallengeDeclineButton,
    ChallengeJoinButton,
    MakeMoveButton,
    OfferDrawButton,
    ResignButton,
    AcceptDrawButton,
    DeclineDrawButton,
)


class ChallengeView(ui.View):
    """Persistent challenge/lobby buttons."""

    def __init__(self, game: StoredGame) -> None:
        super().__init__(timeout=None)
        if game.challenged_user_id is not None:
            self.add_item(ChallengeAcceptButton(game.id))
            self.add_item(ChallengeDeclineButton(game.id))
        else:
            self.add_item(ChallengeJoinButton(game.id))
            self.add_item(ChallengeDeclineButton(game.id))


class BoardActionView(ui.View):
    """Persistent action buttons attached to the pinned board message."""

    def __init__(self, game: StoredGame) -> None:
        super().__init__(timeout=None)
        if game.status.is_finished:
            return
        self.add_item(MakeMoveButton(game.id))
        self.add_item(OfferDrawButton(game.id))
        self.add_item(ResignButton(game.id))
        if game.draw_offered_by is not None:
            self.add_item(AcceptDrawButton(game.id))
            self.add_item(DeclineDrawButton(game.id))


class MoveSelectionView(ui.View):
    """Ephemeral 2-step move picker: piece select -> paginated destination select."""

    def __init__(
        self,
        cog: HiveCog,
        game_id: int,
        player_id: int,
        state: GameState,
    ) -> None:
        super().__init__(timeout=180)
        self.cog = cog
        self.game_id = game_id
        self.player_id = player_id
        self.state = state
        self.moves_by_piece: dict[str, tuple[Piece, list[Move]]] = {}
        self.selected_code: str | None = None
        self.page = 0

        for move in legal_moves(state):
            if move.is_pass or move.piece is None or move.destination is None:
                continue
            code = move.piece.code
            if code not in self.moves_by_piece:
                self.moves_by_piece[code] = (move.piece, [])
            self.moves_by_piece[code][1].append(move)

        for _, move_list in self.moves_by_piece.values():
            move_list.sort(
                key=lambda m: hex_to_offset(m.destination) if m.destination is not None else (0, 0)
            )

        self._rebuild()

    def _rebuild(self) -> None:
        self.clear_items()

        piece_options: list[discord.SelectOption] = []
        for code, (piece, move_list) in self.moves_by_piece.items():
            origin = self.state.find_piece(piece)
            if origin is None:
                label = f"Place {piece.short_label} ({piece.kind.display_name})"
                desc = f"{len(move_list)} legal square(s)"
            else:
                label = f"Move {piece.short_label} from {hex_to_label(origin)}"
                desc = f"{piece.kind.display_name} • {len(move_list)} legal move(s)"
            piece_options.append(
                discord.SelectOption(
                    label=label[:100],
                    value=code,
                    description=desc[:100],
                    default=(code == self.selected_code),
                )
            )

        piece_select = ui.Select(
            placeholder="1. Choose a piece to place or move",
            options=piece_options[:25],
            row=0,
        )
        piece_select.callback = self._on_piece_selected  # type: ignore[method-assign]
        self.add_item(piece_select)

        if self.selected_code is not None and self.selected_code in self.moves_by_piece:
            _, move_list = self.moves_by_piece[self.selected_code]
            total_pages = max(1, (len(move_list) + _PAGE_SIZE - 1) // _PAGE_SIZE)
            self.page = max(0, min(self.page, total_pages - 1))
            start = self.page * _PAGE_SIZE
            slice_moves = move_list[start : start + _PAGE_SIZE]

            dest_options: list[discord.SelectOption] = []
            for mv in slice_moves:
                assert mv.destination is not None
                label = hex_to_label(mv.destination)
                top = self.state.top_piece(mv.destination)
                desc = f"Climb onto {top.code}" if top is not None else "Empty hex"
                dest_options.append(
                    discord.SelectOption(
                        label=label,
                        value=label,
                        description=desc,
                    )
                )

            placeholder = f"2. Choose destination (page {self.page + 1}/{total_pages})"
            dest_select = ui.Select(placeholder=placeholder, options=dest_options, row=1)
            dest_select.callback = self._on_dest_selected  # type: ignore[method-assign]
            self.add_item(dest_select)

            if total_pages > 1:
                prev_btn = ui.Button(
                    label="◀ Prev",
                    style=discord.ButtonStyle.secondary,
                    disabled=(self.page == 0),
                    row=2,
                )
                next_btn = ui.Button(
                    label="Next ▶",
                    style=discord.ButtonStyle.secondary,
                    disabled=(self.page >= total_pages - 1),
                    row=2,
                )
                prev_btn.callback = self._on_prev_page  # type: ignore[method-assign]
                next_btn.callback = self._on_next_page  # type: ignore[method-assign]
                self.add_item(prev_btn)
                self.add_item(next_btn)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.player_id:
            await interaction.response.send_message(
                "Only the player whose turn it is can use this move picker.",
                ephemeral=True,
            )
            return False
        return True

    async def _on_piece_selected(self, interaction: discord.Interaction) -> None:
        data = interaction.data or {}
        values = data.get("values", [])
        if not values:
            return
        self.selected_code = str(values[0])
        self.page = 0
        self._rebuild()
        piece, move_list = self.moves_by_piece[self.selected_code]
        await interaction.response.edit_message(
            content=(
                f"Selected **{piece.code}** ({piece.kind.display_name}) — "
                f"pick one of {len(move_list)} destination(s):"
            ),
            view=self,
        )

    async def _on_prev_page(self, interaction: discord.Interaction) -> None:
        self.page -= 1
        self._rebuild()
        await interaction.response.edit_message(view=self)

    async def _on_next_page(self, interaction: discord.Interaction) -> None:
        self.page += 1
        self._rebuild()
        await interaction.response.edit_message(view=self)

    async def _on_dest_selected(self, interaction: discord.Interaction) -> None:
        data = interaction.data or {}
        values = data.get("values", [])
        if not values or self.selected_code is None:
            return
        dest_label = str(values[0])
        _, move_list = self.moves_by_piece[self.selected_code]
        chosen = next(
            (
                m
                for m in move_list
                if m.destination is not None and hex_to_label(m.destination) == dest_label
            ),
            None,
        )
        if chosen is None:
            await interaction.response.send_message(
                "That destination is no longer valid.", ephemeral=True
            )
            return
        self.stop()
        await self.cog.execute_move(interaction, self.game_id, chosen, from_ui=True)


class ConfirmResignView(ui.View):
    """Ephemeral confirmation before forfeiting a Hive game."""

    def __init__(self, cog: HiveCog, game_id: int, player_id: int) -> None:
        super().__init__(timeout=60)
        self.cog = cog
        self.game_id = game_id
        self.player_id = player_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.player_id:
            await interaction.response.send_message(
                "Only the resigning player can confirm this action.",
                ephemeral=True,
            )
            return False
        return True

    @ui.button(label="Confirm Resign", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: ui.Button[Self]) -> None:
        self.stop()
        await self.cog.handle_resign_confirm(interaction, self.game_id)

    @ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: ui.Button[Self]) -> None:
        self.stop()
        await interaction.response.edit_message(content="Resignation cancelled.", view=None)
