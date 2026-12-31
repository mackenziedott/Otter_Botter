"""Unit tests for environment configuration parsing."""

from pathlib import Path

import pytest

from otter_bot.config import (
    DEFAULT_ASSETS_DIR,
    DEFAULT_FACTS_PATH,
    DEFAULT_HIVE_DB_PATH,
    DEFAULT_MANIFEST_PATH,
    Settings,
)


def test_from_env_parses_defaults_and_optional_guild_id() -> None:
    settings = Settings.from_env({"DISCORD_BOT_TOKEN": "  secret-token-123  "})

    assert settings.discord_bot_token == "secret-token-123"
    assert settings.discord_guild_id is None
    assert settings.assets_dir == DEFAULT_ASSETS_DIR
    assert settings.manifest_path == DEFAULT_MANIFEST_PATH
    assert settings.facts_path == DEFAULT_FACTS_PATH
    assert settings.hive_db_path == DEFAULT_HIVE_DB_PATH


def test_from_env_allows_optional_guild_id_and_path_overrides() -> None:
    settings = Settings.from_env(
        {
            "DISCORD_BOT_TOKEN": "tok",
            "DISCORD_GUILD_ID": " 99 ",
            "ASSETS_DIR": "custom/otters",
            "MANIFEST_PATH": "custom/manifest.json",
            "FACTS_PATH": "custom/facts.json",
            "HIVE_DB_PATH": "custom/hive.db",
        }
    )

    assert settings.discord_guild_id == 99
    assert settings.assets_dir == Path("custom/otters")
    assert settings.manifest_path == Path("custom/manifest.json")
    assert settings.facts_path == Path("custom/facts.json")
    assert settings.hive_db_path == Path("custom/hive.db")


def test_from_env_requires_bot_token() -> None:
    with pytest.raises(ValueError, match="DISCORD_BOT_TOKEN"):
        Settings.from_env({})


@pytest.mark.parametrize("bad_guild_id", ["abc", "0", "-5"])
def test_from_env_rejects_invalid_guild_id_without_leaking_token(bad_guild_id: str) -> None:
    secret_token = "super-secret-bot-token-do-not-leak"
    with pytest.raises(ValueError, match="DISCORD_GUILD_ID") as exc_info:
        Settings.from_env(
            {
                "DISCORD_BOT_TOKEN": secret_token,
                "DISCORD_GUILD_ID": bad_guild_id,
            }
        )

    assert secret_token not in str(exc_info.value)
