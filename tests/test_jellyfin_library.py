import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import discord

from modules.jellyfin_library import JellyfinLibraryCog, database
from modules.jellyfin_library.logic import (
    badge, build_embed, describe, due_groups, fulfilled_requests, normalize, ranges, season_parts,
    short_summary, should_merge, stream_info, summary_lines,
)
from modules.jellyfin_library.sources import Jellyfin

NOW = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)


def episode(item_id, season, number, series="ser1", end=None):
    return {"Id": item_id, "Type": "Episode", "SeriesId": series, "ParentIndexNumber": season,
            "IndexNumber": number, "IndexNumberEnd": end}


# ------------------------------------------------------------------ items and batching

def test_normalize():
    assert normalize({"Id": "AB-CD", "Type": "Movie", "ProviderIds": {"Tmdb": "10"}}) == {
        "id": "abcd", "group": "movie:abcd", "key": "movie:tmdb:10", "episodes": []}
    item = normalize(episode("e1", 2, 3, end=4))
    assert item["group"] == "series:ser1" and item["episodes"] == [(2, 3), (2, 4)]
    assert normalize({"Id": "v", "Type": "Episode", "SeriesId": "s", "LocationType": "Virtual"}) is None
    assert normalize({"Id": "x", "Type": "Series"}) is None


def test_groups_wait_for_a_quiet_period():
    pending = [("series:a", (NOW - timedelta(minutes=30)).isoformat()),
               ("series:a", (NOW - timedelta(minutes=5)).isoformat()),  # still arriving
               ("movie:b", (NOW - timedelta(minutes=20)).isoformat())]
    assert due_groups(pending, NOW, quiet_minutes=15) == ["movie:b"]
    assert should_merge((NOW - timedelta(hours=2)).isoformat(), NOW, 6)
    assert not should_merge((NOW - timedelta(hours=7)).isoformat(), NOW, 6)
    assert not should_merge(None, NOW, 6)


# ------------------------------------------------------------------ summary

def eps(season, numbers):
    return {(season, n) for n in numbers}


def test_ranges():
    assert ranges([1, 2, 3, 4, 7, 9, 10]) == "E01 → E04, E07, E09, E10"


def test_whole_seasons_are_collapsed():
    added = eps(1, range(1, 11)) | eps(2, range(1, 11)) | eps(3, range(1, 9))
    aired = {1: set(range(1, 11)), 2: set(range(1, 11)), 3: set(range(1, 9))}
    parts = season_parts(added, added, aired)
    assert summary_lines(parts, {}) == ["📦 **Saisons 1 à 3** complètes · 28 épisodes"]
    assert badge(parts, new_series=True) == "🆕 Nouvelle série"
    assert short_summary(parts) == "3 saisons complètes"


def test_one_whole_season_and_a_partial_one():
    present = eps(1, range(1, 11)) | eps(2, range(1, 11)) | eps(3, range(1, 7))
    added = eps(2, range(1, 11)) | eps(3, range(1, 7))
    aired = {2: set(range(1, 11)), 3: set(range(1, 9))}
    parts = season_parts(added, present, aired)
    assert summary_lines(parts, {}) == [
        "📦 **Saison 2** complète · 10 épisodes",
        "**Saison 3** · E01 → E06",
    ]
    assert badge(parts, new_series=False) == "📦 Saison complète"


def test_few_episodes_are_listed_with_their_titles_and_completion():
    present = eps(1, range(1, 11))
    added = eps(1, [9, 10])
    parts = season_parts(added, present, {1: set(range(1, 11))})
    titles = {(1, 9): "Avant-dernier", (1, 10): "Final"}
    assert summary_lines(parts, titles) == [
        "**S01E09** · Avant-dernier",
        "**S01E10** · Final · ✅ saison complète",
    ]
    assert badge(parts, new_series=False) == "➕ Nouveaux épisodes"
    assert short_summary(parts) == "Saison 1 · E09, E10"


def test_new_season_badge_and_unknown_air_dates():
    present = eps(1, range(1, 11)) | eps(2, [1])
    parts = season_parts(eps(2, [1]), present, {})
    assert badge(parts, new_series=False) == "🆕 Nouvelle saison"
    assert short_summary(parts) == "S02E01"
    assert not parts[0].complete  # unknown air dates never claim a complete season


# ------------------------------------------------------------------ media details

