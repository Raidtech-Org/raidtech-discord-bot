import asyncio
import json
from types import SimpleNamespace

import pytest

from modules.identity.resolver import (
    LinkSourceError, build_directory, resolve_audience, scan_twofactor,
)
from modules.identity.service import IdentityService, MuteStore

PROVIDER = "connect-with-discord"


def write_user(folder, name, user_id, links):
    (folder / f"{name}.json").write_text(json.dumps({"UserId": user_id, "SsoLinks": links}), encoding="utf-8")


def test_scan_twofactor_keeps_only_the_discord_provider(tmp_path):
    write_user(tmp_path, "a", "AAAA-1111", [{"ProviderId": PROVIDER, "Subject": "uid-a"},
                                            {"ProviderId": "other", "Subject": "uid-x"}])
    write_user(tmp_path, "b", "bbbb2222", [])
    assert scan_twofactor(tmp_path, PROVIDER) == {"uid-a": "aaaa1111"}


def test_scan_twofactor_refuses_an_empty_or_missing_folder(tmp_path):
    with pytest.raises(LinkSourceError):
        scan_twofactor(tmp_path, PROVIDER)
    with pytest.raises(LinkSourceError):
        scan_twofactor(tmp_path / "nope", PROVIDER)


SEERR_USERS = [
    {"id": 1, "name": "Alice", "jellyfin_user_id": "aaaa1111", "discord_id": None},
    {"id": 2, "name": "Bob", "jellyfin_user_id": "bbbb2222", "discord_id": "222"},
    {"id": 3, "name": "Mallory", "jellyfin_user_id": None, "discord_id": "111"},  # claims Alice's Discord
    {"id": 4, "name": "Carol", "jellyfin_user_id": "cccc3333", "discord_id": "999"},
]


def directory():
    return build_directory(
        subject_to_jellyfin={"uid-a": "aaaa1111", "uid-c": "cccc3333"},
        discord_to_subject={"111": "uid-a", "333": "uid-c", "444": "uid-unknown"},
        seerr_users=SEERR_USERS,
    )


def test_directory_merges_every_link_source():
    d = directory()
    alice = d.find(jellyfin_user_id="AAAA-1111")
    assert (alice.discord_id, alice.verified, alice.seerr_user_id, alice.name) == ("111", True, 1, "Alice")
    bob = d.find(seerr_user_id=2)
    assert (bob.discord_id, bob.verified) == ("222", False)  # Seerr only: mentions, nothing else
    carol = d.find(jellyfin_user_id="cccc3333")
    assert (carol.discord_id, carol.verified, carol.seerr_discord_id) == ("333", True, "999")  # verified wins
    mallory = d.find(seerr_user_id=3)
    assert mallory.discord_id is None  # can't hijack a verified Discord account
    assert d.for_discord("111") is alice
    assert d.for_discord("444") is None  # Authentik user with no Jellyfin link


def test_resolve_audience_dedupes_mutes_and_counts_unlinked():
    audience = [
        {"jellyfin_user_id": "aaaa1111", "seerr_user_id": 1, "reasons": ["requested"]},
        {"jellyfin_user_id": "aaaa1111", "seerr_user_id": None, "reasons": ["watching"]},
        {"jellyfin_user_id": None, "seerr_user_id": 2, "reasons": ["watchlist"]},
        {"jellyfin_user_id": "cccc3333", "seerr_user_id": 4, "reasons": ["favorite"]},
        {"jellyfin_user_id": "dddd4444", "seerr_user_id": None, "reasons": ["watching"]},
    ]
    mentions, unlinked = resolve_audience(directory(), audience, muted={"333"})
    assert mentions == [("111", ["requested", "watching"]), ("222", ["watchlist"])]
    assert unlinked == 1


def test_mute_store(tmp_path):
    store = MuteStore(tmp_path / "identity.db")
    store.set_muted("1", True)
    store.set_muted("2", True)
    store.set_muted("2", False)
    assert store.muted() == {"1"}
    store.close()


def config(tmp_path, **overrides):
    values = dict(
        authentik_url="https://auth.test", authentik_token="t", authentik_source="discord",
        twofactor_dir=tmp_path, oidc_provider_id=PROVIDER, seerr_url="https://seerr.test",
        seerr_api_key="k", sync_seerr=True, verified_enabled=True, seerr_enabled=True,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def fake_service(tmp_path, seerr_settings, posted, authentik_down=False):
    service = IdentityService(session=None, config=config(tmp_path))

    async def authentik(path, params=None):
        if authentik_down:
            raise asyncio.TimeoutError()
        if path.startswith("/api/v3/sources/user_connections/oauth/"):
            return {"results": [{"identifier": "111", "user": 7, "source_obj": {"slug": "discord"}}],
                    "pagination": {"next": 0}}
        if path == "/api/v3/core/users/7/":
            return {"uid": "uid-a", "is_active": True}
        raise AssertionError(path)

    async def seerr(method, path, **kwargs):
        if method == "GET" and path == "user":
            return {"results": [{"id": 1, "displayName": "Alice", "jellyfinUserId": "aaaa-1111"}]}
        if path == "user/1/settings/notifications":
            if method == "POST":
                posted.append(kwargs["json"])
                seerr_settings.update(kwargs["json"])
            return dict(seerr_settings)
        raise AssertionError(path)

    service._authentik_get = authentik
    service._seerr = seerr
    return service


def test_refresh_pushes_verified_discord_id_into_seerr_once(tmp_path):
    write_user(tmp_path, "a", "aaaa1111", [{"ProviderId": PROVIDER, "Subject": "uid-a"}])
    settings = {"discordId": "", "discordEnabled": True, "emailEnabled": False}
    posted = []
    service = fake_service(tmp_path, settings, posted)
    asyncio.run(service.refresh())
    assert posted == [{"discordId": "111", "discordEnabled": True, "emailEnabled": False}]
    assert service.directory.for_discord("111").verified
    asyncio.run(service.refresh())
    assert len(posted) == 1  # already in sync


def test_authentik_outage_keeps_previous_links(tmp_path):
    write_user(tmp_path, "a", "aaaa1111", [{"ProviderId": PROVIDER, "Subject": "uid-a"}])
    posted = []
    service = fake_service(tmp_path, {"discordId": "111"}, posted)
    asyncio.run(service.refresh())
    service._authentik_get = fake_service(tmp_path, {}, [], authentik_down=True)._authentik_get
    asyncio.run(service.refresh())
    assert service.directory.for_discord("111").verified  # nobody is unlinked by an outage
