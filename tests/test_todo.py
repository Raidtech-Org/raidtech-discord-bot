import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import discord

from modules.media_releases import MediaReleasesCog, database as releases_db
from modules.seerr_requests import SeerrRequestsCog, database as requests_db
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


def test_open_requests_keeps_only_what_is_to_download(tmp_path):
    bot = SimpleNamespace(settings=SimpleNamespace(seerr_requests=SimpleNamespace(
        db_path=Path(tmp_path) / "s.db", channel_id=2, track_days=60)))
    cog = SeerrRequestsCog(bot)
    cog.db = requests_db(bot.settings.seerr_requests.db_path)
    rows = [
        (1, 10, {"title": "Arcane"}, [["**Saison 1** : ✅ sur Jellyfin", "**Saison 2** : ⬇️ manque E04"], "todo"], 0),
        (2, 11, {"title": "Film"}, [["📅 **Film** : sortie numérique le 20/12/2026"], "waiting"], 0),
        (3, 12, {"title": "Fini"}, [["✅ **Film** : sur Jellyfin"], "done"], 1),
    ]
    for request_id, message_id, request, signature, done in rows:
        cog.db.execute("INSERT INTO requests VALUES (?, ?, ?, ?, ?, ?)", (
            request_id, message_id, NOW.isoformat(), json.dumps(request), json.dumps(signature), done))
    assert cog.open_requests(NOW) == [{"title": "Arcane", "message_id": 10, "channel_id": 2,
                                       "lines": ["**Saison 2** : ⬇️ manque E04"]}]
    cog.db.close()


def test_outstanding_releases(tmp_path):
    async def scenario():
        bot = SimpleNamespace(settings=SimpleNamespace(media_releases=SimpleNamespace(
            db_path=Path(tmp_path) / "r.db", channel_id=3)))
        cog = MediaReleasesCog(bot)
        cog.db = releases_db(bot.settings.media_releases.db_path)

        def event(event_id, day, **flags):
            return {"id": event_id, "date": day, "kind": "tv", "short": "S01E01", "title": event_id, **flags}

        async def fetch():
            return {"today": "2026-12-04", "events": [
                event("missing", "2026-12-01", missing=True), event("ok", "2026-12-02", available=True),
                event("pending", "2026-12-04"), event("future", "2026-12-05"),
                {**event("cinema", "2026-12-03"), "kind": "movie", "short": "Cinéma"}]}

        cog.fetch = fetch
        found = await cog.outstanding()
        assert [(e["title"], e["status"]) for e in found] == [("missing", "missing"), ("pending", "pending")]
        cog.db.close()

    asyncio.run(scenario())
