# 🧩 Adding a module

This guide explains how to extend Raidtech Discord Bot with a new feature while keeping the project's core architecture intact.

The guiding rule is simple:

> **One Discord client, one gateway connection, multiple independent extensions.**

A module must not create its own `commands.Bot`, call `bot.start()` or open a second Discord gateway connection. It receives the shared bot instance and plugs into it.

## 1. Understand the existing architecture

The important files are:

| File | Responsibility |
|---|---|
| `bot.py` | Loads `.env`, creates settings and starts the application |
| `config.py` | Defines and validates environment-based settings |
| `core/bot.py` | Creates the Discord client, shared HTTP session and loads extensions |
| `modules/<module_name>/` | Contains one feature as a Python package |
| `compose.yaml` | Defines persistent volumes and runtime environment |
| `requirements.txt` | Python dependencies installed in the image |

Each extension exposes an asynchronous `setup(bot)` function. The extension usually registers a `commands.Cog`, which owns its event listeners, commands and background tasks.

## 2. Create the module package

Choose a short, lowercase name using underscores.

Example:

```text
modules/
└── my_module/
    ├── __init__.py
    └── helpers.py
```

Create the package:

```bash
mkdir -p modules/my_module
touch modules/my_module/__init__.py
```

## 3. Add a Cog

Here is a minimal working module. It logs when it is loaded and unloaded.

**`modules/my_module/__init__.py`**

```python
import logging

from discord.ext import commands

log = logging.getLogger("raidtech.my_module")


class MyModuleCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        log.info("MyModule loaded.")

    def cog_unload(self):
        log.info("MyModule unloaded.")


async def setup(bot: commands.Bot):
    await bot.add_cog(MyModuleCog(bot))
```

The `setup()` function is the extension entry point. The extension loader calls it automatically when the module is loaded.

## 4. Register the extension

Open `core/bot.py` and add your module's dotted Python path to the `extensions` list inside `setup_hook()`.

For example:

```python
extensions = [
    "modules.uptime_kuma",
    "modules.roadmap",
    "modules.my_module",
]
```

An optional module is appended only when its settings exist, like `modules.identity` and `modules.media_releases`:

```python
if self.settings.my_module is not None:
    extensions.append("modules.my_module")
```

Slash commands declared with `app_commands` in a Cog are synced automatically after all extensions load (instantly on `DISCORD_GUILD_ID` when set). Other modules can reach the account directory through `bot.identity` (`None` when the Identity module is disabled).

The name must match the package path exactly. The bot will load extensions in the order listed.

If loading fails, the bot logs the exception and stops startup. Check the traceback before deploying.

## 5. Add module configuration (when needed)

Keep module-specific settings in `config.py`, rather than reading environment variables throughout the module.

For a configurable module, define a dataclass:

```python
@dataclass(frozen=True)
class MyModuleConfig:
    channel_id: int
    poll_seconds: int
```

Add it as a field on the main `Settings` dataclass:

```python
@dataclass(frozen=True)
class Settings:
    discord_token: str
    timezone: str
    kuma: KumaConfig
    roadmap: RoadmapConfig
    my_module: MyModuleConfig
```

Then instantiate it in `Settings.from_env()`, using the existing helpers such as `required()`, `optional()` and `positive_int()` where appropriate.

Example:

```python
my_module=MyModuleConfig(
    channel_id=positive_int("MY_MODULE_CHANNEL_ID", 123456789012345678),
    poll_seconds=positive_int("MY_MODULE_POLL_SECONDS", 60),
),
```

Replace the example channel ID with a suitable fallback, or make it an explicitly required setting.

Document every new variable in both `.env.example` and the main README configuration table. Never put real tokens or credentials in either file.

Inside the Cog, access the settings through the shared bot:

```python
self.settings = bot.settings.my_module
```

## 6. Reuse the shared HTTP session

The core creates one `aiohttp.ClientSession` and exposes it as `bot.http_session`.

