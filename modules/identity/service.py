"""Network side of the identity directory: Authentik, TwoFactorAuth files and Seerr."""
from __future__ import annotations

import asyncio
import logging
import sqlite3
from pathlib import Path

import aiohttp

from .resolver import Directory, LinkSourceError, build_directory, norm_guid, scan_twofactor

log = logging.getLogger("raidtech.identity")
TIMEOUT = aiohttp.ClientTimeout(total=30)


class MuteStore:
    """People who turned mentions off with /notifs."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), timeout=30)
        self.db.execute("CREATE TABLE IF NOT EXISTS muted (discord_id TEXT PRIMARY KEY)")
        self.db.commit()

    def muted(self) -> set[str]:
        return {row[0] for row in self.db.execute("SELECT discord_id FROM muted")}

    def set_muted(self, discord_id: str, muted: bool):
        if muted:
            self.db.execute("INSERT OR IGNORE INTO muted VALUES (?)", (str(discord_id),))
        else:
            self.db.execute("DELETE FROM muted WHERE discord_id = ?", (str(discord_id),))
        self.db.commit()

    def close(self):
        self.db.close()


class IdentityService:
    def __init__(self, session: aiohttp.ClientSession, config):
        self.session = session
        self.config = config
        self.directory = Directory()
        self.ready = False
        # Last good copy of each source: a failing source never unlinks anybody.
        self._links: dict[str, str] = {}
        self._discord: dict[str, str] = {}
        self._seerr_users: list[dict] = []
        self._uid_cache: dict[int, str | None] = {}

    # ------------------------------------------------------------ Authentik

    async def _authentik_get(self, path: str, params=None):
        async with self.session.get(
            f"{self.config.authentik_url}{path}",
            headers={"Authorization": f"Bearer {self.config.authentik_token}"},
            params=params, timeout=TIMEOUT,
        ) as response:
            response.raise_for_status()
            return await response.json()

    async def _discord_connections(self) -> dict[str, int]:
        """Discord user id → Authentik user pk."""
        found, page = {}, 1
        while page < 100:
            payload = await self._authentik_get("/api/v3/sources/user_connections/oauth/", {
                "source__slug": self.config.authentik_source, "page_size": 100, "page": page})
            for connection in payload.get("results") or []:
                source = connection.get("source_obj") or {}
                if source.get("slug", self.config.authentik_source) != self.config.authentik_source:
                    continue
                if connection.get("identifier") and connection.get("user") is not None:
                    found[str(connection["identifier"])] = int(connection["user"])
            if not (payload.get("pagination") or {}).get("next"):
                return found
            page += 1
        return found

    async def _authentik_uid(self, pk: int) -> str | None:
        if pk not in self._uid_cache:
            user = await self._authentik_get(f"/api/v3/core/users/{pk}/")
            self._uid_cache[pk] = user.get("uid") if user.get("is_active", False) else None
        return self._uid_cache[pk]

    async def _refresh_verified(self):
        links = await asyncio.to_thread(
            scan_twofactor, self.config.twofactor_dir, self.config.oidc_provider_id)
        connections = await self._discord_connections()
        discord = {}
        for discord_id, pk in connections.items():
            uid = await self._authentik_uid(pk)
            if uid:
                discord[discord_id] = uid
        self._links, self._discord = links, discord

    # ------------------------------------------------------------ Seerr

    async def _seerr(self, method: str, path: str, **kwargs):
        async with self.session.request(
            method, f"{self.config.seerr_url}/api/v1/{path}",
            headers={"X-Api-Key": self.config.seerr_api_key}, timeout=TIMEOUT, **kwargs,
        ) as response:
            response.raise_for_status()
            return await response.json()

    async def _refresh_seerr(self):
        users, skip = [], 0
        while True:
            payload = await self._seerr("GET", "user", params={"take": 100, "skip": skip})
            batch = payload.get("results") or []
            users.extend(batch)
            skip += len(batch)
            if len(batch) < 100:
                break
        result = []
        for user in users:
            settings = await self._seerr("GET", f"user/{user['id']}/settings/notifications")
            result.append({
                "id": int(user["id"]),
                "name": user.get("displayName") or user.get("jellyfinUsername") or user.get("username") or "",
                "jellyfin_user_id": norm_guid(user.get("jellyfinUserId")) or None,
                "discord_id": settings.get("discordId"),
            })
        self._seerr_users = result

    async def _push_to_seerr(self, directory: Directory):
        """Copy verified Discord IDs into Seerr, so Seerr's own notifications mention people too."""
        for person in directory.people:
            if not (person.verified and person.seerr_user_id is not None):
                continue
            if person.seerr_discord_id == person.discord_id:
                continue
            path = f"user/{person.seerr_user_id}/settings/notifications"
            try:
                settings = await self._seerr("GET", path)
                settings["discordId"] = person.discord_id
                await self._seerr("POST", path, json=settings)
                person.seerr_discord_id = person.discord_id
                log.info("Discord ID synchronisé dans Seerr pour %s", person.name or person.seerr_user_id)
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                log.warning("Synchronisation Seerr impossible pour %s : %s", person.seerr_user_id, exc)

    # ------------------------------------------------------------ refresh

    async def refresh(self):
        if self.config.verified_enabled:
            try:
                await self._refresh_verified()
            except (LinkSourceError, aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                log.warning("Liens vérifiés non actualisés, version précédente conservée : %s", exc)
        if self.config.seerr_enabled:
            try:
                await self._refresh_seerr()
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError) as exc:
                log.warning("Utilisateurs Seerr non actualisés, version précédente conservée : %s", exc)

        directory = build_directory(self._links, self._discord, self._seerr_users)
        if self.config.seerr_enabled and self.config.sync_seerr:
            await self._push_to_seerr(directory)
        self.directory = directory
        self.ready = True
        counts = {"verified": 0, "seerr": 0, "none": 0}
        for person in directory.people:
            counts[person.level] += 1
        log.info("Annuaire Discord : %s liés (vérifiés), %s via Seerr seulement, %s sans Discord",
                 counts["verified"], counts["seerr"], counts["none"])
