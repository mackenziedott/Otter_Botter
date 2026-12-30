"""Environment-based configuration for Otter Bot."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_ASSETS_DIR = Path("assets/otters")
DEFAULT_MANIFEST_PATH = Path("assets/manifest.json")
DEFAULT_FACTS_PATH = Path("assets/otter_facts.json")
DEFAULT_HIVE_DB_PATH = Path("data/otter_bot.db")


@dataclass(frozen=True, slots=True)
class Settings:
    """Validated runtime settings loaded from environment variables."""

    discord_bot_token: str
    discord_guild_id: int
    assets_dir: Path = DEFAULT_ASSETS_DIR
    manifest_path: Path = DEFAULT_MANIFEST_PATH
    facts_path: Path = DEFAULT_FACTS_PATH
    hive_db_path: Path = DEFAULT_HIVE_DB_PATH

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        """Load and validate settings from environment variables.

        Aggregates all missing or invalid variable names into one ValueError
        without including secret values in the error message.
        """
        env = os.environ if environ is None else environ
        errors: list[str] = []

        raw_token = env.get("DISCORD_BOT_TOKEN", "").strip()
        if not raw_token:
            errors.append("DISCORD_BOT_TOKEN (missing or empty)")

        raw_guild_id = env.get("DISCORD_GUILD_ID", "").strip()
        guild_id: int | None = None
        if not raw_guild_id:
            errors.append("DISCORD_GUILD_ID (missing or empty)")
        else:
            try:
                parsed_guild_id = int(raw_guild_id)
                if parsed_guild_id <= 0:
                    errors.append("DISCORD_GUILD_ID (must be a positive integer)")
                else:
                    guild_id = parsed_guild_id
            except ValueError:
                errors.append("DISCORD_GUILD_ID (must be a positive integer)")

        if errors:
            raise ValueError(f"Invalid environment configuration: {', '.join(errors)}")

        raw_assets_dir = env.get("ASSETS_DIR", "").strip()
        assets_dir = Path(raw_assets_dir) if raw_assets_dir else DEFAULT_ASSETS_DIR

        raw_manifest_path = env.get("MANIFEST_PATH", "").strip()
        manifest_path = Path(raw_manifest_path) if raw_manifest_path else DEFAULT_MANIFEST_PATH

        raw_facts_path = env.get("FACTS_PATH", "").strip()
        facts_path = Path(raw_facts_path) if raw_facts_path else DEFAULT_FACTS_PATH

        raw_hive_db_path = env.get("HIVE_DB_PATH", "").strip()
        hive_db_path = Path(raw_hive_db_path) if raw_hive_db_path else DEFAULT_HIVE_DB_PATH

        assert guild_id is not None
        return cls(
            discord_bot_token=raw_token,
            discord_guild_id=guild_id,
            assets_dir=assets_dir,
            manifest_path=manifest_path,
            facts_path=facts_path,
            hive_db_path=hive_db_path,
        )
