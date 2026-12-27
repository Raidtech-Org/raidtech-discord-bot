# ⚡ Raidtech Discord Bot

<p align="center">
  <strong>One bot. One Discord connection. Multiple services.</strong><br>
  A modular Discord automation hub for the Raidtech ecosystem.
</p>

<p align="center">
  <a href="https://github.com/raidoudou/raidtech-discord-bot"><img alt="GitHub repository" src="https://img.shields.io/badge/GitHub-Raidtech%20Discord%20Bot-181717?logo=github"></a>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="discord.py" src="https://img.shields.io/badge/discord.py-2.6.4-5865F2?logo=discord&logoColor=white">
  <img alt="Docker" src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white">
  <img alt="License" src="https://img.shields.io/badge/License-Modular-lightgrey">
</p>

Raidtech Discord Bot brings multiple Raidtech services together in a single, extensible Discord application. Instead of running a separate bot process for every integration, each feature lives in its own module while sharing the same Discord client, configuration layer and HTTP session.

Built for self-hosters, homelabs and the Raidtech ecosystem. 🖥️

---

## ✨ Features

![Two messages of the bot: a Seerr request with what is missing season by season, and a season that just arrived in Jellyfin, with the people it concerns](docs/images/messages.png)

<sub>Drawn from the texts the bot sends, with made-up people and series. Its messages are in French.</sub>

### 📡 Uptime Kuma integration

Keep your infrastructure status visible directly in Discord.

- Publishes a rich status dashboard in a configured text channel.
- Refreshes the dashboard automatically.
- Supports a public Uptime Kuma Status Page or an authenticated API connection.
- Updates the bot's Discord presence with live service statistics.
- Preserves the dashboard message between restarts.
- Downloads and caches status-page branding assets.

### 🚀 Raidtech Roadmap notifications

Bring product updates and releases straight to your community.

- Polls the Roadmap API on a configurable schedule.
- Announces events when their status becomes `Released`.
- Detects both new releases and changes to previously announced releases.
- Uses SQLite fingerprints to prevent duplicate notifications.
- Retries failed Discord deliveries without marking them as sent.
- Generates a page screenshot with Playwright and attaches it when available.

### 🔗 One Discord identity (optional)

Link Discord once, use it everywhere in Raidtech.

- Recognizes people through the link already used by JellyfinSecurity and Raidtech RPC (Discord → Authentik → Jellyfin).
- That single link gives Discord sign-in on Jellyfin, mentions on Discord and Rich Presence.
- Copies verified Discord IDs into Seerr, so Seerr's own notifications mention the right people.
- `/lier` shows your link status with a button to link; `/notifs on|off` turns mentions and private messages on or off.

### 📺 Media releases (optional)

Announces what comes out, and tells the people who care.

