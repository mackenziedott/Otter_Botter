"""Unit tests for environment configuration parsing."""

from __future__ import annotations

from pathlib import Path

import pytest

from otter_bot.config import DEFAULT_ASSETS_DIR, DEFAULT_MANIFEST_PATH, Settings


def test_from_env_parses_defaults_and_strips_whitespace() -> None:
    settings = Settings.from_env(
        {
            "DISCORD_BOT_TOKEN": "  secret-token-123  ",
            "DISCORD_GUILD_ID": " 424242 ",
        }
    )

    assert settings.discord_bot_token == "secret-token-123"
    assert settings.discord_guild_id == 424242
    assert settings.assets_dir == DEFAULT_ASSETS_DIR
    assert settings.manifest_path == DEFAULT_MANIFEST_PATH


def test_from_env_allows_optional_path_overrides() -> None:
    settings = Settings.from_env(
        {
            "DISCORD_BOT_TOKEN": "tok",
            "DISCORD_GUILD_ID": "99",
            "ASSETS_DIR": "custom/otters",
            "MANIFEST_PATH": "custom/manifest.json",
        }
    )

    assert settings.assets_dir == Path("custom/otters")
    assert settings.manifest_path == Path("custom/manifest.json")


def test_from_env_aggregates_all_missing_variables() -> None:
    with pytest.raises(ValueError) as exc_info:
        Settings.from_env({})

    message = str(exc_info.value)
    assert "DISCORD_BOT_TOKEN" in message
    assert "DISCORD_GUILD_ID" in message


@pytest.mark.parametrize("bad_guild_id", ["abc", "0", "-5"])
def test_from_env_rejects_invalid_guild_id_without_leaking_token(bad_guild_id: str) -> None:
    secret_token = "super-secret-bot-token-do-not-leak"
    with pytest.raises(ValueError) as exc_info:
        Settings.from_env(
            {
                "DISCORD_BOT_TOKEN": secret_token,
                "DISCORD_GUILD_ID": bad_guild_id,
            }
        )

    message = str(exc_info.value)
    assert "DISCORD_GUILD_ID" in message
    assert secret_token not in message
