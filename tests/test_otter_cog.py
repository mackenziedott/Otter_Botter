"""Unit tests for the /otter slash command Cog."""

import json
import random
from pathlib import Path
from unittest.mock import MagicMock

import discord
import pytest

from otter_bot.assets import LocalOtterAssetStore
from otter_bot.bot import OtterBot
from otter_bot.cogs.otter import EMBED_COLOR, EMBED_TITLE, FACT_EMBED_TITLE, OtterCog, setup
from otter_bot.config import Settings
from otter_bot.facts import LocalOtterFactStore


async def test_otter_command_defers_and_sends_embed_with_attribution(
    sample_settings: Settings,
    create_image,
    mock_interaction: MagicMock,
) -> None:
    create_image(sample_settings.assets_dir, "cute_otter.png")
    sample_settings.manifest_path.write_text(
        json.dumps(
            {
                "cute_otter.png": {
                    "author": "Ada Lovelace",
                    "license": "CC BY 4.0",
                    "source_url": "https://commons.wikimedia.org/wiki/File:Cute_otter.png",
                }
            }
        ),
        encoding="utf-8",
    )
    store = LocalOtterAssetStore(
        sample_settings.assets_dir,
        manifest_path=sample_settings.manifest_path,
        rng=random.Random(0),
    )
    bot = OtterBot(sample_settings, asset_store=store)
    cog = OtterCog(bot)

    await cog.otter.callback(cog, mock_interaction)

    mock_interaction.response.defer.assert_awaited_once()
    mock_interaction.followup.send.assert_awaited_once()

    send_kwargs = mock_interaction.followup.send.call_args.kwargs
    embed = send_kwargs["embed"]
    file = send_kwargs["file"]
    assert isinstance(embed, discord.Embed)
    assert embed.title == EMBED_TITLE
    assert embed.color.value == EMBED_COLOR
    assert embed.image.url == "attachment://cute_otter.png"
    assert embed.footer.text == "Photo: Ada Lovelace (CC BY 4.0)"
    assert isinstance(file, discord.File)
    assert file.filename == "cute_otter.png"
    assert file.fp.closed is True


async def test_otter_command_omits_footer_when_no_manifest_entry(
    sample_settings: Settings,
    create_image,
    mock_interaction: MagicMock,
) -> None:
    create_image(sample_settings.assets_dir, "plain_otter.png")
    store = LocalOtterAssetStore(sample_settings.assets_dir, rng=random.Random(0))
    bot = OtterBot(sample_settings, asset_store=store)
    cog = OtterCog(bot)

    await cog.otter.callback(cog, mock_interaction)

    send_kwargs = mock_interaction.followup.send.call_args.kwargs
    embed = send_kwargs["embed"]
    file = send_kwargs["file"]
    assert embed.footer.text is None
    assert file.fp.closed is True


async def test_otter_command_closes_file_even_on_send_failure(
    sample_settings: Settings,
    create_image,
    mock_interaction: MagicMock,
) -> None:
    create_image(sample_settings.assets_dir, "failing_otter.png")
    store = LocalOtterAssetStore(sample_settings.assets_dir, rng=random.Random(0))
    bot = OtterBot(sample_settings, asset_store=store)
    cog = OtterCog(bot)
    mock_interaction.followup.send.side_effect = RuntimeError("upload failed")

    with pytest.raises(RuntimeError, match="upload failed"):
        await cog.otter.callback(cog, mock_interaction)

    file = mock_interaction.followup.send.call_args.kwargs["file"]
    assert file.fp.closed is True


async def test_otter_command_raises_when_asset_store_missing(
    sample_settings: Settings,
    mock_interaction: MagicMock,
) -> None:
    bot = OtterBot(sample_settings, asset_store=None)
    cog = OtterCog(bot)

    with pytest.raises(RuntimeError, match="Asset store is not initialized"):
        await cog.otter.callback(cog, mock_interaction)


async def test_otterfacts_command_sends_embed_with_species_footer(
    sample_settings: Settings,
    mock_interaction: MagicMock,
) -> None:
    sample_settings.facts_path.write_text(
        json.dumps(
            [
                {
                    "species": "Sea Otter",
                    "scientific_name": "Enhydra lutris",
                    "fact": "Sea otters have the densest fur of any mammal.",
                }
            ]
        ),
        encoding="utf-8",
    )
    fact_store = LocalOtterFactStore(sample_settings.facts_path, rng=random.Random(0))
    bot = OtterBot(sample_settings, asset_store=None, fact_store=fact_store)
    cog = OtterCog(bot)

    await cog.otterfacts.callback(cog, mock_interaction)

    mock_interaction.response.send_message.assert_awaited_once()
    embed = mock_interaction.response.send_message.call_args.kwargs["embed"]
    assert isinstance(embed, discord.Embed)
    assert embed.title == f"{FACT_EMBED_TITLE} — Sea Otter"
    assert embed.description == "Sea otters have the densest fur of any mammal."
    assert embed.color.value == EMBED_COLOR
    assert embed.footer.text == "Sea Otter (Enhydra lutris)"


async def test_otterfacts_command_raises_when_fact_store_missing(
    sample_settings: Settings,
    mock_interaction: MagicMock,
) -> None:
    bot = OtterBot(sample_settings, asset_store=None, fact_store=None)
    cog = OtterCog(bot)

    with pytest.raises(RuntimeError, match="Fact store is not initialized"):
        await cog.otterfacts.callback(cog, mock_interaction)


async def test_setup_registers_otter_cog(sample_settings: Settings, tmp_path: Path) -> None:
    bot = OtterBot(sample_settings, asset_store=None)
    await setup(bot)
    assert "OtterCog" in bot.cogs