def test_stream_info():
    info = stream_info([
        {"Type": "Video", "Width": 3840, "Height": 2160, "VideoRangeType": "DOVIWithHDR10"},
        {"Type": "Audio", "Language": "fre"}, {"Type": "Audio", "Language": "eng"},
        {"Type": "Audio", "Language": "fra"}, {"Type": "Subtitle", "Language": "fre"},
        {"Type": "Subtitle", "Language": "und"},
    ])
    assert info == {"quality": "4K · Dolby Vision", "audio": ["Français", "Anglais"], "subtitles": ["Français"]}


def movie_item():
    return {
        "Id": "m1", "Type": "Movie", "Name": "Big Buck Bunny", "ProductionYear": 2008, "ServerId": "srv",
        "Overview": "Un lapin. " * 60, "Taglines": ["Il est gros."], "CommunityRating": 6.4,
        "RunTimeTicks": 8 * 600_000_000, "Genres": ["Animation", "Comédie", "Famille", "Court"],
        "People": [{"Name": "Sacha Goedegebure", "Type": "Director"}],
        "RemoteTrailers": [{"Url": "https://youtube.test/t"}], "ProviderIds": {"Tmdb": "10378"},
        "ImageTags": {"Primary": "p"}, "BackdropImageTags": ["b"],
        "MediaStreams": [{"Type": "Video", "Width": 1920, "Height": 1080}, {"Type": "Audio", "Language": "eng"}],
    }


def test_movie_embed():
    media = describe(movie_item(), "movie", "https://jf.test")
    embed = build_embed(media, [("111", ["requested"])], 1)
    assert embed["title"] == "🎬 Big Buck Bunny (2008)"
    assert embed["url"] == "https://jf.test/web/#/details?id=m1&serverId=srv"
    assert embed["author"]["name"] == "RAIDTECH  /  FILM AJOUTÉ"
    fields = {f["name"]: f["value"] for f in embed["fields"]}
    assert fields["DURÉE"] == "8 min" and fields["NOTE"] == "★ 6.4" and fields["QUALITÉ"] == "1080p"
    assert fields["GENRES"] == "Animation, Comédie, Famille" and fields["AUDIO"] == "Anglais"
    assert "Sacha Goedegebure" in embed["description"] and "*Il est gros.*" in embed["description"]
    discord.Embed.from_dict(embed)


# ------------------------------------------------------------------ cog end to end

class FakeJellyfin:
    def __init__(self):
        self.library = [episode("old1", 1, 1), {"Id": "oldm", "Type": "Movie", "ProviderIds": {"Tmdb": "1"}}]
        self.changed = []

    async def all_media(self):
        return self.library

    async def changed_media(self, since):
        return self.changed

    async def item(self, item_id, fields=None):
        if item_id == "ser1":
            return {"Id": "ser1", "Type": "Series", "Name": "Show", "ProviderIds": {"Tmdb": "5"},
                    "Overview": "Une série."}
        if item_id == "m2":
            return {**movie_item(), "Id": "m2"}
        return {"Id": item_id, "MediaStreams": [], "Overview": "Épisode."}

    async def episodes(self, series_id):
        return {(e["ParentIndexNumber"], e["IndexNumber"]): {"id": e["Id"], "name": f"Ep {e['IndexNumber']}"}
                for e in self.library + self.changed if e.get("Type") == "Episode"}

    async def library_name(self, item_id):
        return "Séries"


class FakeAudience:
    def new_batch(self):
        pass

    async def compute(self, media_type, tmdb_id, item_id, details):
        return [{"jellyfin_user_id": "a", "seerr_user_id": None, "reasons": ["watching"]}]


class FakeIdentity:
    service = SimpleNamespace(ready=True)

    def mentions_for(self, audience):
        return [("111", ["watching"])], 0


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

    async def history(self, limit=100):
        for message in list(reversed(self.sent))[:limit]:
            yield message


def make_cog(tmp_path):
    channel = FakeChannel()
    settings = SimpleNamespace(
        db_path=Path(tmp_path) / "l.db", channel_id=1, quiet_minutes=15, merge_hours=6, merge_recent=3,
        jellyfin_public_url="https://jf.test", seerr_public_url=None, anime_libraries=("anime",))
    bot = SimpleNamespace(settings=SimpleNamespace(timezone="Europe/Paris", jellyfin_library=settings),
                          identity=FakeIdentity(), get_channel=lambda _id: channel)
    cog = JellyfinLibraryCog(bot)
    cog.db = database(settings.db_path)
    cog.jellyfin, cog.seerr, cog.audience = FakeJellyfin(), None, FakeAudience()
    return cog, channel


