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

    async def setup_hook(self):
        # Création de la session HTTP partagée avant le chargement des modules.
        self.http_session = aiohttp.ClientSession()

        extensions = (
            "modules.uptime_kuma",
            "modules.roadmap",
        )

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
