# Hive in Otter Bot — Turn-Based Discord Board Game

* **Author:** Mackenzie Ott
* **Status:** Approved
* **Date:** 2026-12-30

--------------------------------------------------------------------------------

## Overview

Otter Bot runs on a self-hosted Beelink Linux server for a private friends' Discord server, built with Python 3.14, `uv`, and `discord.py` (`>= 2.6`) over an outbound WebSocket Gateway. This design introduces **Base Hive**, a two-player hex-tile strategy game playable asynchronously inside dedicated Discord game threads via rendered PNG boards, interactive persistent buttons/select menus, and `/hive` slash commands with autocomplete.

## Goals

* Implement complete, verified **Base Hive** rules (11 pieces per player: `1× Queen`, `3× Ant`, `2× Spider`, `2× Beetle`, `3× Grasshopper`) plus an optional **Tournament** toggle (no Queen Bee placement on turn 1).
* Keep the game engine and renderer completely decoupled from Discord so a future AI opponent or MLP expansions (Mosquito, Ladybug, Pillbug) can plug in cleanly.
* Render crisp, tightly cropped 2D hex-board PNGs using Pillow (`load_default(size=...)` built-in scalable font — zero external font files required).
* Support both **interactive UI moves** (ephemeral 2-step piece → destination select menus) and **`/hive move`** slash commands with live autocomplete, while keeping `intents.message_content = False`.
* Persist active games, move history, and player stats in **SQLite** on a writable Docker volume so matches survive container restarts seamlessly using `discord.ui.DynamicItem` persistent buttons.
* Keep each active game tidy in its own **dedicated public thread** with a pinned live-updating board message and concise 1-line turn summaries that `@mention` the next player.
* Support match controls and QoL features: Resign (with confirmation), Mutual Draw offers, `/hive stats` leaderboard, `/hive games`, and `/hive export` in standard **UHP / Boardspace relative notation**.

## Non-Goals

* MLP expansions (Mosquito, Ladybug, Pillbug) in v1.
* Built-in AI opponent or single-player sandbox mode in v1.
* Enabling Discord's privileged Message Content Intent (chat-prefix parsing).
* Embedded Discord Activities / web apps or inbound HTTP webhooks.
* Undo/takeback or automatic inactivity forfeits in v1.

## Critical User Journeys (CUJs)

### CUJ 1: Challenge & Start a Game

* **Given:** A player runs `/hive new [opponent] [tournament] [color]`.
* **When:** A specific opponent accepts (via `Accept`/`Decline` buttons), or any member clicks `Join Game` on an open lobby.
* **Then:** Colors are assigned (honoring `color` preference or randomly), the bot creates a public thread (`Hive #<id>: White vs Black`) attached to the challenge message, posts and pins the initial rendered PNG board with persistent `Make Move`, `Offer Draw`, and `Resign` buttons, and pings White to make the first move.

### CUJ 2: Take a Turn via Ephemeral UI or Slash Command

* **Given:** It is a player's turn inside an active Hive game thread.
* **When:** The player clicks **Make Move** (picking a piece, then a destination — paginated at 25 options per page when needed) **or** runs `/hive move <piece> <destination>` using live autocomplete.
* **Then:** The bot validates the move under a per-game async lock, auto-applies a forced pass if the opponent has no legal moves (logged in history as `pass`), persists the updated state and move record(s) atomically in SQLite, edits the pinned board message with a fresh cache-busted PNG attachment (`hive_g{id}_t{ply}.png`), and posts a 1-line move summary with `@mention` for the next player.

### CUJ 3: End a Game & View Stats / Export

* **Given:** A game finishes via Queen surround, simultaneous surround draw, 3-fold repetition draw, stalemate (two consecutive forced passes), mutual draw agreement, or confirmed resignation.
* **When:** The final move or action is processed.
* **Then:** The pinned board updates to the final state with action buttons disabled, the result is posted in the thread, players can inspect `/hive stats` for wins/losses/draws and the server leaderboard, and `/hive export` outputs the standard UHP GameString plus coordinate move log.

### CUJ 4: Container Restart Persistence

* **Given:** Active games exist in `/data/otter_bot.db` on the Docker named volume `hive-data`.
* **When:** The container is restarted or rebuilt and redeployed.
* **Then:** `setup_hook()` re-registers all `DynamicItem` button handlers, and clicking any button on an existing pinned board or pending challenge continues seamlessly.

