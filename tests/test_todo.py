import asyncio
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import discord

from modules.media_releases import MediaReleasesCog, database as releases_db
from modules.seerr_requests import SeerrRequestsCog, database as requests_db
from modules.todo import TodoCog
from modules.todo.logic import build_embed

NOW = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)


def test_embed_lists_requests_and_releases_with_links():
    requests = [{"title": "Arcane", "message_id": 5, "channel_id": 2,
                 "lines": ["**Saison 2** : ⬇️ manque E04 (8/9 sur Jellyfin)"]}]
    releases = [{"title": "Show", "short": "S01E05", "date": "2026-12-01", "status": "missing",
                 "message_id": None, "channel_id": 3}]
    embed = build_embed(requests, releases, guild_id=1)
    assert embed["description"] == (
        "**📥 Demandes Seerr**\n"
        "• **[Arcane](https://discord.com/channels/1/2/5)**\n"
        "  **Saison 2** : ⬇️ manque E04 (8/9 sur Jellyfin)\n\n"
        "**📅 Sorties absentes de Jellyfin**\n"
        "⚠️ **Show** · S01E05 (sortie le 01/12)")
    discord.Embed.from_dict(embed)
    empty = build_embed([], [], guild_id=1)
    assert "Rien à télécharger ✅" in empty["description"] and empty["color"] == 0x4CBB7F


def raw_request(request_id, tmdb, seasons=(), media_type="tv"):
    return {"id": request_id, "type": media_type, "media": {"mediaType": media_type, "tmdbId": tmdb},
            "seasons": [{"seasonNumber": s} for s in seasons], "requestedBy": {"id": 1, "displayName": "Raid"}}


def test_outstanding_requests_include_old_ones_and_merge_duplicates(tmp_path):
    async def scenario():
        bot = SimpleNamespace(settings=SimpleNamespace(seerr_requests=SimpleNamespace(
            db_path=Path(tmp_path) / "s.db", channel_id=2, track_days=60)))
        cog = SeerrRequestsCog(bot)
        cog.db = requests_db(bot.settings.seerr_requests.db_path)
        cog.db.execute("INSERT INTO requests VALUES (1, 10, ?, '', '', 0)", (NOW.isoformat(),))
        asked = {}

        class Seerr:
            async def requests(self, take, status):
                asked["status"] = status
                return [raw_request(1, 7, [2]), raw_request(5, 7, [3]),  # same series, two requests
                        raw_request(2, 8, media_type="movie"), raw_request(3, 9, media_type="movie")]

        async def build(request):
            if request["tmdb"] == 7:
                return ({"title": "Arcane", "seerr_url": "https://seerr.test/tv/7"},
                        [f"**Saison {s}** : ⬇️ à télécharger (9 épisodes)" for s in request["seasons"]], "todo")
            if request["tmdb"] == 8:
                return {"title": "Film"}, ["📅 **Film** : sortie numérique le 20/12/2026"], "waiting"
            raise RuntimeError("Seerr en panne")

        cog.seerr, cog.build = Seerr(), build
        assert await cog.outstanding() == [{
            "title": "Arcane", "message_id": 10, "channel_id": 2, "url": "https://seerr.test/tv/7",
            "lines": ["**Saison 2** : ⬇️ à télécharger (9 épisodes)",
                      "**Saison 3** : ⬇️ à télécharger (9 épisodes)"]}]
        assert asked["status"] == "processing"
        cog.db.close()

    asyncio.run(scenario())


def test_outstanding_releases(tmp_path):
    async def scenario():
        bot = SimpleNamespace(settings=SimpleNamespace(timezone="Europe/Paris", media_releases=SimpleNamespace(
            db_path=Path(tmp_path) / "r.db", channel_id=3)))
        cog = MediaReleasesCog(bot)
        cog.db = releases_db(bot.settings.media_releases.db_path)

        def event(event_id, day, **flags):
            return {"id": event_id, "date": day, "kind": "tv", "short": "S01E01", "title": event_id, **flags}

        async def fetch():
            return {"today": "2026-12-04", "events": [
                event("missing", "2026-12-01", missing=True), event("ok", "2026-12-02", available=True),
                event("pending", "2026-12-04"), event("future", "2099-12-05"),
                {**event("cinema", "2026-12-03"), "kind": "movie", "short": "Cinéma"}]}

        cog.fetch = fetch
        found = await cog.outstanding()
        assert [(e["title"], e["status"]) for e in found] == [("missing", "missing"), ("pending", "pending")]
        cog.db.close()

    asyncio.run(scenario())


class FakeInteraction:
    def __init__(self, guild_id):
        self.guild_id, self.refused, self.sent = guild_id, [], []
        self.response = SimpleNamespace(defer=self.defer, send_message=self.refuse)
        self.followup = SimpleNamespace(send=self.send)

    async def defer(self, **kwargs):
        pass

    async def refuse(self, text, **kwargs):
        assert kwargs["ephemeral"]
        self.refused.append(text)

    async def send(self, **kwargs):
        self.sent.append(kwargs)


def test_a_telecharger_only_answers_in_the_home_server():
    def run(guild_id, configured=None, channel=SimpleNamespace(guild=SimpleNamespace(id=1))):
        settings = SimpleNamespace(guild_id=configured, media_releases=None,
                                   seerr_requests=SimpleNamespace(channel_id=2))
        cog = TodoCog(SimpleNamespace(settings=settings, get_channel=lambda _id: channel))
        read = []

        async def gather():
            read.append(True)
            return [], []

        cog.gather, cog.bot.get_cog = gather, lambda name: None
        interaction = FakeInteraction(guild_id)
        asyncio.run(TodoCog.a_telecharger.callback(cog, interaction))
        assert bool(read) == bool(interaction.sent) != bool(interaction.refused)
        return bool(interaction.sent)

    assert run(1) and not run(9)                              # server of the configured channel
    assert run(5, configured=5) and not run(1, configured=5)  # DISCORD_GUILD_ID wins
    assert not run(1, channel=None)                           # unknown: refuse
