import asyncio
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import discord

from modules.seerr_requests import SeerrRequestsCog, database
from modules.seerr_requests.logic import (
    build_embed, movie_line, role_ping, season_line, season_status, series_state,
)

TODAY = date(2026, 12, 4)
NOW = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)


def aired(numbers, upcoming=None):
    episodes = {n: "2026-11-01" for n in numbers}
    episodes.update(upcoming or {})
    return episodes


# ------------------------------------------------------------------ season lines

def test_season_lines():
    line = lambda s, e, p: season_line(season_status(s, e, p, TODAY))  # noqa: E731
    assert line(1, aired(range(1, 10)), set(range(1, 10))) == "**Saison 1** : ✅ sur Jellyfin"
    assert line(2, aired(range(1, 10)), set()) == "**Saison 2** : ⬇️ à télécharger (9 épisodes)"
    assert line(2, aired(range(1, 10)), {1, 2, 3, 5, 6}) == (
        "**Saison 2** : ⬇️ manque E04, E07 → E09 (5/9 sur Jellyfin)")
    assert line(3, aired(range(1, 4), {4: "2026-12-12", 5: "2026-12-19"}), set()) == (
        "**Saison 3** : ⬇️ manque E01 → E03 · 📅 E04 le 12/12")
    assert line(3, aired(range(1, 4), {4: "2026-12-12"}), {1, 2, 3}) == (
        "**Saison 3** : ✅ 3/3 sortis sur Jellyfin · 📅 E04 le 12/12")
    assert line(4, {1: "2027-01-10", 2: None}, set()) == "**Saison 4** : 📅 pas encore sortie (E01 le 10/01)"


def test_series_state():
    done = season_status(1, aired([1]), {1}, TODAY)
    todo = season_status(2, aired([1]), set(), TODAY)
    soon = season_status(3, {1: "2027-01-01"}, set(), TODAY)
    assert series_state([done, todo, soon]) == "todo"
    assert series_state([done, soon]) == "waiting"
    assert series_state([done]) == "done"


def test_movie_lines():
    details = {"releaseDate": "2026-10-01", "releases": {"results": [
        {"iso_3166_1": "FR", "release_dates": [{"type": 3, "release_date": "2026-10-01T00:00:00Z"},
                                               {"type": 4, "release_date": "2026-12-20T00:00:00Z"}]}]}}
    assert movie_line(False, details, TODAY) == ("📅 **Film** : sortie numérique le 20/12/2026", "waiting")
    assert movie_line(False, details, date(2026, 12, 21)) == ("⬇️ **Film** : à télécharger", "todo")
    assert movie_line(True, details, TODAY) == ("✅ **Film** : sur Jellyfin", "done")

    # No digital date on TMDB: recent cinema release waits, an old one is to download.
    recent = {"releaseDate": "2026-11-01"}
    assert movie_line(False, recent, TODAY)[1] == "waiting"
    old = {"releaseDate": "2018-09-12"}
    assert movie_line(False, old, TODAY) == ("⬇️ **Film** : à télécharger", "todo")


def test_embed_and_ping():
    media = {"kind": "series", "title": "Arcane", "year": "2021", "poster": "https://img.test/p.jpg",
             "seerr_url": "https://seerr.test/tv/1"}
    embed = build_embed(media, "<@111>", ["**Saison 1** : ✅ sur Jellyfin"], "done", "2026-12-04T10:00:00.000Z")
    assert embed["title"] == "📥 📺 Arcane (2021)" and embed["color"] == 0x4CBB7F
    assert embed["description"].startswith("Demandé par <@111>") and "Tout est sur Jellyfin" in embed["description"]
    discord.Embed.from_dict(embed)
    assert role_ping(42, media, [2, 3], "Raid") == (
        "📥 <@&42> Nouvelle demande : **Arcane** · saisons 2 et 3 (par Raid)")
    assert role_ping(None, media, [2], "Raid") is None


# ------------------------------------------------------------------ cog end to end