- One message per release from [Raidtech Calendar](https://github.com/raidoudou/raidtech-calendar), edited as it moves from *pending* to *available in Jellyfin* (or *missing*).
- Announced when the episode airs if the calendar knows its time, otherwise at 09:00 on its release day.
- Pings an admin role when a release is out but not in Jellyfin yet, and again when it goes missing.
- Pings people once, when it becomes available: Seerr requesters and watchlists, Jellyfin favorites, recent viewers of the series (only when Jellyfin library is off, otherwise that module does it).
- Buttons to open the media in Jellyfin, Seerr and the calendar.
- The first run records the backlog silently instead of flooding the channel.

### 🍿 Jellyfin library (optional)

Announces what arrives in Jellyfin, without flooding the channel.

- One message per movie, and one per series batch: episodes are grouped until nothing new arrived for a couple of minutes. Later episodes edit the message while it is still near the bottom of the channel, and get a new message once it has scrolled up.
- Says what came in: `S02E05 · Title`, `Saison 2 · E01 → E04`, `📦 Saison 2 complète`, `📦 Saisons 1 à 3 complètes`, with a badge (*Nouvelle série*, *Nouvelle saison*, *Saison complète*, *Nouveaux épisodes*).
- Movie / series / anime styles, poster and backdrop, genres, runtime, rating, quality (4K, HDR), audio and subtitle languages.
- Pings the people concerned once: Seerr requesters and watchlists, Jellyfin favorites, recent viewers of the series.
- Sends a private message to Seerr requesters with a verified Discord link when their request is available: once per movie, and once per requested season when all its aired episodes are there (later weekly episodes only mention them in the channel). `/notifs off` turns it off.
- A replaced file (better version) is not announced again. The first run records the existing library silently.

### 📥 Seerr requests (optional)

Turns each Seerr request into a to-do list (requests are auto-approved and downloaded by hand).

- One message per request, with the poster, who asked, and a ping for an admin role.
- Season by season: `✅ sur Jellyfin`, `⬇️ à télécharger (9 épisodes)`, `⬇️ manque E04, E07 → E09 (5/9 sur Jellyfin)`, `📅 E04 le 12/12`, `📅 pas encore sortie`. Movies show their digital release date.
- Edited as episodes land in Jellyfin, until everything is there (green).

### 📋 `/a-telecharger`

One private overview of everything left to add: open Seerr requests (what is missing, linked to their message) and calendar releases of the last days that are out but not in Jellyfin. Loaded with Seerr requests or Media releases. Reserved by default to members with *Manage Server* (change it in Server Settings → Integrations), and only answered in the server of the bot's channels (or `DISCORD_GUILD_ID`).

### 🧩 Modular by design

- One `commands.Bot` instance and one Discord gateway connection.
- Independent `discord.py` extensions for each feature.
- Shared `aiohttp.ClientSession` for HTTP requests.
- Centralized, typed configuration in `config.py`.
- Separate persistent data directories for each module.
- Modules can be added without creating another Discord bot.

---

## 🏗️ Architecture

```text
Raidtech Discord Bot
│
├── bot.py                     Application entry point
├── config.py                  Environment variables and settings
│
├── core/
│   └── bot.py                 Shared Discord client and extension loader
│
├── modules/
│   ├── uptime_kuma/           Uptime Kuma integration
│   │   ├── __init__.py
│   │   ├── embed_builder.py
│   │   ├── models.py
│   │   ├── providers.py
│   │   └── state.py
│   │
│   ├── roadmap/               Roadmap release notifications
│   │   └── __init__.py
│   │
│   ├── identity/              Discord ↔ Jellyfin ↔ Seerr directory, /lier, /notifs
│   │   ├── __init__.py
│   │   ├── resolver.py
│   │   └── service.py
│   │
│   ├── media_releases/        Release announcements from Raidtech Calendar
│   │   ├── __init__.py
│   │   └── logic.py
│   │
│   ├── jellyfin_library/      What arrives in Jellyfin, grouped per series
│   │   ├── __init__.py
│   │   ├── logic.py
│   │   └── sources.py         Jellyfin / Seerr API clients (shared)
│   │
│   ├── seerr_requests/        Seerr requests as a to-do list
│   │   ├── __init__.py
│   │   └── logic.py
│   │
│   └── todo/                  /a-telecharger overview
│       ├── __init__.py
│       └── logic.py
│
├── tests/                     pytest suite for the optional modules
├── data/                      Runtime data (not versioned)
├── docs/
│   └── ADDING_MODULES.md      Module development guide
│
├── compose.yaml
├── Dockerfile
├── constraints.txt           Exact versions of every dependency (generated)
├── requirements.txt
└── .env.example
```

### How it works

1. `bot.py` loads environment variables and creates the application settings.
2. `core/bot.py` creates the single Discord client.
3. During `setup_hook()`, the bot opens one shared HTTP session.
4. Each extension is loaded and registers its own Cog and background tasks.
5. Optional modules are loaded only when their settings exist, and slash commands are synced once every module is loaded.
6. Modules run independently while sharing the same bot instance. Other modules reach the account directory through `bot.identity`.
7. When the bot shuts down, the shared HTTP session is closed.

---

## 🚀 Quick start

### Requirements

- Docker Engine and Docker Compose
- A Discord application and bot token from the [Discord Developer Portal](https://discord.com/developers/applications)
- An Uptime Kuma Status Page URL, or an Uptime Kuma API URL and API key
- A Roadmap API endpoint returning a JSON array of events
- The public base URL of your Roadmap website
- Optional, for the Identity module: an Authentik instance with a Discord source, the JellyfinSecurity (TwoFactorAuth) plugin, and/or Seerr
- Optional, for Media releases: Raidtech Calendar with `BOT_API_TOKEN` set

### 1. Clone the repository

```bash
git clone https://github.com/raidoudou/raidtech-discord-bot.git
cd raidtech-discord-bot
```

### 2. Configure the environment

```bash
cp .env.example .env
```

Edit `.env` and provide your own values. At minimum, configure the Discord token, one Uptime Kuma connection method and the Roadmap URLs.

> [!WARNING]
> Never commit your `.env` file, Discord token, API keys or other credentials. The repository includes an `.env.example` template for reference. Keep real secrets private.

### 3. Start the bot

```bash
docker compose up -d --build
```

### 4. Follow the logs

```bash
docker compose logs -f
```

That's it. The bot will connect to Discord and load the configured modules.

---

## ⚙️ Configuration

All settings are loaded from environment variables. See [`.env.example`](.env.example) for the complete template.

| Variable | Required | Description |
|---|:---:|---|
| `DISCORD_BOT_TOKEN` | Yes | Private Discord bot token |
| `KUMA_STATUSPAGE_URL` | One Kuma mode | Public Uptime Kuma Status Page URL |
| `KUMA_API_URL` | One Kuma mode | Uptime Kuma API base URL |
| `KUMA_API_KEY` | With API URL | Uptime Kuma API key |
| `KUMA_DISCORD_CHANNEL_ID` | No | Channel receiving the Kuma dashboard |
| `KUMA_BUTTON_URL` | No | URL opened by the dashboard button |
| `KUMA_REFRESH_INTERVAL` | No | Dashboard refresh interval in seconds (default: `30`) |
| `KUMA_DATA_DIR` | No | Persistent Kuma data directory |
| `ROADMAP_API_URL` | Yes | API endpoint returning Roadmap events |
| `ROADMAP_BASE_URL` | Yes | Public base URL used to build release links |
| `ROADMAP_DISCORD_CHANNEL_ID` | No | Channel receiving release notifications |
| `ROADMAP_POLL_SECONDS` | No | Roadmap polling interval in seconds (default: `300`) |
| `ROADMAP_DB_PATH` | No | SQLite database path |
| `TZ` | No | Container timezone (default: `Europe/Paris`) |

**Uptime Kuma connection:** configure either `KUMA_STATUSPAGE_URL`, or both `KUMA_API_URL` and `KUMA_API_KEY`.

### Optional modules

These modules only load when configured, so the bot keeps working without them.

**🔗 Identity**: one Discord identity across the Raidtech services. A person counts as *linked* when their Discord account is tied to their Jellyfin account through the same chain as JellyfinSecurity and Raidtech RPC (Discord → Authentik Discord source → Authentik uid → TwoFactorAuth `SsoLinks` → Jellyfin user). That single link enables Discord sign-in on Jellyfin, mentions, and Raidtech RPC. Only linked people are mentioned or messaged. Anyone can type any Discord ID in their Seerr profile, so that ID is only a hint: `/lier` tells its owner that the link is missing. With Seerr alone (no Authentik + TwoFactorAuth), nobody is mentioned. Verified IDs are copied into Seerr so its own notifications mention the right people. A source that fails (Authentik down, broken mount) never unlinks anybody. Commands: `/lier` shows your link status with a button to link, `/notifs on|off` turns mentions and private messages on or off.

| Variable | Description |
|---|---|
| `AUTHENTIK_URL`, `AUTHENTIK_TOKEN` | Authentik API. Use a dedicated service account limited to `view_user` + `view_useroauthsourceconnection` |
| `AUTHENTIK_DISCORD_SOURCE` | Slug of the Discord source (default: `discord`) |
| `TWOFACTOR_USERS_DIR` | Read-only mount of the TwoFactorAuth plugin's `users` folder (default in compose: `/twofactor`) |
| `JELLYFIN_OIDC_PROVIDER_ID` | JellyfinSecurity provider id (default: `connect-with-discord`) |
| `SEERR_URL`, `SEERR_API_KEY` | Seerr / Jellyseerr API |
| `IDENTITY_SYNC_SEERR` | Copy verified Discord IDs into Seerr (default: `true`) |
| `DISCORD_LINK_URL` | Link page shown by `/lier` (Jellyfin preferences, where the RPC panel lives) |
| `IDENTITY_REFRESH_SECONDS` | Refresh interval (default: `600`) |

**📺 Media releases**: posts each release from [Raidtech Calendar](https://github.com/raidoudou/raidtech-calendar) in a channel, as one message that is edited as it moves from *pending* to *available in Jellyfin* (or *missing*). People who requested the media on Seerr, have it in their watchlist or favorites, or watched the series recently are pinged once, when it becomes available (by Jellyfin library instead when that module is on). The role in `MEDIA_RELEASES_ROLE_ID` is pinged when a release is out but not in Jellyfin yet, and again when it goes missing. The first run never floods the channel with the backlog. A release Discord refuses (missing permission, outage) is retried until it goes through or leaves the calendar feed (7 days).

| Variable | Description |
|---|---|
| `MEDIA_RELEASES_CHANNEL_ID` | Channel receiving the announcements |
| `CALENDAR_API_URL` | `https://<calendar>/api/announcements` |
| `CALENDAR_API_TOKEN` | Same value as `BOT_API_TOKEN` in the calendar |
| `MEDIA_RELEASES_POLL_SECONDS` | Polling interval (default: `300`) |
| `MEDIA_RELEASES_LOOKBACK_DAYS` | Releases older than this are not announced late (default: `2`) |
| `MEDIA_RELEASES_ROLE_ID` | Role pinged when a release is out but not in Jellyfin, then when it goes missing (optional) |

**🍿 Jellyfin library**: announces what arrives in Jellyfin, grouped per series, and pings the people concerned. Seerr (`SEERR_URL`, `SEERR_API_KEY`) is optional but recommended: it gives TMDB images, the Seerr button, "season complete" detection and Seerr requesters / watchlists.

| Variable | Description |
|---|---|
| `JELLYFIN_LIBRARY_CHANNEL_ID` | Channel receiving the announcements |
| `JELLYFIN_URL`, `JELLYFIN_API_KEY` | Jellyfin API, as reached from the container |
| `JELLYFIN_PUBLIC_URL` | Jellyfin URL used for links (default: `JELLYFIN_URL`) |
| `SEERR_PUBLIC_URL` | Seerr URL used for links (default: `SEERR_URL`) |
| `JELLYFIN_ANIME_LIBRARIES` | Library names (comma separated, matched inside the name) shown as anime (default: `anime`) |
| `JELLYFIN_LIBRARY_POLL_SECONDS` | Polling interval (default: `60`) |
| `JELLYFIN_LIBRARY_QUIET_MINUTES` | Wait after the last new episode of a series before announcing (default: `2`) |
| `JELLYFIN_LIBRARY_MERGE_HOURS` | Later episodes edit the announcement within this window (default: `6`)… |
| `JELLYFIN_LIBRARY_MERGE_RECENT` | …while it is among the last N messages of the channel; otherwise they get a new message (default: `3`) |
| `WATCHING_DAYS` | A user who played an episode within this many days watches the series (default: `60`) |

**📥 Seerr requests**: one message per Seerr request listing what to download, edited as it lands in Jellyfin. Needs `SEERR_URL`, `SEERR_API_KEY`, `JELLYFIN_URL` and `JELLYFIN_API_KEY`. The first run records existing requests silently.

| Variable | Description |
|---|---|
| `SEERR_REQUESTS_CHANNEL_ID` | Channel receiving the requests |
| `SEERR_REQUESTS_ROLE_ID` | Role pinged for each new request (default: `MEDIA_RELEASES_ROLE_ID`) |
| `SEERR_REQUESTS_POLL_SECONDS` | Polling interval for new requests (default: `120`) |
| `SEERR_REQUESTS_REFRESH_MINUTES` | How often open requests are re-checked (default: `10`) |
| `SEERR_REQUESTS_TRACK_DAYS` | Requests older than this are no longer updated (default: `60`) |

`DISCORD_GUILD_ID` (optional) registers slash commands on that server instantly. Without it they are registered globally, which can take up to an hour.

#### Setting up the Authentik token

The bot only needs to read Discord connections and user ids.

1. **Directory → Users → Create Service account** named `raidtech-bot`.
2. **Directory → Groups → Create** a `raidtech-bot` group, give it a role with only `view_user` and `view_useroauthsourceconnection` (the Raidtech RPC role `raidtech-rpc-read` fits), and **add the service account to the group**.
3. **Directory → Tokens and App passwords → Create** an *API Token* for `raidtech-bot`, without expiry, and put it in `AUTHENTIK_TOKEN`.

> [!IMPORTANT]
> If the service account is not in the group, Authentik does not fail: it returns empty lists. The log then says `0 liés (vérifiés)` although people did link their account.

The bot's Discord role needs, in the announcement channel: *View Channel*, *Send Messages*, *Embed Links* and *Read Message History*. The bot checks every configured channel at startup and logs what is missing (`raidtech.permissions`). If `/lier` does not show up, re-invite the bot with the `applications.commands` scope.

Channel IDs have fallback values in `config.py`. Set your own IDs in `.env` when deploying to another Discord server.

---

## 💾 Persistent data

The Compose file mounts module data outside the container:

| Host path | Container path | Purpose |
|---|---|---|
| `./data/uptime_kuma` | `/app/data/uptime_kuma` | Dashboard state and cached branding assets |
| `./data/roadmap` | `/app/data/roadmap` | SQLite release history |
| `./data/identity` | `/app/data/identity` | People who turned mentions and private messages off (`/notifs off`) |
| `./data/media_releases` | `/app/data/media_releases` | Posted announcement messages and their status |
| `./data/jellyfin_library` | `/app/data/jellyfin_library` | Known Jellyfin items, pending batches and posted messages |
| `./data/seerr_requests` | `/app/data/seerr_requests` | Posted request messages and their last state |
| TwoFactorAuth `users` folder | `/twofactor` (read-only) | JellyfinSecurity links, read by the Identity module |

Keep the `data/` directory when updating or recreating the container. It contains state that prevents duplicate messages and allows the dashboard to reuse its existing Discord message.

The runtime data is intentionally excluded from Git.

---

## 🧑‍💻 Development

### Local Python setup

The project targets Python 3.12.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -c constraints.txt
```

On Windows, activate the environment with:

```powershell
.venv\Scripts\Activate.ps1
```

The Roadmap module uses Playwright and Chromium to capture release pages. The Docker image installs Chromium and its system dependencies automatically. For local development, install the browser with:

```bash
playwright install --with-deps chromium
```

### Run tests

```bash
python test_roadmap.py
pip install pytest && python -m pytest -q tests
```

Every push to `main` runs both in GitHub Actions.

### Add a module

The bot is designed to grow through independent extensions. A module normally consists of a Python package, a Cog, an asynchronous `setup(bot)` entry point and (when needed) its own configuration and persistent data.

Read the **[Adding Modules guide](docs/ADDING_MODULES.md)** for a complete walkthrough and code example.

---

## 🛠️ Useful commands

| Action | Command |
|---|---|
| Start / update | `docker compose up -d --build` |
| Stop | `docker compose down` |
| Follow logs | `docker compose logs -f` |
| Restart | `docker compose restart` |
| Check status | `docker compose ps` |
| Run tests | `python test_roadmap.py` and `python -m pytest -q tests` |

---

## 🔐 Security notes

- Treat Discord tokens and API keys as passwords.
- Keep secrets in `.env` or a dedicated secrets manager.
- Do not paste credentials into issues, pull requests or logs.
- Do not commit runtime databases, cached assets or local configuration.
- Give the Discord bot only the permissions it needs in each target channel.

---

## 📜 License and attribution

The `LICENSE-KUMACORD` file preserves the license and attribution for code derived from the KumaCord project. It does **not** automatically apply as a global license to every file in this repository.

Check the relevant file headers and third-party licenses before redistributing or reusing individual components. A repository-wide license should only be added once the licensing of all included code has been clarified.

---

<p align="center">
  <strong>Built for the Raidtech ecosystem.</strong><br>
  <sub>One connection. Many capabilities. No bot sprawl.</sub>
</p>