Use it for HTTP requests:

```python
async with self.bot.http_session.get(
    "https://example.com/api",
    timeout=20,
) as response:
    response.raise_for_status()
    payload = await response.json()
```

Do not create a new session for every request. Reusing the shared session reduces connection overhead and centralizes its lifecycle.

If a third-party library requires its own client, create it during `cog_load()` and close it during `cog_unload()`.

## 7. Add a background task

For periodic work, use `discord.ext.tasks.loop`. Start it when the Cog loads and cancel it when the Cog unloads.

```python
from discord.ext import commands, tasks


class MyModuleCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.poll_loop.start()

    def cog_unload(self):
        self.poll_loop.cancel()

    @tasks.loop(seconds=60)
    async def poll_loop(self):
        # Your periodic work goes here.
        pass

    @poll_loop.before_loop
    async def before_poll_loop(self):
        await self.bot.wait_until_ready()
```

For a configurable interval, update it before starting the loop:

```python
self.poll_loop.change_interval(
    seconds=self.bot.settings.my_module.poll_seconds
)
self.poll_loop.start()
```

Always handle expected network, API and Discord errors inside the task so a temporary failure does not silently stop the feature.

## 8. Store persistent data separately

If the module needs a database, cache or state file:

- Give it a dedicated directory under `/app/data/<module_name>`.
- Create the directory at runtime with `Path.mkdir(parents=True, exist_ok=True)`.
- Mount the directory in `compose.yaml`.
- Never store persistent state only inside the container filesystem.
- Do not commit runtime data to Git.

For example, add a volume:

```yaml
volumes:
  - ./data/my_module:/app/data/my_module
```

Then use a path such as `/app/data/my_module/state.json` in the module configuration.

## 9. Add dependencies

If the module needs an external Python package:

1. Add a pinned or deliberately constrained version to `requirements.txt`.
2. Rebuild the Docker image.
3. Update the README if the dependency introduces a new setup requirement.

```bash
docker compose up -d --build
```

If the dependency needs operating-system packages or browser binaries, update the `Dockerfile` too.

## 10. Test before deploying

At minimum:

- Confirm the module imports successfully.
- Confirm the bot logs that the extension loaded.
- Test the feature's normal path.
- Test API timeouts, invalid responses and Discord permission errors.
- Verify that persistent data survives a container recreation.
- Confirm that unloading the Cog cancels tasks and closes module-owned resources.

Run the existing Roadmap tests:

```bash
python -m unittest test_roadmap.py
```

Add focused tests for the new module where practical. Prefer mocking external APIs and Discord operations instead of relying on live services.

## 11. Module checklist

Use this checklist when adding a feature:

- [ ] Create `modules/<module_name>/__init__.py`.
- [ ] Implement a Cog and asynchronous `setup(bot)`.
- [ ] Register the extension in `core/bot.py`.
- [ ] Add typed settings to `config.py` if required.
- [ ] Document new environment variables in `.env.example`.
- [ ] Reuse `bot.http_session` for HTTP requests.
- [ ] Add a persistent data volume if the module stores state.
- [ ] Add dependencies to `requirements.txt` and update the Dockerfile if needed.
- [ ] Add tests and handle expected failures.
- [ ] Update the README and this guide if the architecture changes.
- [ ] Rebuild and inspect the container logs.

---

## Design principles

**Keep modules independent.** A module should own its feature logic and resources. Avoid coupling it directly to another module's internal classes or database.

**Keep the core small.** The core should manage the Discord client, shared infrastructure and extension loading. Feature-specific logic belongs in `modules/`.

**Fail visibly.** Log actionable errors with a module-specific logger, such as `logging.getLogger("raidtech.my_module")`.

**Clean up properly.** Cancel background tasks, close module-owned clients and database connections, and let the core close the shared HTTP session.

**Protect secrets and state.** Configuration templates may contain placeholders. Real credentials and runtime data must remain outside version control.

Happy building. ⚡
