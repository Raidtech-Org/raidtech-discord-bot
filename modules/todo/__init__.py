import logging

import discord
from discord import app_commands
from discord.ext import commands

from .logic import build_embed

log = logging.getLogger("raidtech.todo")


class TodoCog(commands.Cog):
    """/a-telecharger: open Seerr requests and releases missing from Jellyfin, in one place."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def gather(self):
        requests = releases = None
        seerr = self.bot.get_cog("SeerrRequestsCog")
        if seerr is not None and seerr.db is not None:
            try:
                requests = await seerr.outstanding()
            except Exception:
                log.exception("Seerr illisible pour /a-telecharger")
        calendar = self.bot.get_cog("MediaReleasesCog")
        if calendar is not None and calendar.db is not None:
            try:
                releases = await calendar.outstanding()
            except Exception:
                log.exception("Calendrier illisible pour /a-telecharger")
        return requests, releases

    @app_commands.command(name="a-telecharger", description="Tout ce qui reste à ajouter sur Jellyfin")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def a_telecharger(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        requests, releases = await self.gather()
        embed = build_embed(requests, releases, interaction.guild_id)
        if requests is None and self.bot.get_cog("SeerrRequestsCog") is not None:
            embed["description"] += "\n\n*Seerr n'a pas répondu : demandes non listées.*"
        if releases is None and self.bot.get_cog("MediaReleasesCog") is not None:
            embed["description"] += "\n\n*Le calendrier n'a pas répondu : sorties non listées.*"
        await interaction.followup.send(embed=discord.Embed.from_dict(embed), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(TodoCog(bot))
