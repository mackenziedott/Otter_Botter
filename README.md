# Otter Bot

Discord bot for a private friends' server, built with Python 3.14, `uv`, and `discord.py` (`>= 2.6`) over an outbound WebSocket Gateway (zero inbound HTTP ports). Implements `/otter` (curated bundled otter photos), `/otterfacts` (100 random facts covering all 13 living otter species), `/hive` (turn-based Base Hive board game with rendered PNG boards, dedicated game threads, persistent UI buttons, slash-command autocomplete, SQLite persistence, stats, and UHP export), and `/request` (feature request submissions and admin triage stored in SQLite).

## Architecture Overview

- **Bot & config (`src/otter_bot/`):** `config.py` validates `DISCORD_BOT_TOKEN` and optional `DISCORD_GUILD_ID` / asset / database paths (`ASSETS_DIR`, `MANIFEST_PATH`, `FACTS_PATH`, `HIVE_DB_PATH`) from OS environment variables; `bot.py` registers `OtterCog`, `HiveCog`, and `RequestCog` globally (multi-server ready) without auto-syncing at startup.
- **Slash commands (`src/otter_bot/cogs/otter.py`):** `/otter` defers immediately, picks an image without immediate back-to-back repeats via `LocalOtterAssetStore`, and posts it as an embed attachment with license attribution when present; `/otterfacts` picks a non-repeating fact via `LocalOtterFactStore` and posts it as an embed with species metadata.
- **Feature requests (`src/otter_bot/requests.py`, `src/otter_bot/cogs/requests.py`):** `/request` `GroupCog` (`add` via inline args or modal, `list`, `view`, plus `Manage Server`-gated `status` and `delete`) backed by a `feature_requests` table in the same SQLite database (`HIVE_DB_PATH`).
- **Hive game (`src/otter_bot/hive/`, `src/otter_bot/cogs/hive/`):** Pure Base Hive engine (Red Blob Games axial `(q, r)` internally, `I9`-centered `odd-r` labels, UHP relative notation export), Pillow 2×-supersampled PNG board renderer (using Pillow's built-in scalable font), SQLite persistence (`WAL`, `foreign_keys=ON`) stored on a Docker named volume (`hive-data:/data`), and a `/hive` `GroupCog` (`new`, `move`, `board`, `stats`, `export`, `games`) with persistent `DynamicItem` buttons.
- **Command sync CLI (`src/otter_bot/cli/sync_commands.py`):** Explicit REST-only command registration decoupled from container restarts (global sync by default for multi-server support, clearing legacy guild-scoped commands if `DISCORD_GUILD_ID` is set; `--guild-only` for fast single-server dev iteration).
- **Bundled assets (`assets/otters/`, `assets/manifest.json`, `assets/otter_facts.json`):** Validated at startup and in tests (`<= 100` image files, `<= 500_000` bytes each, `<= 25_000_000` bytes total, ASCII attachment-safe filenames, and 100 unique otter facts covering all 13 living otter species).
- **Dev asset fetcher (`scripts/fetch_otters.py`, `scripts/rejected_otters.json`):** Excluded from the Docker image via `.dockerignore`.

---

## 1. Discord Developer Portal Setup (Prod & Dev Bots)

Create **two** Discord applications in the [Discord Developer Portal](https://discord.com/developers/applications) — one **Dev** bot for local testing (in a private test server) and one **Prod** bot for the friends' server:

1. Under **Bot**:
   - Disable **Public Bot** if only you should be able to invite the bot, or enable **Public Bot** so friends can invite it to their servers using your OAuth2 URL.
   - Keep **Message Content Intent**, **Presence Intent**, and **Server Members Intent** disabled (`discord.Intents.default()` with `message_content = False`).
   - Generate and copy the **Bot Token** into your local or Beelink server `.env` file (never commit `.env`).
2. Under **OAuth2 -> URL Generator**:
   - Select scopes: `bot` and `applications.commands`.
   - Select bot permissions: **Send Messages**, **Embed Links**, **Attach Files**, **Create Public Threads**, **Send Messages in Threads**, and **Manage Messages** (used to pin the live-updating Hive board message; pinning degrades gracefully if omitted).
   - Open (or share) the generated URL to invite the bot to each target server.
3. *(Optional)* Enable **Developer Mode** in Discord client settings, right-click a dev test server icon, and copy the server ID into `DISCORD_GUILD_ID` if using `--guild-only` sync (or to clear legacy guild-scoped commands during migration to global sync).

---

## 2. Local Development Setup

```bash
cp .env.example .env
# Edit .env with your Dev Bot DISCORD_BOT_TOKEN (DISCORD_GUILD_ID is optional)
```

Install dependencies and run all checks with `uv`:

```bash
uv sync --frozen
uv run ruff format --check .
uv run ruff check .
uv run pytest --cov=otter_bot --cov-report=term-missing --cov-fail-under=85
```

---

## 3. Asset Curation Workflow (Fetching & Visual Pruning)

Seed or expand `assets/otters/` from open-license Wikimedia Commons categories:

```bash
uv run python scripts/fetch_otters.py --count 25
```

Then curate visually before committing:

1. Review the images in `assets/otters/` and delete any blurry, off-topic, or unwanted files.
2. Sync `assets/manifest.json` and append deleted `source_url`s to `scripts/rejected_otters.json` so future runs never re-download them:

   ```bash
   uv run python scripts/fetch_otters.py --prune-manifest
   ```

3. Verify everything fits within runtime bounds (`<= 100` files, `<= 500_000` bytes per file, `<= 25_000_000` bytes total):

   ```bash
   uv run pytest tests/test_bundled_assets.py
   ```

---

## 4. Local Container Verification & Slash-Command Sync

1. Ensure `.env` exists (created from `.env.example` above — `docker compose` validates `env_file: .env` even during `build`), then build and sync `/otter`, `/otterfacts`, `/hive`, and `/request` globally (no Gateway WebSocket opened; pass `--guild-only` to target only `DISCORD_GUILD_ID` during dev testing; use `docker build -t otter-bot:local .` if building without `.env`):

   ```bash
   docker compose build
   docker compose run --rm otter-bot python -m otter_bot.cli.sync_commands
   # Or for fast dev-server-only sync:
   # docker compose run --rm otter-bot python -m otter_bot.cli.sync_commands --guild-only
   ```

2. Start the bot locally against the Dev Bot token and test `/otter` in Discord:

   ```bash
   docker compose up --build
   ```

3. Confirm no `.env*` files leaked into the built image:

   ```bash
   docker run --rm --entrypoint sh otter-bot:local -c "find /app -name '.env*'"
   ```

---

## 5. Manual Beelink Server Deployment & Rollback

The identical `Dockerfile` and `docker-compose.yml` run on a self-hosted **Beelink Linux server** (Ubuntu/Debian) with Docker Engine and the Docker Compose plugin installed. Because the bot uses an outbound-only Discord WebSocket Gateway, **no router port forwarding, public inbound HTTP ports, reverse proxy, or dynamic DNS setup is required**.

### Beelink Server Prerequisites

- **Docker Engine + Compose plugin** installed and enabled on boot so `restart: unless-stopped` brings the bot back automatically after reboots or power outages:

  ```bash
  sudo systemctl enable --now docker
  ```

- **Power-loss recovery (recommended):** Enable **Restore on AC Power Loss** (or **Auto Power On**) in the Beelink BIOS so the server boots automatically after a power outage.
- **Network, firewall & SSH:** Keep SSH key-only on your local network (or via Tailscale/WireGuard for remote management) and never port-forward SSH (`22`) or HTTP/HTTPS on your router. Enable the host firewall (e.g. `ufw` default deny incoming, allow SSH from LAN/Tailscale only) and automatic OS security updates (`unattended-upgrades` on Ubuntu/Debian).
- **Container hardening:** `docker-compose.yml` runs the container as non-root (`otter`) with zero published ports, a read-only root filesystem (`read_only: true` + `noexec,nosuid` `/tmp`), a single writable named volume (`hive-data:/data`) for the SQLite database (`HIVE_DB_PATH=/data/otter_bot.db`, storing Hive games and feature requests), all Linux capabilities dropped (`cap_drop: [ALL]`), and `no-new-privileges:true`.

### Initial Server Setup & Deploy Steps

On the Beelink server:

```bash
git clone <repo-url> ~/Otter_Botter
cd ~/Otter_Botter
cp .env.example .env
# Edit .env with the Prod Bot token (DISCORD_GUILD_ID is optional; set once to clear legacy guild commands)
chmod 600 .env

docker compose up -d --build
docker compose run --rm otter-bot python -m otter_bot.cli.sync_commands
docker compose logs -f --tail=50
```

### Updating on Subsequent Releases

```bash
cd ~/Otter_Botter
git checkout main
git pull --ff-only
docker compose up -d --build
docker image prune -f
# Only needed when slash-command names, descriptions, or options changed:
docker compose run --rm otter-bot python -m otter_bot.cli.sync_commands
```

### Rollback

Revert the bad commit on `main` (always keep the server checkout on `main`, never detached `HEAD`, so future `git pull` runs stay clean):

```bash
cd ~/Otter_Botter
git revert <bad-sha>
docker compose up -d --build
docker image prune -f
# Re-run if the reverted commit changed slash-command definitions:
docker compose run --rm otter-bot python -m otter_bot.cli.sync_commands
```
