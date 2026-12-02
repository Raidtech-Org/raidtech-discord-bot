import asyncio
import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import aiohttp
import discord
from discord.ext import commands, tasks

from .logic import (
    apply_seerr, badge, build_embed, describe, due_groups, link_buttons, normalize, ping_content,
    season_parts, short_summary, should_merge, stream_info, summary_lines,
)
from .sources import Audience, Jellyfin, Seerr

log = logging.getLogger("raidtech.jellyfin_library")
OVERLAP = timedelta(minutes=30)  # re-read a margin of the previous window: clocks and scans drift


def database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path), timeout=30)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS known_items (item_id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS known_keys (key TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS pending (
            item_id TEXT PRIMARY KEY, grp TEXT NOT NULL, episodes TEXT NOT NULL, seen_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS posts (
            grp TEXT PRIMARY KEY, message_id INTEGER, posted_at TEXT NOT NULL, data TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """)
    db.commit()
    return db


class Skip(Exception):
    """The group cannot be announced (item deleted, no metadata): drop it."""


class JellyfinLibraryCog(commands.Cog):
    """Announces what arrives in Jellyfin, one message per movie and per series batch."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.settings = bot.settings.jellyfin_library
        self.db = None
        self.jellyfin = None
        self.seerr = None
        self.audience = None

    async def cog_load(self):
        self.db = database(self.settings.db_path)
        session = self.bot.http_session
        self.jellyfin = Jellyfin(session, self.settings.jellyfin_url, self.settings.jellyfin_api_key)
        if self.settings.seerr_url and self.settings.seerr_api_key:
            self.seerr = Seerr(session, self.settings.seerr_url, self.settings.seerr_api_key)
        self.audience = Audience(self.jellyfin, self.seerr, self.settings.watching_days)
        self.poll_loop.change_interval(seconds=self.settings.poll_seconds)
        self.poll_loop.start()
        log.info("Module Jellyfin Library chargé. Intervalle : %s s, regroupement : %s min.",
                 self.settings.poll_seconds, self.settings.quiet_minutes)

    def cog_unload(self):
        self.poll_loop.cancel()
        if self.db is not None:
            self.db.close()
            self.db = None

    # ------------------------------------------------------------ state

    def meta(self, key):
        row = self.db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set_meta(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO metadata VALUES (?, ?)", (key, value))

    def remember(self, items):
        self.db.executemany("INSERT OR IGNORE INTO known_items VALUES (?)", [(i["id"],) for i in items])
        self.db.executemany("INSERT OR IGNORE INTO known_keys VALUES (?)", [(i["key"],) for i in items])

    def is_known(self, item):
        return (self.db.execute("SELECT 1 FROM known_items WHERE item_id=?", (item["id"],)).fetchone()
                or self.db.execute("SELECT 1 FROM known_keys WHERE key=?", (item["key"],)).fetchone())

    # ------------------------------------------------------------ collect

    async def seed(self, now):
        """First run: everything already in Jellyfin is remembered, nothing is announced."""
        items = [i for i in map(normalize, await self.jellyfin.all_media()) if i]
        self.remember(items)
        self.set_meta("cursor", now.isoformat())
        self.set_meta("initialized", "1")
        self.db.commit()
        log.info("Première synchronisation : %s médias Jellyfin enregistrés sans annonce.", len(items))

    async def collect(self, now):
        since = datetime.fromisoformat(self.meta("cursor")) - OVERLAP
        fresh = []
        for item in map(normalize, await self.jellyfin.changed_media(since)):
            if item and not self.is_known(item) and all(item["id"] != f["id"] for f in fresh):
                fresh.append(item)
        self.db.executemany("INSERT OR IGNORE INTO pending VALUES (?, ?, ?, ?)", [
            (i["id"], i["group"], json.dumps(i["episodes"]), now.isoformat()) for i in fresh])
        self.remember(fresh)
        self.set_meta("cursor", now.isoformat())
        self.db.commit()
        if fresh:
            log.info("Jellyfin : %s nouveau(x) fichier(s) en attente de regroupement.", len(fresh))

    # ------------------------------------------------------------ build

    def today(self):
        return datetime.now(ZoneInfo(self.bot.settings.timezone)).date()

    async def build_movie(self, item_id):
        item = await self.jellyfin.item(item_id)
        if not item:
            raise Skip("film supprimé de Jellyfin")
        media = describe(item, "movie", self.settings.jellyfin_public_url)
        details = await self.seerr.details("movie", media["tmdb"]) if self.seerr and media["tmdb"] else None
        apply_seerr(media, details, self.settings.seerr_public_url, "movie")
        audience = await self.audience.compute("movie", media["tmdb"], item_id, details)
        return {"media": media, "audience": audience, "lines": None, "badge": None, "overview": None,
                "summary": None}

    async def build_series(self, series_id, added, new_series=None):
        series = await self.jellyfin.item(series_id)
        if not series:
            raise Skip("série supprimée de Jellyfin")
        library = (await self.jellyfin.library_name(series_id)).lower()
        anime = any(name in library for name in self.settings.anime_libraries)
        media = describe(series, "anime" if anime else "series", self.settings.jellyfin_public_url)
        details = await self.seerr.details("tv", media["tmdb"]) if self.seerr and media["tmdb"] else None
        apply_seerr(media, details, self.settings.seerr_public_url, "tv")

        present = await self.jellyfin.episodes(series_id)
        added = {tuple(e) for e in added}
        if not added:
            raise Skip("épisodes sans numéro")
        seasons = sorted({s for s, _ in added})
        aired = await self.seerr.aired(media["tmdb"], seasons, self.today()) if details else {}
        parts = season_parts(added, set(present), aired)
        if new_series is None:
            new_series = set(present) <= added
        titles = {key: value["name"] for key, value in present.items()}

        first = present.get(min(added))
        if first:
            episode = await self.jellyfin.item(first["id"], fields="MediaStreams,Overview")
            if episode:
                media.update(stream_info(episode.get("MediaStreams") or []))
                if len(added) == 1:
                    media["episode_overview"] = episode.get("Overview") or ""

        if new_series:
            overview = media["overview"]
        elif len(added) == 1:
            overview = media.get("episode_overview") or ""
        else:
            overview = ""
        audience = await self.audience.compute("tv", media["tmdb"], series_id, details)
        return {"media": media, "audience": audience, "lines": summary_lines(parts, titles),
                "badge": badge(parts, new_series), "overview": overview, "summary": short_summary(parts),
                "new_series": new_series}

    # ------------------------------------------------------------ discord

    async def channel(self):
        channel = self.bot.get_channel(self.settings.channel_id) or await self.bot.fetch_channel(
            self.settings.channel_id)
        if not isinstance(channel, discord.abc.Messageable):
            raise RuntimeError("JELLYFIN_LIBRARY_CHANNEL_ID doit désigner un salon textuel.")
        return channel

    async def is_recent(self, channel, message_id):
        """Still among the last messages of the channel? Editing a message buried higher up would go
        unnoticed, so later episodes then get a message of their own."""
        try:
            async for message in channel.history(limit=self.settings.merge_recent):
                if message.id == message_id:
                    return True
        except discord.HTTPException as exc:
            log.warning("Historique du salon illisible (%s) : nouveau message", exc)
        return False

    def render(self, built):
        identity = getattr(self.bot, "identity", None)
        audience = built["audience"]
        mentions, unlinked = identity.mentions_for(audience) if identity else ([], len(audience))
        embed = discord.Embed.from_dict(build_embed(
            built["media"], mentions, unlinked, built["lines"], built["badge"], built["overview"]))
        embed.timestamp = datetime.now(timezone.utc)
        view = discord.ui.View()
        for label, url, emoji in link_buttons(built["media"]):
            view.add_item(discord.ui.Button(label=label, url=url, emoji=emoji))
        return embed, view, mentions

    async def announce(self, group, now):
        rows = self.db.execute("SELECT episodes FROM pending WHERE grp=?", (group,)).fetchall()
        added = [tuple(e) for row in rows for e in json.loads(row[0])]
        kind, target = group.split(":", 1)
        post = self.db.execute("SELECT message_id, posted_at, data FROM posts WHERE grp=?", (group,)).fetchone()
        channel = await self.channel()
        merge = (post is not None and post[0] is not None and should_merge(post[1], now, self.settings.merge_hours)
                 and await self.is_recent(channel, post[0]))
        previous = json.loads(post[2]) if merge else {}

        if kind == "movie":
            built = await self.build_movie(target)
        else:
            episodes = {tuple(e) for e in previous.get("episodes", [])} | set(added)
            built = await self.build_series(target, episodes, previous.get("new_series"))

        embed, view, mentions = self.render(built)
        data = json.dumps({"episodes": sorted(set(added) | {tuple(e) for e in previous.get("episodes", [])}),
                           "new_series": built.get("new_series", False)})
        if merge:
            try:
                await channel.get_partial_message(post[0]).edit(embed=embed, view=view)
                self.db.execute("UPDATE posts SET data=? WHERE grp=?", (data, group))
                log.info("Annonce complétée : %s (%s)", built["media"]["title"], built["summary"])
                return
            except discord.NotFound:
                log.warning("Message supprimé pour %s : nouvelle annonce", group)
        allowed = discord.AllowedMentions(users=True, roles=False, everyone=False)
        message = await channel.send(content=ping_content(built["media"], mentions, built["summary"]),
                                     embed=embed, view=view, allowed_mentions=allowed)
        self.db.execute("INSERT OR REPLACE INTO posts VALUES (?, ?, ?, ?)",
                        (group, message.id, now.isoformat(), data))
        log.info("Ajout annoncé : %s%s", built["media"]["title"],
                 f" ({built['summary']})" if built["summary"] else "")

    # ------------------------------------------------------------ loop

    async def process(self, now=None):
        now = now or datetime.now(timezone.utc)
        if self.meta("initialized") is None:
            await self.seed(now)
            return
        await self.collect(now)

        identity = getattr(self.bot, "identity", None)
        if identity is not None and not identity.service.ready:
            log.info("Annuaire Discord pas encore prêt : annonces reportées au prochain passage.")
            return
        pending = self.db.execute("SELECT grp, seen_at FROM pending").fetchall()
        groups = due_groups(pending, now, self.settings.quiet_minutes)
        if groups:
            self.audience.new_batch()
        for group in groups:
            try:
                await self.announce(group, now)
            except Skip as exc:
                log.warning("Annonce abandonnée pour %s : %s", group, exc)
            except (discord.HTTPException, RuntimeError, aiohttp.ClientError, asyncio.TimeoutError):
                # Still pending: retried on the next poll.
                log.exception("Échec de l'annonce pour %s", group)
                continue
            self.db.execute("DELETE FROM pending WHERE grp=?", (group,))
            self.db.commit()
        # Forget old posts: later episodes of these series get a new message anyway.
        limit = (now - timedelta(days=30)).isoformat()
        self.db.execute("DELETE FROM posts WHERE posted_at < ?", (limit,))
        self.db.commit()

    @tasks.loop(seconds=120)
    async def poll_loop(self):
        try:
            await self.process()
        except Exception:
            log.exception("Échec de la synchronisation Jellyfin. État précédent conservé.")

    @poll_loop.before_loop
    async def before_poll(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(JellyfinLibraryCog(bot))