## Technical Architecture

### Module Boundaries

```text
src/otter_bot/
├── hive/                    # Pure game logic, rendering, and storage (zero discord.py imports)
│   ├── __init__.py
│   ├── coords.py            # Pointy-topped axial Hex, odd-r <-> I9 labels, UHP relative dirs
│   ├── models.py            # Color, PieceKind, Piece, Move, GameStatus, MoveRecord, GameState
│   ├── engine.py            # Pure rules, legal moves, gate checks, repetition, UHP export
│   ├── renderer.py          # Pillow 2x-supersampled PNG board renderer
│   └── storage.py           # stdlib sqlite3 HiveStore (WAL, foreign_keys=ON)
└── cogs/hive/               # Discord transport & UI layer
    ├── __init__.py          # setup(bot) registering HiveCog + PERSISTENT_DYNAMIC_ITEMS
    ├── cog.py               # /hive GroupCog, game locks, shared command/UI handlers
    ├── views.py             # DynamicItem buttons, MoveSelectionView, ConfirmResignView
    └── presentation.py      # Embeds, move log lines, export/stats formatting
```

### Coordinate System & Notation

* **Engine (`coords.py`)**: Standard Red Blob Games pointy-topped **Axial `(q, r)`** coordinates (implicit `s = -q - r`).
  * Six clockwise direction vectors matching UHP edge notation:
    * `E = (+1, 0)` → `ref-`, `W = (-1, 0)` → `-ref`
    * `NE = (+1, -1)` → `ref/`, `SW = (-1, +1)` → `/ref`
    * `SE = (0, +1)` → `ref\`, `NW = (0, -1)` → `\ref`
* **Player-Facing Labels**: Bijective `odd-r` offset coordinates mapped directly from `(q, r)` and centered at **`I9`** (`col_offset = 8`, `row_offset = 9`, giving a `17×17` grid `A1`–`Q17`, ~1.5× the 11 starting pieces per player).
  * `col = q + (r - (r & 1)) // 2`, `row = r`
  * Coordinates never shift between turns. Extreme layouts beyond `A`–`Z` or row `1` gracefully overflow bijectively (`AA`, `-A`, row `0`, `-1`, etc.).
* **UHP Export**: Automatically computed relative to the pre-move board state (`wQ`, `bA1 wQ-`, `wB1 bQ` when climbing a stack, `pass` for forced passes), exported as `Base;<Status>;<Turn>[<MoveNum>];<moves...>`.

### Base Hive Rules Engine

* **Starting Pieces (11 per player)**: `1× Q` (Queen Bee), `3× A` (Soldier Ant), `2× S` (Spider), `2× B` (Beetle), `3× G` (Grasshopper). Pieces of the same kind are numbered (`A1`–`A3`, etc.) and placed in ascending order to avoid duplicate moves.
* **Opening & Queen Rule**:
  * Ply 0 placed at `I9` (`Hex(0, 0)`). Ply 1 placed adjacent to `I9`.
  * When `tournament=True`, neither player may place their Queen on turn 1.
  * Ply ≥ 2 placements must touch ≥ 1 friendly **top** piece and 0 opponent **top** pieces.
  * If a player has not placed their Queen by their 4th turn (`(ply // 2) + 1 == 4`), only Queen placement is legal.
  * A player may not move pieces on the board until their Queen has been placed.
* **One Hive Rule**: A piece may only be lifted if `len(board[origin]) > 1` (leaving the base tile intact) or removing `origin` keeps all remaining occupied hexes connected (BFS).
* **Freedom to Move**:
  * Ground slides (Queen, Ant, Spider) use the exact XOR neighbor rule on the board with the moving piece removed: destination must be empty and **exactly one** of the two shared adjacent hexes must be occupied (`(left in rem) != (right in rem)`).
  * **Queen**: 1 ground slide.
  * **Ant**: any number of ground slides (BFS).
  * **Spider**: exact depth-3 ground slide without revisiting any hex along the path.
  * **Grasshopper**: jumps in a straight hex direction over ≥ 1 occupied hex to the first empty hex.
  * **Beetle**: moves 1 step to any adjacent hex (ground or stack). Blocked by the 3D gate rule when `min(h_left, h_right) > max(h_from, h_to)`. Ground-to-ground moves (`h_from == 0` and `h_to == 0`) additionally require contact (`h_left > 0 or h_right > 0`).
