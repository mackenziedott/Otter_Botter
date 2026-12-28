"""Shared pytest fixtures for Otter Bot unit tests."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from otter_bot.config import Settings

# Minimal valid 1x1 PNG bytes for fast, self-contained image fixtures.
TINY_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture
def sample_settings(tmp_path: Path) -> Settings:
    """Return valid Settings pointing at a temporary assets directory."""
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    return Settings(
        discord_bot_token="test-token-value",
        discord_guild_id=123456789012345678,
        assets_dir=assets_dir,
        manifest_path=tmp_path / "manifest.json",
        facts_path=tmp_path / "otter_facts.json",
    )


@pytest.fixture
def create_image():
    """Factory fixture creating dummy image files inside a target directory."""

    def _create(directory: Path, name: str, size_bytes: int | None = None) -> Path:
        path = directory / name
        if size_bytes is None:
            path.write_bytes(TINY_PNG_BYTES)
        else:
            path.write_bytes(b"\x00" * size_bytes)
        return path

    return _create


@pytest.fixture
def mock_interaction() -> MagicMock:
    """Return a mocked discord.Interaction with async response and followup."""
    interaction = MagicMock(spec=discord.Interaction)
    interaction.id = 999888777
    interaction.guild_id = 123456789012345678
    interaction.response = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.is_done = MagicMock(return_value=False)
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    return interaction
