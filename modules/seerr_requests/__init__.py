import asyncio
import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import aiohttp
import discord
from discord.ext import commands, tasks

from modules.jellyfin_library.sources import Jellyfin, Seerr

from .logic import (
    build_embed, link_buttons, movie_line, requested_seasons, role_ping, season_line, season_status,
    series_state,
)

log = logging.getLogger("raidtech.seerr_requests")


def database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path), timeout=30)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS requests (
            request_id INTEGER PRIMARY KEY, message_id INTEGER, posted_at TEXT NOT NULL,
            request TEXT NOT NULL, signature TEXT NOT NULL DEFAULT '', done INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """)
    db.commit()
    return db


def compact(request: dict) -> dict:
    """What we keep of a Seerr request to rebuild its message later."""
    media = request.get("media") or {}
    user = request.get("requestedBy") or {}
    return {
        "id": int(request["id"]),
        "type": media.get("mediaType") or request.get("type"),
        "tmdb": media.get("tmdbId"),
        "seasons": requested_seasons(request),
        "created_at": request.get("createdAt"),
        "user": {"id": user.get("id"), "jellyfin_user_id": user.get("jellyfinUserId"),
                 "name": user.get("displayName") or user.get("jellyfinUsername") or user.get("username") or "?"},
    }


class SeerrRequestsCog(commands.Cog):
    """One message per Seerr request: what to download, edited as it lands in Jellyfin."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.settings = bot.settings.seerr_requests
        self.db = None
        self.seerr = None
        self.jellyfin = None

    async def cog_load(self):
        self.db = database(self.settings.db_path)
        session = self.bot.http_session
        self.seerr = Seerr(session, self.settings.seerr_url, self.settings.seerr_api_key)
        self.jellyfin = Jellyfin(session, self.settings.jellyfin_url, self.settings.jellyfin_api_key)
        self.poll_loop.change_interval(seconds=self.settings.poll_seconds)
        self.poll_loop.start()
        log.info("Module Seerr Requests chargé. Intervalle : %s s.", self.settings.poll_seconds)

    def cog_unload(self):
        self.poll_loop.cancel()
        if self.db is not None:
            self.db.close()
            self.db = None

    # ------------------------------------------------------------ helpers

    def meta(self, key):
        row = self.db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def today(self):
        return datetime.now(ZoneInfo(self.bot.settings.timezone)).date()

    def requester(self, user):
        """Mention in the embed when the person is linked (mentions in embeds never notify)."""
        identity = getattr(self.bot, "identity", None)
        if identity is not None and identity.service is not None:
            person = identity.service.directory.find(user.get("jellyfin_user_id"), user.get("id"))
            if person and person.discord_id:
                return f"<@{person.discord_id}>"
        return f"**{user.get('name') or '?'}**"

    async def channel(self):
        channel = self.bot.get_channel(self.settings.channel_id) or await self.bot.fetch_channel(
            self.settings.channel_id)
        if not isinstance(channel, discord.abc.Messageable):
            raise RuntimeError("SEERR_REQUESTS_CHANNEL_ID doit désigner un salon textuel.")
        return channel

    # ------------------------------------------------------------ build

    async def build(self, request):
        kind = "movie" if request["type"] == "movie" else "tv"
        details = await self.seerr.details(kind, request["tmdb"])
        if details is None:
            raise RuntimeError(f"Seerr : détails indisponibles pour la demande {request['id']}")
        title = details.get("title") or details.get("name") or "Sans titre"
        year = (details.get("releaseDate") or details.get("firstAirDate") or "")[:4]
        media = {
            "kind": "movie" if kind == "movie" else "series", "title": title, "year": year or None,
            "poster": f"https://image.tmdb.org/t/p/w500{details['posterPath']}" if details.get("posterPath") else None,
            "seerr_url": f"{self.settings.seerr_public_url}/{kind}/{request['tmdb']}"
            if self.settings.seerr_public_url else None,
            "jellyfin_url": None,
        }
        hint = (details.get("mediaInfo") or {}).get("jellyfinMediaId")
        names = [title, details.get("originalTitle") or details.get("originalName")]
        item = await self.jellyfin.find(kind, request["tmdb"], names, hint)
        if item and self.settings.jellyfin_public_url:
            media["jellyfin_url"] = f"{self.settings.jellyfin_public_url}/web/#/details?id={item['Id']}"

        today = self.today()
        if kind == "movie":
            line, state = movie_line(item is not None, details, today)
            return media, [line], state

        present = await self.jellyfin.episodes(item["Id"]) if item else {}
        seasons = request["seasons"] or sorted(
            s["seasonNumber"] for s in details.get("seasons") or [] if s.get("seasonNumber"))
        statuses, lines = [], []
        for season in seasons:
            episodes = await self.seerr.season_episodes(request["tmdb"], season)
            if episodes is None:
                raise RuntimeError(f"Seerr : saison {season} indisponible")
            status = season_status(season, episodes, {e for s, e in present if s == season}, today)
            statuses.append(status)
            lines.append(season_line(status))
        return media, lines, series_state(statuses)

    def render(self, request, media, lines, state):
        embed = discord.Embed.from_dict(build_embed(
            media, self.requester(request["user"]), lines, state, request.get("created_at")))
        view = discord.ui.View()
        for label, url, emoji in link_buttons(media):
            view.add_item(discord.ui.Button(label=label, url=url, emoji=emoji))
        return embed, view

    # ------------------------------------------------------------ actions

    async def post(self, request, now):
        media, lines, state = await self.build(request)
        embed, view = self.render(request, media, lines, state)
        channel = await self.channel()
        role_id = self.settings.role_id
        content = role_ping(role_id if state != "done" else None, media, request["seasons"],
                            request["user"]["name"])
        allowed = discord.AllowedMentions(users=False, roles=[discord.Object(role_id)] if role_id else False,
                                          everyone=False)
        message = await channel.send(content=content, embed=embed, view=view, allowed_mentions=allowed)
        request = {**request, "title": media["title"]}
        self.db.execute("INSERT OR REPLACE INTO requests VALUES (?, ?, ?, ?, ?, ?)", (
            request["id"], message.id, now.isoformat(), json.dumps(request),
            json.dumps([lines, state]), int(state == "done")))
        log.info("Demande annoncée : %s (%s)", media["title"], request["user"]["name"])

    async def refresh(self, request_id, message_id, request, signature):
        media, lines, state = await self.build(request)
        if request.get("title") != media["title"]:  # older rows: remember the title for /a-telecharger
            self.db.execute("UPDATE requests SET request=? WHERE request_id=?",
                            (json.dumps({**request, "title": media["title"]}), request_id))
        new_signature = json.dumps([lines, state])
        if new_signature == signature:
            return
        embed, view = self.render(request, media, lines, state)
        channel = await self.channel()
        try:
            await channel.get_partial_message(message_id).edit(embed=embed, view=view)
        except discord.NotFound:
            log.warning("Message supprimé pour la demande %s : plus suivie", request_id)
            self.db.execute("UPDATE requests SET done=1 WHERE request_id=?", (request_id,))
            return
        self.db.execute("UPDATE requests SET signature=?, done=? WHERE request_id=?",
                        (new_signature, int(state == "done"), request_id))
        log.info("Demande mise à jour : %s → %s", media["title"], state)

    # ------------------------------------------------------------ API for /a-telecharger

    async def outstanding(self, limit: int = 60):
        """Every Seerr request not fully available yet, checked live against Jellyfin.

        Includes requests made before this module was installed. Several requests for the same
        media are merged (seasons added together).
        """
        merged: dict[tuple, dict] = {}
        for raw in await self.seerr.requests(limit, status="processing"):
            if raw.get("id") is None:
                continue
            request = compact(raw)
            if request["type"] not in ("movie", "tv") or not request["tmdb"]:
                continue
            key = (request["type"], request["tmdb"])
            if key in merged:
                merged[key]["seasons"] = sorted(set(merged[key]["seasons"]) | set(request["seasons"]))
            else:
                merged[key] = request
        messages = {row[0]: row[1] for row in self.db.execute(
            "SELECT request_id, message_id FROM requests WHERE message_id IS NOT NULL")}
        semaphore = asyncio.Semaphore(4)

        async def check(request):
            async with semaphore:
                try:
                    media, lines, state = await self.build(request)
                except (RuntimeError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
                    log.warning("Demande %s non vérifiée : %s", request["id"], exc)
                    return None
            if state != "todo":
                return None
            return {"title": media["title"], "message_id": messages.get(request["id"]),
                    "channel_id": self.settings.channel_id, "url": media.get("seerr_url"),
                    "lines": [line for line in lines if "⬇️" in line]}

        results = await asyncio.gather(*(check(r) for r in merged.values()))
        return [r for r in results if r]

    # ------------------------------------------------------------ loop

    async def process(self, now=None):
        now = now or datetime.now(timezone.utc)
        recent = [compact(r) for r in await self.seerr.requests(50) if r.get("id") is not None]
        known = {row[0] for row in self.db.execute("SELECT request_id FROM requests")}

        if self.meta("initialized") is None:
            self.db.executemany("INSERT OR IGNORE INTO requests VALUES (?, NULL, ?, ?, '', 1)", [
                (r["id"], now.isoformat(), json.dumps(r)) for r in recent])
            self.db.execute("INSERT OR REPLACE INTO metadata VALUES ('initialized', '1')")
            self.db.commit()
            log.info("Première synchronisation : %s demandes Seerr enregistrées sans annonce.", len(recent))
            return

        for request in reversed(recent):  # oldest first, so the channel reads in order
            if request["id"] in known or request["type"] not in ("movie", "tv") or not request["tmdb"]:
                continue
            try:
                await self.post(request, now)
            except (discord.HTTPException, RuntimeError, aiohttp.ClientError, asyncio.TimeoutError):
                log.exception("Échec de l'annonce de la demande %s", request["id"])
            self.db.commit()

        last = self.meta("last_refresh")
        if last and last > (now - timedelta(minutes=self.settings.refresh_minutes)).isoformat():
            return
        oldest = (now - timedelta(days=self.settings.track_days)).isoformat()
        rows = self.db.execute("""
            SELECT request_id, message_id, request, signature FROM requests
            WHERE done=0 AND message_id IS NOT NULL AND posted_at >= ?
        """, (oldest,)).fetchall()
        for request_id, message_id, request, signature in rows:
            try:
                await self.refresh(request_id, message_id, json.loads(request), signature)
            except (discord.HTTPException, RuntimeError, aiohttp.ClientError, asyncio.TimeoutError):
                log.exception("Échec de la mise à jour de la demande %s", request_id)
            self.db.commit()
        self.db.execute("INSERT OR REPLACE INTO metadata VALUES ('last_refresh', ?)", (now.isoformat(),))
        self.db.commit()

    @tasks.loop(seconds=120)
    async def poll_loop(self):
        try:
            await self.process()
        except Exception:
            log.exception("Échec de la synchronisation Seerr. État précédent conservé.")

    @poll_loop.before_loop
    async def before_poll(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(SeerrRequestsCog(bot))