* **Forced Pass & End Conditions**:
  * If the active player has no legal placements or movements, the only legal move is `PASS` (auto-applied and logged).
  * **Win**: exactly one Queen is surrounded on all 6 neighboring hexes.
  * **Simultaneous Surround Draw**: both Queens become surrounded on the same move.
  * **Stalemate Draw**: two consecutive forced passes.
  * **3-Fold Repetition Draw**: translation-normalized board + active turn key occurs 3 times.
  * **Mutual Draw / Resign**: agreed via `Offer Draw` → `Accept Draw`, or confirmed `Resign`.

### Board Rendering (`renderer.py`)

* Pillow moved from dev dependencies to runtime dependencies in `pyproject.toml`.
* Uses Pillow's built-in scalable `ImageFont.load_default(size=...)` (`Aileron Regular`), eliminating external `.ttf` font assets.
* Tightly cropped to all occupied hexes plus a 1-hex border of adjacent empty spaces (or `I9` + its 6 neighbors when empty).
* Rendered at 2× supersampling scale and downsampled with `LANCZOS` onto a Discord-dark slate background (`#1E2126`).
* Displays ivory White (`#F5EEDB`) / charcoal Black (`#2B2D31`) tiles, drawn geometric bug icons in classic accent colors (`Q` gold, `A` blue, `S` brown, `B` purple, `G` green), piece IDs (`Q`, `A1`, `B2`), coordinate labels, gold last-move highlight, and stack-height badges (`×2`, `×3`, ...).
* Discord Embed displays turn status, remaining hands per color, top-to-bottom stack contents whenever any stack height > 1, last move, and pending draw offer banner.

### Discord Commands & Persistent UI

`intents.message_content` stays `False`. All commands live under a single `GroupCog`:

| Command | Description |
| :--- | :--- |
| `/hive new [opponent] [tournament] [color]` | Direct challenge (`Accept`/`Decline`) or open lobby (`Join Game`). |
| `/hive move <piece> <destination>` | Make a move in the current game thread with live autocomplete. |
| `/hive board` | Refresh/repost the current board PNG and link to the pinned board message. |
| `/hive stats [user]` | Show individual W/L/D stats or the guild leaderboard. |
| `/hive export [game_id]` | Export UHP GameString and numbered coordinate move list. |
| `/hive games [mine_only]` | List active games in the guild with thread jump links. |

Persistent `discord.ui.DynamicItem` buttons (`hive:<action>:<game_id>`) are registered in `setup(bot)` so active games and pending challenges survive restarts:
* Challenge message: `Accept`, `Decline`, `Join Game`.
* Pinned board message: `Make Move`, `Offer Draw`, `Resign` (plus `Accept Draw` / `Decline Draw` when a draw offer is pending).
* Clicking **Make Move** opens an ephemeral `MoveSelectionView` (Step 1: piece select; Step 2: destination select, paginated at 25 options per page).

### Persistence & Deployment

* **Database**: stdlib `sqlite3` at `HIVE_DB_PATH` (default `data/otter_bot.db`, Docker `/data/otter_bot.db`) with `PRAGMA journal_mode=WAL` and `PRAGMA foreign_keys=ON`.
* **Tables**: `games` (guild/channel/thread/message IDs, players, tournament flag, status, draw offer, `state_json`, timestamps) and `moves` (`game_id`, `ply`, `color`, `piece_code`, `origin_q/r`, `dest_q/r`, `coord_notation`, `uhp_notation`, timestamp).
* **Container**: `Dockerfile` creates `/data` owned by `otter:otter`; `docker-compose.yml` mounts named volume `hive-data:/data` and sets `HIVE_DB_PATH=/data/otter_bot.db`. Root filesystem stays `read_only: true`.
* **Discord Permissions**: In addition to `Send Messages`, `Embed Links`, and `Attach Files`, grant **Create Public Threads**, **Send Messages in Threads**, and **Manage Messages** (if `Manage Messages` is missing, pinning degrades gracefully with a warning log). Run `docker compose run --rm otter-bot python -m otter_bot.cli.sync_commands` after deploying to register `/hive`.
