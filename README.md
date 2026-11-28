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
│   └── roadmap/               Roadmap release notifications
│       └── __init__.py
│
├── data/                      Runtime data (not versioned)
├── docs/
│   └── ADDING_MODULES.md      Module development guide
│
├── compose.yaml
├── Dockerfile
├── requirements.txt
└── .env.example
```

### How it works

1. `bot.py` loads environment variables and creates the application settings.
2. `core/bot.py` creates the single Discord client.
3. During `setup_hook()`, the bot opens one shared HTTP session.
4. Each extension is loaded and registers its own Cog and background tasks.
5. Modules run independently while sharing the same bot instance.
6. When the bot shuts down, the shared HTTP session is closed.

---

## 🚀 Quick start

### Requirements

- Docker Engine and Docker Compose
- A Discord application and bot token from the [Discord Developer Portal](https://discord.com/developers/applications)
- An Uptime Kuma Status Page URL, or an Uptime Kuma API URL and API key
- A Roadmap API endpoint returning a JSON array of events
- The public base URL of your Roadmap website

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

Channel IDs have fallback values in `config.py`. Set your own IDs in `.env` when deploying to another Discord server.

---

## 💾 Persistent data

The Compose file mounts module data outside the container:

| Host path | Container path | Purpose |
|---|---|---|
| `./data/uptime_kuma` | `/app/data/uptime_kuma` | Dashboard state and cached branding assets |
| `./data/roadmap` | `/app/data/roadmap` | SQLite release history |

Keep the `data/` directory when updating or recreating the container. It contains state that prevents duplicate messages and allows the dashboard to reuse its existing Discord message.

The runtime data is intentionally excluded from Git.

---

## 🧑‍💻 Development

### Local Python setup

The project targets Python 3.12.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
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
python -m unittest test_roadmap.py
```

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
| Run tests | `python -m unittest test_roadmap.py` |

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
