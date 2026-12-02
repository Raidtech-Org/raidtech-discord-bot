import logging

import aiohttp
import discord
from discord.ext import commands

from config import Settings


log = logging.getLogger("raidtech.bot")


class RaidtechBot(commands.Bot):
    def __init__(self, settings: Settings):
        intents = discord.Intents.default()

        super().__init__(
            command_prefix="!",
            intents=intents,
            help_command=None,
        )

        self.settings = settings
        self.http_session = None
        # Set by modules.identity when it is configured.
        self.identity = None

    async def setup_hook(self):
        # Création de la session HTTP partagée avant le chargement des modules.
        self.http_session = aiohttp.ClientSession()

        extensions = [
            "modules.uptime_kuma",
            "modules.roadmap",
        ]

        # Optional modules are only loaded when configured.
        if self.settings.identity is not None:
            extensions.append("modules.identity")
        if self.settings.media_releases is not None:
            extensions.append("modules.media_releases")
        if self.settings.jellyfin_library is not None:
            extensions.append("modules.jellyfin_library")
        if self.settings.seerr_requests is not None:
            extensions.append("modules.seerr_requests")
        if self.settings.seerr_requests is not None or self.settings.media_releases is not None:
            extensions.append("modules.todo")

        for extension in extensions:
            try:
                await self.load_extension(extension)
                log.info("Module chargé : %s", extension)
            except Exception:
                log.exception(
                    "Impossible de charger le module : %s",
                    extension,
                )
                raise

        await self.sync_commands()

    async def sync_commands(self):
        if not self.tree.get_commands():
            return
        try:
            if self.settings.guild_id:
                guild = discord.Object(id=self.settings.guild_id)
                self.tree.copy_global_to(guild=guild)
                synced = await self.tree.sync(guild=guild)
            else:
                synced = await self.tree.sync()
            log.info("Commandes slash synchronisées : %s", ", ".join(c.name for c in synced))
        except discord.HTTPException:
            log.exception("Synchronisation des commandes slash impossible")

    async def on_ready(self):
        log.info(
            "Connecté à Discord : %s (ID : %s)",
            self.user,
            self.user.id,
        )

    async def close(self):
        log.info("Arrêt du bot Raidtech...")

        try:
            await super().close()
        finally:
            if self.http_session is not None and not self.http_session.closed:
                await self.http_session.close()
