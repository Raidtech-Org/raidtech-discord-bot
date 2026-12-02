import asyncio
from pathlib import Path
from types import SimpleNamespace

import discord

from modules.media_releases import MediaReleasesCog, database
from modules.media_releases.logic import Record, build_embed, link_buttons, mention_lines, plan

TODAY = "2026-12-04"


def event(event_id="tv-1-s1-e5", day=TODAY, available=False, missing=False, kind="tv", short="S01E05"):
    return {
        "id": event_id, "date": day, "kind": kind, "short": short, "title": "Show",
        "subtitle": f"{short} · Title", "overview": "x " * 300, "poster": "https://img.test/p.jpg",
        "available": available, "missing": missing,
        "links": {"jellyfin": "https://jf.test/web/#/details?id=1", "seerr": "https://seerr.test/tv/1"},
        "audience": [{"jellyfin_user_id": "a", "seerr_user_id": 1, "reasons": ["requested"]}],
    }


# ------------------------------------------------------------------ plan

def kinds(actions):
    return [(a.kind, a.event["id"], a.status, a.ping) for a in actions]


def test_first_run_only_announces_today():
    events = [event("old", "2026-12-02"), event("today"), event("tomorrow", "2026-12-05")]
    assert kinds(plan(events, {}, TODAY, initialized=False, lookback_days=2)) == [
        ("silent", "old", "pending", False),
        ("post", "today", "pending", False),
    ]


def test_new_releases_within_lookback_are_posted_and_pinged_when_available():
    events = [event("a", "2026-12-02", available=True), event("b", "2026-12-01")]
    assert kinds(plan(events, {}, TODAY, initialized=True, lookback_days=2)) == [
        ("post", "a", "available", True),
        ("silent", "b", "pending", False),
    ]


def test_status_change_updates_and_pings_once():
    records = {"a": Record(10, "pending", False), "b": Record(11, "available", True),
               "c": Record(None, "pending", False)}
    events = [event("a", available=True), event("b", missing=True), event("c", available=True)]
    assert kinds(plan(events, records, TODAY, initialized=True, lookback_days=2)) == [
        ("update", "a", "available", True),
        ("update", "b", "missing", False),
    ]


def test_cinema_release_never_pings():
    movie = event("m", kind="movie", short="Cinéma")
    assert kinds(plan([movie], {}, TODAY, initialized=True, lookback_days=2)) == [("post", "m", "cinema", False)]


# ------------------------------------------------------------------ formatting

def test_embed_and_buttons():
    embed = build_embed(event(available=True), "available", [("111", ["requested", "watching"])], 2, "Europe/Paris")
    assert embed["title"] == "📺 Show"
    assert embed["url"] == "https://seerr.test/tv/1"
    assert len(embed["description"]) < 400
    fields = {f["name"]: f["value"] for f in embed["fields"]}
    assert fields["STATUT"] == "✅ Disponible sur Jellyfin"
    assert fields["CONCERNE"] == "<@111> · a demandé, regarde la série\n+ 2 personnes sans Discord lié"
    assert fields["SORTIE"].startswith("📅 <t:")
    discord.Embed.from_dict(embed)  # valid for discord.py
    assert [b[0] for b in link_buttons(event(), "pending", "https://cal.test")] == ["Seerr", "Calendrier"]
    assert [b[0] for b in link_buttons(event(), "available", None)] == ["Regarder", "Seerr"]


def test_mention_lines_fit_in_a_field():
    text = mention_lines([(str(10**17 + i), ["watching"]) for i in range(60)], 0)
    assert len(text) <= 1024 and text.endswith("…")


# ------------------------------------------------------------------ cog end to end

class FakeMessage:
    def __init__(self, channel, message_id, **kwargs):
        self.channel, self.id, self.kwargs = channel, message_id, kwargs
        self.edits, self.replies = [], []

    async def edit(self, **kwargs):
        self.edits.append(kwargs)

    async def reply(self, content, **kwargs):
        self.replies.append(content)


class FakeChannel(discord.abc.Messageable):
    def __init__(self):
        self.sent, self.messages = [], {}

    async def _get_channel(self):
        return self

    async def send(self, content=None, **kwargs):
        message = FakeMessage(self, 1000 + len(self.sent), content=content, **kwargs)
        self.sent.append(message)
        self.messages[message.id] = message
        return message

    def get_partial_message(self, message_id):
        return self.messages[message_id]


class FakeIdentity:
    service = SimpleNamespace(ready=True)

    def mentions_for(self, audience):
        return [("111", ["requested"])], 0


def make_cog(tmp_path):
    channel = FakeChannel()
    bot = SimpleNamespace(
        settings=SimpleNamespace(
            timezone="Europe/Paris",
            media_releases=SimpleNamespace(db_path=Path(tmp_path) / "r.db", lookback_days=2, channel_id=1),
        ),
        identity=FakeIdentity(),
        get_channel=lambda _id: channel,
    )
    cog = MediaReleasesCog(bot)
    cog.db = database(bot.settings.media_releases.db_path)
    return cog, channel


def test_cog_posts_then_edits_and_pings_with_a_reply(tmp_path):
    async def scenario():
        cog, channel = make_cog(tmp_path)
        payload = {"today": TODAY, "calendar_url": "https://cal.test", "events": [event()]}
        await cog.process(payload)  # first run: today's release is posted, nobody pinged yet
        assert len(channel.sent) == 1 and channel.sent[0].kwargs["content"] is None

        payload["events"] = [event(available=True)]
        await cog.process(payload)
        message = channel.sent[0]
        assert len(message.edits) == 1
        assert message.replies == ["✅ **Show** · S01E05 vient d'arriver sur Jellyfin ! <@111>"]

        await cog.process(payload)  # nothing changed: no new message, edit or ping
        assert len(channel.sent) == 1 and len(message.edits) == 1 and len(message.replies) == 1
        cog.db.close()

    asyncio.run(scenario())


def test_role_is_pinged_for_releases_to_add_and_users_left_to_jellyfin_library(tmp_path):
    async def scenario():
        cog, channel = make_cog(tmp_path)
        cog.settings.role_id = 42
        cog.bot.settings.jellyfin_library = SimpleNamespace()  # it pings people on arrival
        payload = {"today": TODAY, "events": [event()]}
        await cog.process(payload)
        assert channel.sent[0].kwargs["content"] == (
            "📥 <@&42> À ajouter : **Show** · S01E05 (sortie le 04/12), pas encore sur Jellyfin.")

        payload["events"] = [event(missing=True)]
        await cog.process(payload)
        assert channel.sent[0].replies == ["⚠️ <@&42> **Show** · S01E05 est toujours absent de Jellyfin."]

        payload["events"] = [event(available=True)]
        await cog.process(payload)  # edited, but nobody pinged here
        assert len(channel.sent[0].edits) == 2 and len(channel.sent[0].replies) == 1
        cog.db.close()

    asyncio.run(scenario())


def test_role_ping_plan():
    actions = plan([event("a"), event("b", available=True), event("m", kind="movie", short="Cinéma")],
                   {}, TODAY, initialized=True, lookback_days=2)
    assert [(a.event["id"], a.role_ping) for a in actions] == [("a", True), ("b", False), ("m", False)]


def test_cog_waits_for_the_identity_directory(tmp_path):
    async def scenario():
        cog, channel = make_cog(tmp_path)
        cog.bot.identity.service = SimpleNamespace(ready=False)
        await cog.process({"today": TODAY, "events": [event(available=True)]})
        assert channel.sent == []
        cog.db.close()

    asyncio.run(scenario())