def test_cog_groups_episodes_and_merges_late_ones(tmp_path):
    async def scenario():
        cog, channel = make_cog(tmp_path)
        jf = cog.jellyfin
        await cog.process(NOW)  # first run: existing library remembered silently
        assert channel.sent == []

        jf.changed = [episode("e2", 1, 2), episode("e3", 1, 3)]
        await cog.process(NOW + timedelta(minutes=2))
        jf.changed.append(episode("e4", 1, 4))
        await cog.process(NOW + timedelta(minutes=10))
        assert channel.sent == []  # still arriving

        await cog.process(NOW + timedelta(minutes=30))
        assert len(channel.sent) == 1
        message = channel.sent[0]
        assert message.kwargs["content"] == "🔔 **Show** · Saison 1 · E02 → E04 est dispo sur Jellyfin ! <@111>"
        assert "**S01E02** · Ep 2" in message.kwargs["embed"].description

        # A late episode edits the same message, without pinging again.
        jf.changed.append(episode("e5", 1, 5))
        await cog.process(NOW + timedelta(minutes=40))
        await cog.process(NOW + timedelta(minutes=60))
        assert len(channel.sent) == 1 and len(message.edits) == 1
        assert "S01E05" in message.edits[0]["embed"].description

        # A better file for an episode already announced (new Jellyfin id) is not announced again.
        jf.changed.append(episode("e5-4k", 1, 5))
        await cog.process(NOW + timedelta(minutes=70))
        await cog.process(NOW + timedelta(minutes=100))
        assert len(channel.sent) == 1 and len(message.edits) == 1
        cog.db.close()

    asyncio.run(scenario())


def test_late_episodes_get_a_new_message_once_the_first_one_scrolled_up(tmp_path):
    async def scenario():
        cog, channel = make_cog(tmp_path)
        jf = cog.jellyfin
        await cog.process(NOW)
        jf.changed = [episode("e2", 1, 2)]
        await cog.process(NOW + timedelta(minutes=1))
        await cog.process(NOW + timedelta(minutes=20))
        first = channel.sent[0]
        for _ in range(3):  # other announcements push it up the channel
            await channel.send(content="autre")

        jf.changed.append(episode("e3", 1, 3))
        await cog.process(NOW + timedelta(minutes=30))
        await cog.process(NOW + timedelta(minutes=50))
        assert first.edits == []
        latest = channel.sent[-1]
        assert latest.kwargs["content"] == "🔔 **Show** · S01E03 est dispo sur Jellyfin ! <@111>"
        assert "S01E02" not in latest.kwargs["embed"].description  # only what is new

        # The new message is the one later episodes now edit.
        jf.changed.append(episode("e4", 1, 4))
        await cog.process(NOW + timedelta(minutes=60))
        await cog.process(NOW + timedelta(minutes=80))
        assert len(latest.edits) == 1 and "S01E04" in latest.edits[0]["embed"].description
        cog.db.close()

    asyncio.run(scenario())


def test_cog_announces_a_movie(tmp_path):
    async def scenario():
        cog, channel = make_cog(tmp_path)
        await cog.process(NOW)
        cog.jellyfin.changed = [{"Id": "m2", "Type": "Movie", "ProviderIds": {"Tmdb": "10378"}}]
        await cog.process(NOW + timedelta(minutes=1))
        await cog.process(NOW + timedelta(minutes=20))
        assert len(channel.sent) == 1
        assert channel.sent[0].kwargs["embed"].title == "🎬 Big Buck Bunny (2008)"
        assert channel.sent[0].kwargs["content"].endswith("<@111>")
        allowed = channel.sent[0].kwargs["allowed_mentions"].to_dict()
        assert allowed == {"parse": [], "users": [111]}  # only the people computed, whatever the text says
        cog.db.close()

    asyncio.run(scenario())


# ------------------------------------------------------------------ private messages to requesters

def seerr_request(user_id, seasons=(), status=2):
    return {"status": status, "seasons": [{"seasonNumber": s} for s in seasons],
            "requestedBy": {"id": user_id, "displayName": f"u{user_id}", "jellyfinUserId": f"jf{user_id}"}}


def details_with(*requests):
    return {"mediaInfo": {"requests": list(requests)}}


