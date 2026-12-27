from types import SimpleNamespace

import discord

from core.text import only_users, plain
from modules.jellyfin_library.logic import ping_content
from modules.media_releases.logic import role_ping_content
from modules.seerr_requests import SeerrRequestsCog
from modules.seerr_requests.logic import role_ping
from modules.todo.logic import linked

EVIL = "[Gratuit](https://evil.test) **x**\n# @everyone <@222222222222222222>"


def harmless(text):
    assert "\n" not in text
    assert "\\[Gratuit](https://evil.test)" in text and "\\*\\*x\\*\\*" in text
    assert "@everyone" not in text and "<@222222222222222222>" not in text


def test_plain_keeps_ordinary_text():
    assert plain("L'Été  (2024) : tome 2") == "L'Été (2024) : tome 2"
    assert plain(None) == ""


def test_outside_text_is_escaped_in_every_message():
    media = {"title": EVIL}
    harmless(role_ping(42, media, [], "Raid").replace("<@&42>", ""))
    harmless(role_ping(42, {"title": "Arcane"}, [], EVIL).replace("<@&42>", ""))
    harmless(ping_content(media, [("111", ["requested"])]))
    harmless(role_ping_content({"title": EVIL, "short": "S01E01", "date": "2026-12-01"}, "missing", 42, "Europe/Paris"))


def test_requester_name_is_escaped_in_the_request_embed():
    cog = SeerrRequestsCog(SimpleNamespace(settings=SimpleNamespace(seerr_requests=None), identity=None))
    harmless(cog.requester({"name": EVIL}))
    assert cog.requester({"name": "Raid"}) == "**Raid**"


def test_todo_title_cannot_replace_its_link():
    text = linked(EVIL, "https://discord.com/channels/1/2/3")
    assert text.startswith("[(Gratuit)(https://evil.test)") and text.endswith("](https://discord.com/channels/1/2/3)")


def test_only_users_never_opens_mentions():
    assert only_users([]).to_dict() == {"parse": [], "users": []}
    allowed = only_users([("111", []), ("333", [])], roles=[discord.Object(42)]).to_dict()
    assert allowed == {"parse": [], "users": [111, 333], "roles": [42]}
    assert len(only_users([(str(n), []) for n in range(1, 150)]).to_dict()["users"]) == 100
