# Otter Bot — Random Otter Picture Proof of Concept

* **Author:** Mackenzie Ott
* **Status:** Updated (Beelink Self-Hosting)
* **Date:** 2026-12-14 (Updated 2026-12-28)

> **Decision Update (2026-12-28):** Hosting was moved from free-tier cloud VMs (Oracle Cloud Always Free / GCP `e2-micro` Always Free) to a newly available self-hosted **Beelink Linux home server** running Docker and Docker Compose. Because the container stack and outbound-only Gateway architecture are host-agnostic, no application or Docker code changes are required—self-hosting on the Beelink eliminates cloud free-tier constraints (idle reclamation, 1 GB RAM swap workarounds, and billing/egress traps) while keeping deployment simple over SSH.

--------------------------------------------------------------------------------

## Overview

Otter Bot is a Discord bot built for a single private friends' server. The long-term objective is to host turn-based board games inside Discord, starting with Hive (a two-player hex-tile board game). Before building game rules, turn state, or board rendering, this proof of concept establishes the local-to-server build, test, and deployment pipeline using one slash command: `/otter`, which posts a random otter picture bundled inside the bot's container image.

## The Problem

The repository currently has an unpulled 2022 `discord.py` prototype (`main.py` on `origin/main`, absent from the local working tree) and an untracked local `.env.py` file, with no containerization, automated tests, or deployment path. Building directly on that prototype creates two problems:

1. **Outdated command mechanics and untracked secret storage:** The 2022 script relies on `$hello` text-prefix parsing (requiring Discord's privileged Message Content intent) rather than native slash commands and interactive UI components needed for future board games, and stores secrets in an untracked `.env.py` module.
2. **Unvalidated delivery pipeline:** Starting directly on Hive mixes game rules, persistent state, and board rendering with basic Discord integration, container packaging, and server deployment issues.

This design wipes the 2022 repository history and establishes a containerized Python 3.14 bot using `discord.py` (`>= 2.5`) over an outbound WebSocket Gateway, running on a self-hosted **Beelink Linux home server** with Docker Compose (superseding the original free-tier cloud VM plan now that dedicated local hardware is available). Bundling curated otter images inside the container removes external storage dependencies for this phase, and using an outbound Gateway connection eliminates public inbound HTTP ports, router port forwarding, TLS certificates, and domain/DNS setup.

## Goals

* Deliver a `/otter` slash command in the target friends' Discord server using `discord.py` application commands (without the privileged Message Content intent) that returns a random bundled otter picture within Discord's 3-second interaction acknowledgment window.
* Run the same Docker container locally and on an always-on self-hosted Beelink Linux server using Docker Compose, with zero public inbound HTTP ports or router port forwarding.
* Establish a repeatable local development and verification loop using OS environment variables, unit and asset-validation tests, and direct outbound execution against a Dev Discord Bot without HTTPS tunneling.
* Provide an explicit, idempotent guild-scoped slash-command sync script so `/otter` updates register on the friends' server without calling sync unconditionally on every container restart.
* Replace the 2022 repository history with a modular structure separating Gateway wiring, `discord.py` Cog extensions, and asset storage so future Hive board games (and local SQLite persistence on the server) can be added without modifying core bot wiring.

## Non-Goals

* Implementing Hive or any other board game rules, turn management, interactive game components, or persistent database storage.
* Hosting external image storage (object buckets, CDNs, or databases) or supporting runtime otter image uploads from Discord users.
* Multi-server scaling, global slash-command rollout, or sharding.
* Exposing a public HTTP Interactions webhook server, reverse proxy (Caddy/Nginx), or custom domain/TLS setup.
* Automated GitHub Actions CI/CD deployment on push (deferred in favor of manual CLI deploys for this proof of concept).

## Open Questions

None.

## Critical User Journeys (CUJs)

### CUJ 1: Friend Invokes `/otter` in the Discord Server

* **Given:** Otter Bot is running on the always-on Beelink server connected to the Discord Gateway, `/otter` is synced to the friends' Discord server, and the container bundles validated otter images.
* **When:** A friend runs `/otter` in any channel where the bot has permission to send messages, embed links, and attach files.
* **Then:** The bot acknowledges the interaction via defer, selects a bundled otter image (avoiding immediate back-to-back repeats whenever at least two images exist), and posts a follow-up embed with the attached image and attribution footer (when present) in chat.

### CUJ 2: Developer Verifies Changes Locally Before Deploying

* **Given:** The developer has checked out the repository locally with standard OS environment variables configured (no `.env.py` in git or the container build context).
* **When:** The developer runs `ruff`, `pytest`, and optionally starts the container locally against a Dev Discord Bot token.
* **Then:** All linting, unit, and bundled-asset tests pass, and the local container connects outbound to the Dev Discord Bot without HTTPS tunneling or affecting the live friends' server.

### CUJ 3: Developer Seeds New Otter Images and Redeploys

* **Given:** The developer wants to seed or expand the bundled otter image collection in the repository.
* **When:** The developer runs the dev-only Wikimedia Commons fetch script, visually reviews and deletes any unwanted images from `assets/otters/`, prunes `assets/manifest.json`, runs validation tests, commits/pushes, and deploys to the Beelink server via manual SSH + Docker Compose commands.
* **Then:** The updated container reconnects to Discord, old dangling Docker images are pruned, and subsequent `/otter` commands in the friends' server can serve the newly added otter images.

## Technical Plan (Architecture)

### Runtime Stack

* **Base image & package manager:** `python:3.14-slim` with `uv` (`--frozen --no-dev`) for deterministic builds. Pre-built `cp314` binary wheels for `discord.py` transitive dependencies (`aiohttp`, `yarl`, `multidict`) across `linux/amd64` and `linux/arm64` are verified during container builds; if `cp314` `arm64` wheels are unavailable at build time, fall back to `python:3.13-slim`.
* **Discord framework:** `discord.py` (`>= 2.5`) using `commands.Bot` and `app_commands` with non-privileged default intents (`message_content = False`).
* **Logging & recovery:** Standard Python logging configured via `discord.utils.setup_logging()` writing to `stdout` (captured by Docker JSON log rotation), relying on `discord.py`'s built-in exponential-backoff Gateway reconnection and Docker Compose `restart: unless-stopped`.
* **No inbound HTTP ports:** The bot connects outbound to Discord over WebSockets (TLS), exposing zero inbound ports and requiring no reverse proxy, TLS certificates, or domain/DNS setup.

### Three-Layer Component Boundaries

1. **Bot & Configuration Shell (`config.py`, `bot.py`, `__main__.py`):**
   * `config.py` reads configuration exclusively from OS environment variables (`DISCORD_BOT_TOKEN`, `DISCORD_GUILD_ID`, optional `ASSETS_DIR`) and fails fast on startup listing missing or invalid variable names without printing secret values.
   * `bot.py` configures `OtterBot` with non-privileged intents, loads Cog extensions, copies global application commands into the target guild tree in memory during startup (without calling remote sync) so guild-scoped interactions resolve at runtime, and attaches a tree-level error handler that returns user-facing ephemeral error messages omitting stack traces and secrets.
2. **Command Extensions (`cogs/otter.py`, future `cogs/hive.py`):**
   * Registers the `/otter` slash command inside a dedicated Cog.
   * Defers the interaction immediately to decouple file upload from Discord's 3-second acknowledgment deadline, then posts the selected otter image as an embed attachment with author and license attribution when present.
   * Future Hive commands and interactive `discord.ui.View` components plug in as an additional Cog extension without modifying core bot wiring.
3. **Asset Layer (`assets.py`, `assets/otters/`, `assets/manifest.json`):**
   * A concrete `LocalOtterAssetStore` validates `assets/otters/` once at startup (non-empty, image extensions only, per-file cap `<= 500_000` bytes, total directory cap `<= 25_000_000` bytes, rejecting hidden files, subdirectories, and 0-byte files).
   * Loads attribution metadata from `assets/manifest.json` (stored outside `assets/otters/` so the image directory stays strictly image files).
   * Selects images via an in-memory non-repeating shuffle-bag (handling single-image directories and reshuffle boundaries deterministically).

### Dev-Time Asset Sourcing & Preparation Pipeline

Image sourcing and resizing run strictly as a developer-time script (`scripts/fetch_otters.py`, excluded from the production container via `.dockerignore`) using dev-only dependencies (`httpx`, `Pillow`):

1. Queries the Wikimedia Commons MediaWiki API against curated otter photo categories, filtering to photographic MIME types (`image/jpeg`, `image/png`, `image/webp`) and open licenses (CC0, Public Domain, CC-BY, CC-BY-SA).
2. Resizes photos to at most `1024px` on the longest edge and compresses them to JPEG `<= 500_000` bytes with ASCII URL-safe filenames in `assets/otters/`.
3. Records `{source_url, author, license}` in `assets/manifest.json` so `CC-BY` / `CC-BY-SA` images always carry required attribution in the embed footer.
4. After running the script, the developer visually inspects `assets/otters/`, deletes any blurry or off-topic photos, and runs the manifest-prune mode so `assets/manifest.json` matches the remaining files before committing.

### Out-of-Band Guild Slash-Command Sync

Slash-command syncing is decoupled from container restarts to avoid Discord command-sync rate limits. A standalone CLI module (`src/otter_bot/cli/sync_commands.py`) performs a REST-only login (without opening a Gateway WebSocket or loading image assets), registers extensions, copies commands to `DISCORD_GUILD_ID`, syncs to that guild, and closes. On the Beelink server, it runs inside the container via `docker compose run --rm`.

### Data Flow Diagram

```text
  [Friend in Discord]                     [Developer Workstation]
          |                                   |              |
     /otter slash                             | (1) Manual   | (2) Explicit
       command                                |     SSH/CLI  |     guild sync
          v                                   v              v
  +---------------+   Outbound WebSocket   +--------------------------+
  |  Discord API  | <====================> |  Beelink Home Server     |
  |  & Gateway    |   (TLS, zero inbound   |  Linux + Docker Compose  |
  +---------------+    ports/forwarding)   |                          |
          ^                                |  +--------------------+  |
          |                                |  | Docker Container   |  |
          |  defer() -> followup           |  | python:3.14-slim   |  |
          |  Embed + discord.File          |  | discord.py         |  |
          |                                |  +---------+----------+  |
          |                                |            v             |
          |                                |  +--------------------+  |
          +--------------------------------|- | cogs/otter.py      |  |
                                           |  | LocalOtterAsset    |  |
                                           |  | Store (assets/)    |  |
                                           |  +--------------------+  |
                                           +--------------------------+
```

### Hosting Strategy & Local Parity

* **Primary host — Self-Hosted Beelink Linux Server:**
  * Dedicated Linux mini-PC (Ubuntu/Debian) running Docker Engine and Docker Compose (`restart: unless-stopped`, JSON log rotation `max-size: 10m`, `max-file: 3`), replacing the earlier free-tier cloud VM plan now that local server hardware is available.
  * Zero inbound ports or router port forwarding required because the bot connects outbound to Discord over WebSockets; SSH stays restricted to the LAN (or private VPN such as Tailscale/WireGuard) with key-only auth.
  * `docker` systemd service enabled on boot (`sudo systemctl enable --now docker`) paired with Beelink BIOS AC power-loss auto-boot so the bot recovers automatically after reboots or power interruptions.
  * Manual SSH deploys (`git pull --ff-only` -> `docker compose up -d --build` -> `docker image prune -f`). Because the deployment is standard Docker Compose, the stack remains portable to any Linux host or cloud VM if ever needed.
* **Local verification & live testing:**
  * `pytest` validates config parsing, asset rules, non-repeating selection, guild-command binding, error handling, command sync, and the fetch script offline.
  * Live end-to-end testing runs the container locally via `docker compose up --build` against a separate **Dev Discord Bot** token in `.env`, without affecting the live friends' server.

## Alternatives Considered

### Alternative A: Scale-to-Zero Serverless Hosting (Google Cloud Run Always Free / Render Free)

* **Pros:** Managed HTTPS ingress and container deployment with no host OS patching; Cloud Run Always Free covers low-volume HTTP traffic at \$0/month.
* **Cons:** Render Free has 30–60s cold starts that violate Discord's 3-second HTTP Interaction deadline. Cloud Run requires a billing account, enforces a 0.5 GB Artifact Registry free storage cap, throttles CPU after HTTP responses (breaking Discord Type 5 `DEFERRED_CHANNEL_MESSAGE_WITH_SOURCE` background uploads), and is unsuited for an always-on WebSocket Gateway or persistent local-disk SQLite storage for future Hive games.
* **Reason for Rejection:** Self-hosting on the always-on Beelink server removes cold-start timeouts, avoids cloud account/billing overhead, and supports local disk persistence for Hive later.

### Alternative B: Inbound Discord HTTP Interactions with Litestar + Caddy

* **Pros:** Builds hands-on experience with Litestar, Ed25519 webhook verification, and Caddy reverse-proxy TLS; remains portable to serverless platforms later.
* **Cons:** Requires managing DNS/DuckDNS, opening public ports `80`/`443` (and router port forwarding on a home server), maintaining TLS certificates, hand-rolling `multipart/form-data` payloads and future Hive message components, and using an HTTPS tunnel for live local Discord testing.
* **Reason for Rejection:** On an always-on Beelink server, `discord.py` over an outbound WebSocket Gateway removes all inbound port, router forwarding, DNS, TLS, signature, and tunneling overhead while providing built-in `discord.ui.View` components for Hive.

### Alternative C: External Cloud Storage ("Mini Storage" Bucket or Database) for Otter Pictures

* **Pros:** Supports adding or rotating large numbers of otter images at runtime without rebuilding or redeploying the container.
* **Cons:** Adds another cloud service, IAM credentials, upload tooling, and runtime network failure modes for a single friends' server proof of concept.
* **Reason for Rejection:** Bundling size-capped otter images inside the container removes external infrastructure for a single-server proof of concept and exercises the git-to-container redeploy workflow.

### Alternative D: Live External Image API Fetch on Every `/otter` Command

* **Pros:** Large variety of otter images without redeploying the container or storing image files in git.
* **Cons:** Introduces runtime API keys, rate limits, third-party latency/outages, and the risk of unfiltered or non-otter search results appearing live in chat.
* **Reason for Rejection:** A dev-time Wikimedia Commons fetch script with manual visual review before commit provides open-license attribution and zero runtime external API dependencies.

### Alternative E: Retaining or Archiving the 2022 `discord.py` `$hello` Prototype History

* **Pros:** Preserves the original 2022 commit history for reference.
* **Cons:** The 2022 prototype used `$hello` prefix commands requiring the privileged Message Content intent, with no containerization, tests, or modular layout.
* **Reason for Rejection:** Erasing the 2022 history via an orphan `main` branch avoids carrying forward legacy files and history with no reusable value.

### Alternative F: Automated GitHub Actions CI/CD Deployment on Push

* **Pros:** Automatically deploys changes to the server on every push to `main`.
* **Cons:** Adds SSH/VPN deploy-key or self-hosted runner setup and workflow maintenance before the base container and server setup are validated manually.
* **Reason for Rejection:** Manual CLI deployment over SSH (`git pull` + `docker compose up -d --build`) is sufficient for this proof of concept and can be automated later.

### Alternative G: Free-Tier Cloud VMs (Oracle Cloud Always Free / GCP `e2-micro` Always Free)

* **Pros:** Public datacenter power and network uptime at \$0/month without owning local hardware.
* **Cons:** Oracle Cloud Always Free Ampere A1 instances face 7-day idle reclamation unless upgraded to Pay-As-You-Go; fallback AMD `VM.Standard.E2.1.Micro` and GCP `e2-micro` instances are constrained to 1 GB RAM (requiring swap files for Docker builds); GCP carries easy billing traps (Balanced vs. Standard Persistent Disk, static IPv4 fees, 1 GB/month egress cap); and both require managing external cloud accounts and firewall rules.
* **Reason for Rejection (Supersedes Initial Plan):** Originally selected before local server hardware was available. Now that a dedicated Beelink Linux server is on hand, self-hosting the identical Docker Compose stack eliminates free-tier cloud quirks, RAM limits, and billing-trap maintenance while keeping full local control.

## Non-Functional Requirements

* **Security & Privacy:**
  * `.env`, `.env.*` (with `!.env.example` exception), and `.env.py` are excluded from git and Docker build contexts. Secrets (`DISCORD_BOT_TOKEN`, `DISCORD_GUILD_ID`) are injected exclusively via OS environment variables (`.env` on the Beelink server with `chmod 600`).
  * Privileged Discord intents stay disabled (`message_content = False`), and **Public Bot** is disabled in the Discord Developer Portal to prevent unauthorized server invites.
  * Container runs as a non-root user (`otter`) with zero published host ports, `read_only: true` (with a bounded `noexec,nosuid` `/tmp` tmpfs), `cap_drop: [ALL]`, and `security_opt: [no-new-privileges:true]`; no router port forwarding is configured, and SSH stays LAN/VPN-only with key-based auth behind a host firewall (`ufw`).
* **Performance & Resource Bounds:**
  * `/otter` defers immediately to stay within Discord's 3-second acknowledgment window before uploading `<= 500_000`-byte images.
  * Total bundled image budget is capped at `<= 25_000_000` bytes (`<= 100` images) to keep git history and Docker builds bounded.
  * Docker JSON log rotation (`max-size: 10m`, `max-file: 3`) prevents unbounded disk growth.
* **Rollout & Rollback:**
  * Initial repository cutover uses an orphan `main` branch and requires explicit user confirmation before `git push --force-with-lease origin main`.
  * Server rollback uses `git revert <bad-sha>` (or `git checkout main` after any inspection so `git pull` never fails on detached `HEAD`), followed by `docker compose up -d --build` and re-running `sync_commands` if command definitions changed.

## Risks & Mitigations

* **Home power or internet outage:** Self-hosting on a home Beelink server means the bot is offline during residential ISP or power interruptions. *Mitigation:* Enable `docker` on boot (`sudo systemctl enable --now docker`), configure AC power-loss auto-boot in the Beelink BIOS, rely on `restart: unless-stopped` and `discord.py`'s built-in exponential-backoff Gateway reconnection once connectivity returns, and optionally connect the Beelink and router to a small UPS.
* **Stale Docker images and log accumulation on host disk:** Repeated on-host builds can accumulate dangling layers and logs over time. *Mitigation:* Enforce Docker JSON log rotation (`max-size: 10m`, `max-file: 3`) in `docker-compose.yml` and run `docker image prune -f` during deploys.
* **Unbounded binary growth in git:** Committing many or large otter images permanently expands git history and container layers. *Mitigation:* Enforce per-file (`<= 500_000` bytes) and total (`<= 25_000_000` bytes, `<= 100` files) limits in `LocalOtterAssetStore` and `tests/test_bundled_assets.py`.
* **Discord Gateway disconnects, rate limits, and malformed assets:** Prolonged network hiccups or corrupt asset files could break `/otter`. *Mitigation:* Rely on `discord.py`'s built-in exponential-backoff reconnection, keep command sync out-of-band from restarts, and validate all bundled assets and `assets/manifest.json` at startup and in tests before deploying.

## Future Improvements

* **Gateway liveness watchdog & Docker `HEALTHCHECK` (Watchlist):** Revisit adding an active Gateway connectivity watchdog (e.g., exiting non-zero after sustained disconnects so `restart: unless-stopped` recovers wedged sessions) if unattended server operation ever exhibits stuck WebSocket states that `discord.py`'s built-in reconnect does not resolve.
* **Hive board game (`cogs/hive.py`):** Add two-player hex-grid game state stored in local SQLite on a persistent Docker volume, interactive move selection via `discord.ui.View`, and board image rendering via `Pillow`.
* **Automated CI/CD:** Add GitHub Actions to run `ruff` and `pytest` on pull requests and optionally build/push multi-arch images (`amd64`/`arm64`) to GHCR.
* **External image storage:** If the otter image library grows past 25 MB, replace `LocalOtterAssetStore` with an object-storage-backed store.

## Detailed Implementation Plan

All files below form the repository created on an orphan `main` branch (erasing the 2022 `$hello` `main.py` commit history on `origin/main`). `docs/designs/otter_bot_poc.md` is preserved on the new `main` branch. Before committing, the developer must move or delete the untracked local `.env.py` file outside the workspace and revoke any reused 2022 Discord bot token in the Discord Developer Portal.

### Phase 1: Orphan Cutover, Repo Hygiene & Core Bot Runtime

*Goal:* Establish the new orphan `main` branch, packaging, core bot runtime, and passing unit tests (`ruff` + `pytest` >= 85% coverage).

#### 1. Orphan Branch Cutover (`main.py` removed from history; `docs/designs/otter_bot_poc.md` preserved)

* **Type / Scope**: Repository History Cutover
* **Proposed Changes**: Verify `.env.py` is removed from the workspace. Create an orphan branch (`git checkout --orphan main-clean`), preserve `docs/designs/otter_bot_poc.md`, commit Phase 1 files, rename to `main` (`git branch -M main`), and obtain explicit user confirmation before `git push --force-with-lease origin main`.

#### 2. `.gitignore` (Create)

* **Type / Scope**: Repository Hygiene Configuration
* **Proposed Changes**: Ignore `.env`, `.env.*`, `!.env.example` (negation immediately after `.env.*` so the template stays tracked), `.env.py`, `.venv/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `.ruff_cache/`, `.coverage`, `.DS_Store`, and `Thumbs.db`.

#### 3. `.dockerignore` (Create)

* **Type / Scope**: Container Build Hygiene
* **Proposed Changes**: Exclude `.git/`, `.env`, `.env.*`, `.env.py`, `.venv/`, `tests/`, `docs/`, `scripts/`, `README.md`, `__pycache__/`, `.pytest_cache/`, `.ruff_cache/`, and `.coverage` to prevent secret leaks and reduce Docker build context size.

#### 4. `.env.example` (Create)

* **Type / Scope**: Environment Variable Contract
* **Proposed Changes**: Tracked template listing `DISCORD_BOT_TOKEN=your-bot-token`, `DISCORD_GUILD_ID=123456789012345678`, and optional `ASSETS_DIR=assets/otters`.

#### 5. `pyproject.toml` & `uv.lock` (Create)

* **Type / Scope**: Python Package & Tooling Specification
* **Proposed Changes**:
  * Build backend: `uv_build` (`requires = ["uv_build>=0.13.0,<0.14.0"]` for `src/otter_bot`), `requires-python = ">=3.14"`.
  * Single runtime dependency: `discord.py>=2.6`.
  * `dev` dependency group: `pytest`, `pytest-asyncio`, `pytest-cov`, `ruff`, `httpx`, `pillow`.
  * `[tool.pytest.ini_options]`: `asyncio_mode = "auto"`, `testpaths = ["tests"]`.
  * `[tool.ruff]`: `target-version = "py314"`, `line-length = 100`, `[tool.ruff.lint] select = ["E", "F", "I", "UP", "B", "ASYNC", "SIM", "PTH", "RUF", "PT"]`.
  * Generate `uv.lock` via `uv lock`.

#### 6. `src/otter_bot/__init__.py` & `src/otter_bot/__main__.py` (Create)

* **Type / Scope**: Package Entrypoint
* **Proposed Changes**: Package marker plus entrypoint calling `discord.utils.setup_logging()`, loading `Settings.from_env()`, initializing `LocalOtterAssetStore`, instantiating `OtterBot`, and calling `bot.run(settings.discord_bot_token, log_handler=None)`.

#### 7. `src/otter_bot/config.py` (Create)

* **Type / Scope**: Configuration & Startup Validation
* **Proposed Changes**: Frozen `Settings` dataclass (`discord_bot_token: str`, `discord_guild_id: int`, `assets_dir: Path = Path("assets/otters")`, `manifest_path: Path = Path("assets/manifest.json")`) with `Settings.from_env()`. Strip whitespace on `DISCORD_BOT_TOKEN`, validate `DISCORD_GUILD_ID > 0`, and aggregate all missing or invalid variable names into a single `ValueError` without printing values.

#### 8. `src/otter_bot/assets.py` (Create)

* **Type / Scope**: Bundled Image Store & Validation
* **Proposed Changes**:
  * `OtterAsset` frozen dataclass: `path: Path`, `filename: str`, `size_bytes: int`, `author: str | None = None`, `license: str | None = None`, `source_url: str | None = None`.
  * Concrete `LocalOtterAssetStore(assets_dir: Path, manifest_path: Path | None = None, rng: random.Random | None = None)`:
    * At startup, validate `assets_dir` exists and is non-empty; reject symlinks, subdirectories, hidden dotfiles (`.` prefix), extensions outside `{".png", ".jpg", ".jpeg", ".webp", ".gif"}`, filenames outside `^[A-Za-z0-9_-]+\.(png|jpg|jpeg|webp|gif)$`, 0-byte files, files `> 500_000` bytes, total directory size `> 25_000_000` bytes, and `> 100` files.
    * If `manifest_path` exists, parse JSON matching `dict[str, {"source_url": str, "author": str, "license": str}]` (raising `ValueError` on malformed JSON) and attach metadata to matching filenames; require non-empty `author` and `license` for any `CC-BY` / `CC-BY-SA` entry.
    * `count() -> int` and `pick_random() -> OtterAsset`: in-memory shuffle-bag; if `count == 1`, return the sole asset; when reshuffling with `count >= 2`, swap index 0 with index 1 if the first item equals the previous bag's last drawn asset.

#### 9. `src/otter_bot/bot.py` (Create)

* **Type / Scope**: Discord Gateway Client Shell
* **Proposed Changes**:
  * `OtterBot(commands.Bot)` initialized with `command_prefix=commands.when_mentioned`, `intents=discord.Intents.default()` (`message_content = False`), `help_command=None`, injecting `Settings` and `LocalOtterAssetStore` (`asset_store: LocalOtterAssetStore | None = None` so `sync_commands` can instantiate it without loading assets).
  * In `setup_hook()`: load `otter_bot.cogs.otter` and call `self.tree.copy_global_to(guild=discord.Object(id=self.settings.discord_guild_id))` (without calling `sync()`) so guild-scoped `/otter` interactions resolve in `_guild_commands[guild_id]` at runtime.
  * Attach `self.tree.on_error`: log exception via stdlib `logging`, check `interaction.response.is_done()`, and send `"Could not fetch an otter picture right now. Please try again."` ephemerally via `interaction.followup.send(..., ephemeral=True)` if already acknowledged/deferred, else `interaction.response.send_message(..., ephemeral=True)`.

#### 10. `src/otter_bot/cogs/__init__.py` & `src/otter_bot/cogs/otter.py` (Create)

* **Type / Scope**: `/otter` Slash Command Extension
* **Proposed Changes**:
  * `OtterCog(commands.Cog)` registering `@app_commands.command(name="otter", description="Post a random otter picture")`.
  * Handler calls `await interaction.response.defer()`, picks an `OtterAsset`, builds `discord.File(asset.path, filename=asset.filename)` and `discord.Embed(title="Random Otter", color=0x5B8C5A)` with `embed.set_image(url=f"attachment://{asset.filename}")` and optional footer `"Photo: {author} ({license})"` (when both exist) or `"Photo: {author}"` (author only), sends via `await interaction.followup.send(embed=embed, file=file)`, and logs `interaction.id`, `guild_id` (nullable), `asset.filename`, and `asset.size_bytes` via stdlib `logging`.
  * Export `async def setup(bot: OtterBot) -> None`.

#### 11. Phase 1 Tests (`tests/conftest.py`, `tests/test_config.py`, `tests/test_assets.py`, `tests/test_bot.py`, `tests/test_otter_cog.py`) (Create)

* **Type / Scope**: Core Unit Test Suite
* **Proposed Changes**:
  * `conftest.py`: Shared fixtures for mocked `discord.Interaction` and temporary valid/oversized image creation.
  * `test_config.py`: Aggregated missing/invalid env var `ValueError` without leaking secret values; whitespace stripping; `guild_id <= 0` rejection; defaults.
  * `test_assets.py`: Empty dir, subdir, dotfile, disallowed extension, 0-byte, `> 500_000` bytes, `> 25_000_000` bytes total, malformed `manifest.json`, `count == 1`, reshuffle-boundary non-repeat with seeded `rng`.
  * `test_bot.py`: `setup_hook()` guild command binding (`copy_global_to` without `sync`), `tree.on_error` fallback for both `is_done() == False` and `is_done() == True`.
  * `test_otter_cog.py`: Async test verifying `defer()`, `followup.send(...)` with `discord.File`, `attachment://` embed image URL, and attribution footer variants.

*Phase 1 Checkpoint:* `uv sync --frozen`, `uv run ruff format --check .`, `uv run ruff check .`, and `uv run pytest --cov=otter_bot --cov-report=term-missing --cov-fail-under=85` all exit with code `0`.

---

### Phase 2: Guild Sync CLI, Asset Sourcing Script & Visual Prune

*Goal:* Add out-of-band command registration, seed and visually prune the otter image collection, and validate committed assets.

#### 12. `src/otter_bot/cli/__init__.py` & `src/otter_bot/cli/sync_commands.py` (Create)

* **Type / Scope**: Out-of-Band Guild Slash-Command Sync CLI
* **Proposed Changes**: Entrypoint (`python -m otter_bot.cli.sync_commands`) that loads `Settings.from_env()`, instantiates `OtterBot(settings, asset_store=None)`, runs `async with bot: await bot.login(settings.discord_bot_token); guild = discord.Object(id=settings.discord_guild_id); synced = await bot.tree.sync(guild=guild)` (relying on `bot.login()` automatically running `OtterBot.setup_hook()`, which loads `otter_bot.cogs.otter` and calls `copy_global_to(guild=guild)`, avoiding `ExtensionAlreadyLoaded`), logs synced command names, closes in `finally`, and exits with code `0` without opening a Gateway WebSocket.

#### 13. `scripts/fetch_otters.py` (Create)

* **Type / Scope**: Dev-Only Wikimedia Commons Asset Fetch & Optimization CLI (Excluded from Docker)
* **Proposed Changes**: Standalone script (`uv run python scripts/fetch_otters.py`) using dev dependencies `httpx` and `Pillow`:
  * CLI flags: `--count` (default `20`), `--output-dir` (default `assets/otters`), `--manifest` (default `assets/manifest.json`), and `--prune-manifest` (flag: removes manifest entries whose files were deleted from `--output-dir` and exits immediately with code `0` without fetching).
  * Queries `https://commons.wikimedia.org/w/api.php` with descriptive `User-Agent: OtterBotAssetFetcher/0.1 (https://github.com/Otter_Botter)` across categories `["Category:Enhydra lutris", "Category:Lontra canadensis", "Category:Aonyx cinereus"]`.
  * Filters to photographic MIME types (`image/jpeg`, `image/png`, `image/webp`) and `extmetadata.LicenseShortName` in `{"CC0", "Public domain", "CC BY 2.0", "CC BY 3.0", "CC BY 4.0", "CC BY-SA 2.0", "CC BY-SA 3.0", "CC BY-SA 4.0"}`; strips HTML tags from `extmetadata.Artist.value`.
  * Resizes to max `1024px` longest edge, converts to RGB JPEG, steps quality (`85, 75, 65, 60`, then downscales by `0.85x` if still over) until `<= 500_000` bytes, writes sanitized ASCII filename (`[a-z0-9_-]+.jpg`), and updates `assets/manifest.json`.

#### 14. `assets/otters/*` & `assets/manifest.json` (Create — Human Visual Prune Gate)

* **Type / Scope**: Bundled Otter Images & Attribution Metadata
* **Proposed Changes**: Run `scripts/fetch_otters.py` to seed 15–30 images, visually inspect `assets/otters/` and delete any non-cute/blurry/off-topic photos, then run `--prune-manifest` before committing.

#### 15. Phase 2 Tests (`tests/test_sync_commands.py`, `tests/test_fetch_otters.py`, `tests/test_bundled_assets.py`) (Create)

* **Type / Scope**: CLI & Bundled-Asset Validation Tests
* **Proposed Changes**:
  * `test_sync_commands.py`: Mock `bot.login`, `tree.sync`, and `bot.close` (and verify no redundant `load_extension` or `copy_global_to` calls outside `bot.login()` -> `setup_hook()`) to test REST-only sync without Gateway startup.
  * `test_fetch_otters.py`: Mock Wikimedia API responses to test license filtering, HTML artist stripping, filename sanitization, JPEG compression `<= 500_000` bytes, and `--prune-manifest` exit behavior.
  * `test_bundled_assets.py`: Load committed `assets/otters/` and `assets/manifest.json` through `LocalOtterAssetStore`, asserting at least 2 images, full manifest coverage for committed files, and zero orphaned manifest entries.

*Phase 2 Checkpoint:* Human visual prune completed; `uv run ruff format --check .`, `uv run ruff check .`, and `uv run pytest --cov=otter_bot --cov-report=term-missing --cov-fail-under=85` all exit with code `0`.

---

### Phase 3: Containerization, Runbook & Beelink Server Deployment

*Goal:* Package the production image, document local and Beelink server operations, verify locally against a Dev Discord Bot, and deploy to the Beelink server.

#### 16. `Dockerfile` (Create)

* **Type / Scope**: Production Container Image
* **Proposed Changes**:
  * `FROM python:3.14-slim`, `WORKDIR /app`.
  * `COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv` (pinned minor tag).
  * `COPY pyproject.toml uv.lock ./` followed by `RUN uv sync --frozen --no-dev --no-install-project`.
  * Create non-root `otter` user, `COPY --chown=otter:otter src/ src/` and `COPY --chown=otter:otter assets/ assets/`, then `RUN uv sync --frozen --no-dev --no-editable`.
  * `ENV PATH="/app/.venv/bin:$PATH"`, `USER otter`, `CMD ["python", "-m", "otter_bot"]`.

#### 17. `docker-compose.yml` (Create)

* **Type / Scope**: Container Runtime & Server Deployment Config
* **Proposed Changes**: Single `otter-bot` service with `build: .`, `env_file: .env`, `init: true`, `restart: unless-stopped`, `read_only: true` (with a `noexec,nosuid` `/tmp` tmpfs), `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`, `logging: driver: json-file` (`max-size: "10m"`, `max-file: "3"`), and zero published ports.

#### 18. `README.md` (Create)

* **Type / Scope**: Developer & Operations Runbook
* **Proposed Changes**: Document:
  * Discord Developer Portal setup for both Prod and Dev bots (disable **Public Bot**, keep **Message Content Intent** disabled, invite via OAuth2 scopes `bot` + `applications.commands`, channel permissions **Send Messages**, **Embed Links**, **Attach Files**).
  * Local setup (`.env` from `.env.example`, `uv sync`, `ruff`, `pytest`).
  * Seeding, visually pruning, and syncing `assets/manifest.json` with `scripts/fetch_otters.py`.
  * Running `docker compose run --rm otter-bot python -m otter_bot.cli.sync_commands` and `docker compose up --build` locally against the Dev Discord Bot.
  * Step-by-step manual deployment and rollback (`git revert` + `docker compose up -d --build`) for the self-hosted **Beelink Linux server** (noting `docker` systemd auto-start, BIOS AC power-loss recovery, and zero router port forwarding).

### Verification Plan

* **Compilation/Build:**
  * `uv sync --frozen` exits with code `0` on Python 3.14 without compiling C extensions from source.
  * `docker compose build` succeeds, and `docker compose run --rm --entrypoint sh otter-bot -c "find /app -name '.env*'"` returns empty output (confirming no `.env*` or `.env.py` files exist anywhere under `/app`).
* **Static Analysis & Linting:**
  * `uv run ruff format --check .` and `uv run ruff check .` pass with zero errors or warnings.
* **Unit & Asset Tests:**
  * `uv run pytest --cov=otter_bot --cov-report=term-missing --cov-fail-under=85` passes all unit and bundled-asset validation tests with `>= 85%` line coverage across `src/otter_bot/`.
* **Local & Server E2E Verification:**
  * Run `docker compose run --rm otter-bot python -m otter_bot.cli.sync_commands` against the Dev Discord Bot / test server and verify `/otter` appears in the test server's slash-command list after sync completes.
  * Run `docker compose up --build` locally, invoke `/otter` multiple times in the test server, and confirm distinct otter images render with attribution footers and logs appear on `stdout`.
  * Deploy to the Beelink server via `git pull --ff-only` + `docker compose up -d --build`, run `docker compose run --rm otter-bot python -m otter_bot.cli.sync_commands` for the friends' server, and verify `/otter` delivers bundled otter images in the friends' server without errors.

--------------------------------------------------------------------------------

*Drafted with EGM (Elephant & Goldfish Model)*
