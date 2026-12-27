import logging
import sqlite3
from datetime import datetime, timezone

import aiohttp
import discord
from discord.ext import commands, tasks

from core.text import only_users

from .logic import Record, build_embed, is_out, link_buttons, ping_content, plan, role_ping_content, status_of

log = logging.getLogger("raidtech.media_releases")


def database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path), timeout=30)
    db.execute("""
        CREATE TABLE IF NOT EXISTS posts (
            event_id TEXT PRIMARY KEY,
            message_id INTEGER,
            status TEXT NOT NULL,
            pinged INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        )
    """)
    # Releases Discord refused: retried until they go through or leave the calendar feed.
    db.execute("CREATE TABLE IF NOT EXISTS failed (event_id TEXT PRIMARY KEY, failed_at TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    db.commit()
    return db


class MediaReleasesCog(commands.Cog):
    """Announces releases from Raidtech Calendar and pings the people who follow them."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.settings = bot.settings.media_releases
        self.db = None

    async def cog_load(self):
        self.db = database(self.settings.db_path)
        self.poll_loop.change_interval(seconds=self.settings.poll_seconds)
        self.poll_loop.start()
        log.info("Module Media Releases chargé. Intervalle : %s secondes.", self.settings.poll_seconds)

    def cog_unload(self):
        self.poll_loop.cancel()
        if self.db is not None:
            self.db.close()
            self.db = None

    @property
    def ping_users(self):
        """When Jellyfin Library is on, it pings people on arrival: this module only pings the role."""
        return getattr(self.bot.settings, "jellyfin_library", None) is None

    # ------------------------------------------------------------ state

    def records(self):
        return {
            row[0]: Record(row[1], row[2], bool(row[3]))
            for row in self.db.execute("SELECT event_id, message_id, status, pinged FROM posts")
        }

    def initialized(self):
        return self.db.execute("SELECT 1 FROM metadata WHERE key='initialized'").fetchone() is not None

    def save(self, event_id, message_id, status, pinged):
        self.db.execute("""
            INSERT INTO posts (event_id, message_id, status, pinged, updated_at) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(event_id) DO UPDATE SET message_id=COALESCE(excluded.message_id, posts.message_id),
            status=excluded.status, pinged=MAX(posts.pinged, excluded.pinged), updated_at=excluded.updated_at
        """, (event_id, message_id, status, int(pinged), datetime.now(timezone.utc).isoformat()))
        self.db.execute("DELETE FROM failed WHERE event_id=?", (event_id,))
        self.db.commit()

    def failed(self):
        return {row[0] for row in self.db.execute("SELECT event_id FROM failed")}

    def save_failure(self, event_id):
        self.db.execute("INSERT OR IGNORE INTO failed VALUES (?, ?)",
                        (event_id, datetime.now(timezone.utc).isoformat()))
        self.db.commit()

    # ------------------------------------------------------------ calendar

    async def fetch(self):
        async with self.bot.http_session.get(
            self.settings.api_url,
            headers={"Authorization": f"Bearer {self.settings.api_token}"},
            timeout=aiohttp.ClientTimeout(total=30),
        ) as response:
            response.raise_for_status()
            payload = await response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
            raise ValueError("Réponse du calendrier invalide")
        return payload

    # ------------------------------------------------------------ discord

    async def channel(self):
        channel = self.bot.get_channel(self.settings.channel_id) or await self.bot.fetch_channel(
            self.settings.channel_id)
        if not isinstance(channel, discord.abc.Messageable):
            raise RuntimeError("MEDIA_RELEASES_CHANNEL_ID doit désigner un salon textuel.")
        return channel

    def render(self, event, status, calendar_url):
        identity = getattr(self.bot, "identity", None)
        mentions, unlinked = identity.mentions_for(event.get("audience") or []) if identity else (
            [], len(event.get("audience") or []))
        embed = discord.Embed.from_dict(
            build_embed(event, status, mentions, unlinked, self.bot.settings.timezone))
        view = discord.ui.View()
        for label, url, emoji in link_buttons(event, status, calendar_url):
            view.add_item(discord.ui.Button(label=label, url=url, emoji=emoji))
        return embed, view, mentions

    async def execute(self, action, calendar_url):
        event, status = action.event, action.status
        if action.kind == "silent":
            self.save(event["id"], None, status, False)
            return
        channel = await self.channel()
        embed, view, mentions = self.render(event, status, calendar_url)
        role_id = getattr(self.settings, "role_id", None)
        role_text = (role_ping_content(event, status, role_id, self.bot.settings.timezone)
                     if action.role_ping and role_id else None)
        user_ping = action.ping and self.ping_users
        allowed = only_users(mentions, roles=[discord.Object(role_id)] if role_id else False)

        if action.kind == "post":
            content = role_text or (ping_content(event, mentions, announce=True) if user_ping else None)
            message = await channel.send(content=content, embed=embed, view=view, allowed_mentions=allowed)
            self.save(event["id"], message.id, status, user_ping and bool(mentions))
            log.info("Sortie annoncée : %s %s (%s)", event.get("title"), event.get("short"), status)
            return

        records = self.records()
        message = channel.get_partial_message(records[event["id"]].message_id)
        try:
            await message.edit(embed=embed, view=view)
        except discord.NotFound:
            log.warning("Message supprimé pour %s : il ne sera plus mis à jour", event["id"])
            self.db.execute("UPDATE posts SET message_id=NULL, status=? WHERE event_id=?", (status, event["id"]))
            self.db.commit()
            return
        pinged = False
        # Edits never notify anyone: a reply does.
        if user_ping and mentions:
            await message.reply(ping_content(event, mentions, announce=False), allowed_mentions=allowed,
                                mention_author=False)
            pinged = True
        if role_text:
            await message.reply(role_text, allowed_mentions=allowed, mention_author=False)
        self.save(event["id"], None, status, pinged)
        log.info("Sortie mise à jour : %s %s → %s", event.get("title"), event.get("short"), status)

    # ------------------------------------------------------------ loop

    async def process(self, payload):
        identity = getattr(self.bot, "identity", None)
        if identity is not None and not identity.service.ready:
            log.info("Annuaire Discord pas encore prêt : annonces reportées au prochain passage.")
            return
        initialized = self.initialized()
        actions = plan(payload["events"], self.records(), payload["today"], initialized,
                       self.settings.lookback_days, self.failed(), self.bot.settings.timezone)
        for action in actions:
            try:
                await self.execute(action, payload.get("calendar_url"))
            except (discord.HTTPException, RuntimeError) as exc:
                # The same action is retried on the next poll, even past the lookback window.
                if action.kind == "post":
                    self.save_failure(action.event["id"])
                if isinstance(exc, discord.Forbidden):
                    log.error("Permission refusée dans le salon %s pour %s (%s) : nouvel essai au prochain passage",
                              self.settings.channel_id, action.event["id"], exc)
                else:
                    log.exception("Échec Discord pour %s", action.event["id"])
        if not initialized:
            self.db.execute("INSERT OR IGNORE INTO metadata VALUES ('initialized', '1')")
            self.db.commit()
            log.info("Première synchronisation : sorties passées enregistrées sans annonce.")

    # ------------------------------------------------------------ API for /a-telecharger

    async def outstanding(self):
        """Releases that are out but not in Jellyfin yet (pending or missing), oldest first."""
        payload = await self.fetch()
        records = self.records()
        found = []
        for event in payload["events"]:
            status = status_of(event)
            if not is_out(event, self.bot.settings.timezone) or status not in ("pending", "missing"):
                continue
            record = records.get(event["id"])
            found.append({"title": event.get("title") or "Sortie", "short": event.get("short") or "",
                          "date": event["date"], "status": status,
                          "message_id": record.message_id if record else None,
                          "channel_id": self.settings.channel_id})
        return sorted(found, key=lambda e: (e["date"], e["title"]))

    @tasks.loop(seconds=300)
    async def poll_loop(self):
        try:
            await self.process(await self.fetch())
        except Exception:
            log.exception("Échec de la synchronisation des sorties. État précédent conservé.")

    @poll_loop.before_loop
    async def before_poll(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(MediaReleasesCog(bot))
