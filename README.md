# Otter Bot

Discord bot for a private friends' server, built with Python 3.14, `uv`, and `discord.py` (`>= 2.6`) over an outbound WebSocket Gateway (zero inbound HTTP ports). Currently implements `/otter` serving curated otter photos bundled inside the container image with attribution footers from `assets/manifest.json`.

## Architecture Overview

- **Bot & config (`src/otter_bot/`):** `config.py` validates `DISCORD_BOT_TOKEN` and `DISCORD_GUILD_ID` from OS environment variables; `bot.py` registers `OtterCog` and copies global commands into the target guild tree at startup without auto-syncing.
- **Slash command (`src/otter_bot/cogs/otter.py`):** `/otter` defers immediately, picks an image without immediate back-to-back repeats via `LocalOtterAssetStore`, and posts it as an embed attachment with license attribution when present.
- **Guild sync CLI (`src/otter_bot/cli/sync_commands.py`):** Explicit REST-only command registration decoupled from container restarts.
- **Bundled assets (`assets/otters/`, `assets/manifest.json`):** Validated at startup and in tests (`<= 100` files, `<= 500_000` bytes each, `<= 25_000_000` bytes total, ASCII attachment-safe filenames).
- **Dev asset fetcher (`scripts/fetch_otters.py`, `scripts/rejected_otters.json`):** Excluded from the Docker image via `.dockerignore`.

---

## 1. Discord Developer Portal Setup (Prod & Dev Bots)

Create **two** Discord applications in the [Discord Developer Portal](https://discord.com/developers/applications) — one **Dev** bot for local testing (in a private test server) and one **Prod** bot for the friends' server:

1. Under **Bot**:
   - Disable **Public Bot** so only you can invite the bot.
   - Keep **Message Content Intent**, **Presence Intent**, and **Server Members Intent** disabled (`discord.Intents.default()` with `message_content = False`).
   - Generate and copy the **Bot Token** into your local or VM `.env` file (never commit `.env`).
2. Under **OAuth2 -> URL Generator**:
   - Select scopes: `bot` and `applications.commands`.
   - Select bot permissions: **Send Messages**, **Embed Links**, and **Attach Files**.
   - Open the generated URL to invite the bot to the target server.
3. Enable **Developer Mode** in Discord client settings, right-click the target server icon, and copy the server ID into `DISCORD_GUILD_ID`.

---

## 2. Local Development Setup

```bash
cp .env.example .env
# Edit .env with your Dev Bot DISCORD_BOT_TOKEN and test server DISCORD_GUILD_ID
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

1. Ensure `.env` exists (created from `.env.example` above — `docker compose` validates `env_file: .env` even during `build`), then build and sync `/otter` to your test server (no Gateway WebSocket opened; use `docker build -t otter-bot:local .` if building without `.env`):

   ```bash
   docker compose build
   docker compose run --rm otter-bot python -m otter_bot.cli.sync_commands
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

## 5. Manual VM Deployment & Rollback

The identical `Dockerfile` and `docker-compose.yml` run on any Docker-enabled Linux VM with zero inbound HTTP ports.

### Option A — Primary: Oracle Cloud Always Free VM

- Provision an **Ubuntu Linux** Always Free VM: **Ampere A1 ARM** preferred (`VM.Standard.A1.Flex`), or **`VM.Standard.E2.1.Micro`** (AMD, 1 GB RAM) as fallback.
- **Idle reclamation prevention:** Upgrade the OCI account to Pay-As-You-Go while staying strictly within Always Free resource limits (Pay-As-You-Go exempts Always Free Ampere instances from OCI's 7-day idle reclamation).
- **Firewall:** Allow inbound SSH (`22/tcp`, key-only) only; do not open HTTP/HTTPS ports.
- **Swap on 1 GB RAM fallback (`VM.Standard.E2.1.Micro`):** Add a 2 GB swap file before running on-host Docker builds:

  ```bash
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
  ```

### Option B — Backup: Google Cloud Compute Engine `e2-micro` Always Free

- Create an `e2-micro` VM in `us-central1`, `us-west1`, or `us-east1` with:
  - Up to **30 GB Standard Persistent Disk** (do not use Balanced/SSD, which are billed).
  - **Ephemeral** external IP (do not reserve a static IPv4 address; outbound Gateway needs no static IP).
  - A **2 GB swap file** (same commands as above) to handle `e2-micro`'s 1 GB RAM ceiling during `docker compose build`.
  - A **$1 Google Cloud billing budget alert** to catch accidental out-of-tier usage or egress over 1 GB/month.

### Initial VM Setup & Deploy Steps

On the VM (with Docker Engine + Docker Compose plugin installed):

```bash
git clone <repo-url> ~/Otter_Botter
cd ~/Otter_Botter
cp .env.example .env
# Edit .env with the Prod Bot token and friends' server guild ID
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

Revert the bad commit on `main` (always keep the VM on `main`, never detached `HEAD`, so future `git pull` runs stay clean):

```bash
cd ~/Otter_Botter
git revert <bad-sha>
docker compose up -d --build
docker image prune -f
# Re-run if the reverted commit changed slash-command definitions:
docker compose run --rm otter-bot python -m otter_bot.cli.sync_commands
```