def seerr_request(request_id, seasons=(1,)):
    return {"id": request_id, "type": "tv", "createdAt": "2026-12-04T10:00:00.000Z",
            "media": {"mediaType": "tv", "tmdbId": 7},
            "seasons": [{"seasonNumber": s} for s in seasons],
            "requestedBy": {"id": 3, "displayName": "Raid", "jellyfinUserId": "aaaa"}}


class FakeSeerr:
    def __init__(self):
        self.list = [seerr_request(1)]

    async def requests(self, take=50):
        return self.list

    async def details(self, kind, tmdb):
        return {"name": "Arcane", "firstAirDate": "2021-11-06", "posterPath": "/p.jpg", "mediaInfo": {}}

    async def season_episodes(self, tmdb, season):
        return {1: "2026-11-01", 2: "2026-11-08"}


class FakeJellyfin:
    def __init__(self):
        self.present = {}

    async def find(self, kind, tmdb, names, hint=None):
        return {"Id": "ser"} if self.present else None

    async def episodes(self, series_id):
        return self.present


class FakeMessage:
    def __init__(self, message_id, **kwargs):
        self.id, self.kwargs, self.edits = message_id, kwargs, []

    async def edit(self, **kwargs):
        self.edits.append(kwargs)


class FakeChannel(discord.abc.Messageable):
    def __init__(self):
        self.sent, self.messages = [], {}

    async def _get_channel(self):
        return self

    async def send(self, content=None, **kwargs):
        message = FakeMessage(1000 + len(self.sent), content=content, **kwargs)
        self.sent.append(message)
        self.messages[message.id] = message
        return message

    def get_partial_message(self, message_id):
        return self.messages[message_id]


def make_cog(tmp_path):
    channel = FakeChannel()
    settings = SimpleNamespace(
        db_path=Path(tmp_path) / "s.db", channel_id=1, role_id=42, refresh_minutes=10, track_days=60,
        seerr_public_url="https://seerr.test", jellyfin_public_url="https://jf.test")
    person = SimpleNamespace(discord_id="111")
    identity = SimpleNamespace(service=SimpleNamespace(directory=SimpleNamespace(find=lambda j, s: person)))
    bot = SimpleNamespace(settings=SimpleNamespace(timezone="Europe/Paris", seerr_requests=settings),
                          identity=identity, get_channel=lambda _id: channel)
    cog = SeerrRequestsCog(bot)
    cog.db = database(settings.db_path)
    cog.seerr, cog.jellyfin = FakeSeerr(), FakeJellyfin()
    cog.today = lambda: TODAY
    return cog, channel


def test_cog_posts_new_requests_and_follows_them(tmp_path):
    async def scenario():
        cog, channel = make_cog(tmp_path)
        await cog.process(NOW)  # first run: existing request remembered silently
        assert channel.sent == []

        cog.seerr.list = [seerr_request(2, seasons=(1,))] + cog.seerr.list
        await cog.process(NOW + timedelta(minutes=2))
        assert len(channel.sent) == 1
        message = channel.sent[0]
        assert message.kwargs["content"] == "📥 <@&42> Nouvelle demande : **Arcane** · saison 1 (par Raid)"
        embed = message.kwargs["embed"]
        assert "Demandé par <@111>" in embed.description
        assert "**Saison 1** : ⬇️ à télécharger (2 épisodes)" in embed.description

        cog.jellyfin.present = {(1, 1): {}}
        await cog.process(NOW + timedelta(minutes=5))  # refresh not due yet
        assert message.edits == []
        await cog.process(NOW + timedelta(minutes=15))
        assert "manque E02 (1/2 sur Jellyfin)" in message.edits[-1]["embed"].description

        cog.jellyfin.present = {(1, 1): {}, (1, 2): {}}
        await cog.process(NOW + timedelta(minutes=30))
        assert message.edits[-1]["embed"].color.value == 0x4CBB7F
        edits = len(message.edits)
        await cog.process(NOW + timedelta(minutes=45))  # done: no longer followed
        assert len(message.edits) == edits and len(channel.sent) == 1
        cog.db.close()

    asyncio.run(scenario())
