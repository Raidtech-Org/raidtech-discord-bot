import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .resolver import resolve_audience
from .service import IdentityService, MuteStore

log = logging.getLogger("raidtech.identity")

LINK_HELP = (
    "Connecte-toi à Jellyfin, puis clique sur **Lier mon Discord**. "
    "Une seule liaison active tout : connexion à Jellyfin avec Discord, "
    "mentions quand tes séries sortent et statut Discord (RPC)."
)


class IdentityCog(commands.Cog):
    """Who is who across Discord, Jellyfin and Seerr. Other modules use `bot.identity`."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.settings = bot.settings.identity
        self.service = None
        self.mutes = None

    async def cog_load(self):
        self.service = IdentityService(self.bot.http_session, self.settings)
        self.mutes = MuteStore(self.settings.data_dir / "identity.db")
        self.bot.identity = self
        self.refresh_loop.change_interval(seconds=self.settings.refresh_seconds)
        self.refresh_loop.start()
        log.info(
            "Module Identity chargé (liens vérifiés : %s, Seerr : %s, synchro Seerr : %s).",
            "oui" if self.settings.verified_enabled else "non",
            "oui" if self.settings.seerr_enabled else "non",
            "oui" if self.settings.sync_seerr else "non",
        )

    def cog_unload(self):
        self.refresh_loop.cancel()
        if self.mutes is not None:
            self.mutes.close()
        if getattr(self.bot, "identity", None) is self:
            self.bot.identity = None

    # ------------------------------------------------------------ API for other modules

    def mentions_for(self, audience):
        """Calendar audience → ([(discord_id, reasons)], unlinked_count)."""
        if self.service is None or not self.service.ready:
            return [], len(audience)
        return resolve_audience(self.service.directory, audience, self.mutes.muted())

    # ------------------------------------------------------------ refresh

    @tasks.loop(seconds=600)
    async def refresh_loop(self):
        try:
            await self.service.refresh()
        except Exception:
            log.exception("Échec de l'actualisation de l'annuaire Discord")

    @refresh_loop.before_loop
    async def before_refresh(self):
        await self.bot.wait_until_ready()

    # ------------------------------------------------------------ commands

    def link_view(self, label="Lier mon Discord"):
        if not self.settings.link_url:
            return discord.utils.MISSING
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label=label, url=self.settings.link_url, emoji="🔗"))
        return view

    @app_commands.command(name="lier", description="Voir ou lier ton compte Discord à Jellyfin")
    async def lier(self, interaction: discord.Interaction):
        person = self.service.directory.for_discord(interaction.user.id) if self.service else None
        muted = str(interaction.user.id) in self.mutes.muted()
        embed = discord.Embed(title="🔗 Ton compte Discord", color=0x5865F2)

        if person and person.verified:
            embed.description = (
                f"✅ Lié au compte Jellyfin **{person.name or 'inconnu'}**.\n\n"
                "• Connexion à Jellyfin avec Discord : **active**\n"
                f"• Mentions quand tes séries sortent : **{'coupées' if muted else 'actives'}** "
                "(`/notifs`)\n"
                "• Statut Discord (RPC) : à activer ou mettre en pause depuis Jellyfin"
            )
            embed.color = 0x4CBB7F
            view = self.link_view("Gérer dans Jellyfin")
        elif person:
            embed.description = (
                f"🟡 Reconnu via ton profil Seerr (**{person.name or 'inconnu'}**) : "
                "tu peux être mentionné, mais rien d'autre.\n\n" + LINK_HELP
            )
            embed.color = 0xE5A65A
            view = self.link_view()
        else:
            embed.description = "❌ Ton compte Discord n'est lié à aucun compte Jellyfin.\n\n" + LINK_HELP
            embed.color = 0xE5645A
            view = self.link_view()

        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @app_commands.command(name="notifs", description="Activer ou couper les mentions des sorties")
    @app_commands.describe(etat="on pour être mentionné, off pour ne plus l'être")
    @app_commands.choices(etat=[
        app_commands.Choice(name="on", value="on"),
        app_commands.Choice(name="off", value="off"),
    ])
    async def notifs(self, interaction: discord.Interaction, etat: app_commands.Choice[str]):
        muted = etat.value == "off"
        self.mutes.set_muted(str(interaction.user.id), muted)
        message = ("🔕 Tu ne seras plus mentionné pour les sorties." if muted
                   else "🔔 Tu seras mentionné quand un média que tu suis est disponible.")
        await interaction.response.send_message(message, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(IdentityCog(bot))