def test_fulfilled_requests():
    def ids(details, seasons):
        return [(user["id"], ready) for user, ready in fulfilled_requests(details, seasons)]

    assert ids(None, None) == []
    assert ids(details_with(seerr_request(1), seerr_request(2, status=3)), None) == [(1, [])]  # 2: declined
    series = details_with(seerr_request(1, [1]), seerr_request(1, [2]), seerr_request(2, [3]), seerr_request(3))
    assert ids(series, {1: 10, 2: 8}) == [(1, [1, 2]), (3, [1, 2])]
    assert ids(series, {}) == []  # nothing complete yet


class FakeSeerr:
    def __init__(self, *requests):
        self.requests = requests

    async def details(self, kind, tmdb):
        return details_with(*self.requests)

    async def aired(self, tmdb, seasons, today):
        return {s: {1, 2, 3} for s in seasons}


class FakeUser:
    def __init__(self, error=None):
        self.received, self.error, self.attempts = [], error, 0

    async def send(self, **kwargs):
        self.attempts += 1
        if self.error:
            raise self.error
        self.received.append(kwargs)


def with_requests(cog, users, *requests):
    """users: {Seerr id: FakeUser} for the people who can be messaged."""
    cog.seerr = FakeSeerr(*requests)
    cog.bot.identity.dm_target = lambda jellyfin_id, seerr_id: str(seerr_id) if seerr_id in users else None
    cog.bot.get_user = lambda discord_id: users[discord_id]


def test_requester_gets_one_dm_once_the_season_is_complete(tmp_path):
    async def scenario():
        cog, channel = make_cog(tmp_path)
        users = {1: FakeUser(), 2: FakeUser()}
        with_requests(cog, users, seerr_request(1, [1]), seerr_request(2, [2]), seerr_request(3, [1]))
        await cog.process(NOW)

        cog.jellyfin.changed = [episode("e2", 1, 2)]
        await cog.process(NOW + timedelta(minutes=1))
        await cog.process(NOW + timedelta(minutes=20))
        assert len(channel.sent) == 1 and users[1].received == []  # E03 still missing

        cog.jellyfin.changed.append(episode("e3", 1, 3))  # announced by editing the first message
        await cog.process(NOW + timedelta(minutes=30))
        await cog.process(NOW + timedelta(minutes=50))
        assert len(channel.sent) == 1 and len(users[1].received) == 1
        embed = users[1].received[0]["embed"]
        assert embed.title == "📺 Show" and embed.description == "✅ **Saison 1** · 3 épisodes sur Jellyfin"
        assert users[2].received == []  # asked for another season

        cog.jellyfin.changed.append(episode("e4", 1, 4))  # next weekly episode: no second DM
        await cog.process(NOW + timedelta(minutes=60))
        await cog.process(NOW + timedelta(minutes=80))
        assert len(users[1].received) == 1
        cog.db.close()

    asyncio.run(scenario())


def test_movie_dm_and_failures_do_not_repeat_the_announcement(tmp_path):
    async def scenario():
        cog, channel = make_cog(tmp_path)
        closed = FakeUser(discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "closed"))
        broken = FakeUser(discord.HTTPException(SimpleNamespace(status=500, reason="Error"), "down"))
        users = {1: closed, 2: broken, 3: FakeUser()}
        with_requests(cog, users, *(seerr_request(n) for n in users))
        await cog.process(NOW)
        cog.jellyfin.changed = [{"Id": "m2", "Type": "Movie", "ProviderIds": {"Tmdb": "10378"}}]
        for minutes in (1, 20, 40):
            await cog.process(NOW + timedelta(minutes=minutes))
        assert len(channel.sent) == 1
        assert closed.attempts == broken.attempts == users[3].attempts == 1
        assert "Le film que tu as demandé" in users[3].received[0]["embed"].description
        cog.db.close()

    asyncio.run(scenario())


def test_library_queries_do_not_collapse_collections():
    """Otherwise Jellyfin returns "Taken Collection" and the new movie is never seen."""
    async def scenario():
        jellyfin, queries = Jellyfin(None, "https://jf.test", "k"), []

        async def get(path, params=None):
            queries.append(params)
            return {"Items": [], "TotalRecordCount": 0}

        jellyfin.get = get
        await jellyfin.all_media()
        await jellyfin.changed_media(NOW)
        assert len(queries) == 3
        assert all(q.get("CollapseBoxSetItems") == "false" for q in queries)

    asyncio.run(scenario())
