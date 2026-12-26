"""Network side: Jellyfin and Seerr APIs, and who cares about a media (the audience)."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

import aiohttp

from modules.identity.resolver import norm_guid

log = logging.getLogger("raidtech.jellyfin_library")
TIMEOUT = aiohttp.ClientTimeout(total=30)
ITEM_FIELDS = "ProviderIds,DateCreated"
DETAIL_FIELDS = ("Overview,Genres,People,Taglines,ProviderIds,MediaStreams,RemoteTrailers,"
                 "ProductionYear,CommunityRating,RunTimeTicks")


class Jellyfin:
    def __init__(self, session: aiohttp.ClientSession, url: str, api_key: str):
        self.session, self.url, self.api_key = session, url.rstrip("/"), api_key

    async def get(self, path: str, params=None):
        async with self.session.get(
            f"{self.url}/{path.lstrip('/')}",
            headers={"Authorization": f'MediaBrowser Token="{self.api_key}"'},
            params={k: str(v) for k, v in (params or {}).items()}, timeout=TIMEOUT,
        ) as response:
            response.raise_for_status()
            return await response.json()

    async def _paged(self, params, page_size=500, max_pages=200):
        items, start = [], 0
        for _ in range(max_pages):
            payload = await self.get("Items", {**params, "StartIndex": start, "Limit": page_size})
            batch = payload.get("Items") or []
            items.extend(batch)
            start += len(batch)
            if len(batch) < page_size or start >= int(payload.get("TotalRecordCount") or 0):
                break
        return items

    async def all_media(self):
        """Every movie and episode, with as little data as possible (first run only)."""
        return await self._paged({
            "Recursive": "true", "IncludeItemTypes": "Movie,Episode", "IsMissing": "false",
            "CollapseBoxSetItems": "false", "Fields": "ProviderIds", "EnableImages": "false", "EnableUserData": "false",
        }, page_size=1000)

    async def changed_media(self, since: datetime):
        """Movies and episodes saved since `since`, plus the 100 newest (belt and braces)."""
        # Without CollapseBoxSetItems=false, Jellyfin returns the collection instead of its movies.
        common = {"Recursive": "true", "IncludeItemTypes": "Movie,Episode", "IsMissing": "false",
                  "CollapseBoxSetItems": "false",
                  "Fields": ITEM_FIELDS, "EnableImages": "false", "EnableUserData": "false"}
        changed = await self._paged({
            **common, "MinDateLastSaved": since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")})
        newest = await self.get("Items", {**common, "SortBy": "DateCreated", "SortOrder": "Descending",
                                          "Limit": 100})
        return changed + (newest.get("Items") or [])

    async def item(self, item_id: str, fields: str = DETAIL_FIELDS):
        payload = await self.get("Items", {"Ids": item_id, "Fields": fields})
        items = payload.get("Items") or []
        return items[0] if items else None

    async def episodes(self, series_id: str):
        """Episodes really in Jellyfin: {(season, episode): {"id", "name"}}."""
        payload = await self.get(f"Shows/{series_id}/Episodes", {"IsMissing": "false"})
        found = {}
        for item in payload.get("Items") or []:
            if item.get("LocationType") == "Virtual":
                continue
            season, first = item.get("ParentIndexNumber"), item.get("IndexNumber")
            if season is None or first is None:
                continue
            for number in range(int(first), int(item.get("IndexNumberEnd") or first) + 1):
                found[(int(season), number)] = {"id": norm_guid(item.get("Id")), "name": item.get("Name") or ""}
        return found

    async def find(self, kind: str, tmdb_id, names, hint_id: str | None = None):
        """Jellyfin Movie / Series with this TMDB id, or None.

        Seerr's jellyfinMediaId is tried first; it lags behind Seerr's library scan, so a search by
        name (checked against the TMDB id) covers what arrived since.
        """
        item_type = "Movie" if kind == "movie" else "Series"
        if hint_id:
            item = await self.item(norm_guid(hint_id), fields="ProviderIds")
            if item and item.get("Type") == item_type:
                return item
        for name in dict.fromkeys(n for n in names if n):
            payload = await self.get("Items", {"Recursive": "true", "IncludeItemTypes": item_type,
                                               "SearchTerm": name, "Fields": "ProviderIds", "Limit": 20})
            for item in payload.get("Items") or []:
                if str((item.get("ProviderIds") or {}).get("Tmdb") or "") == str(tmdb_id):
                    return item
        return None

    async def library_name(self, item_id: str) -> str:
        try:
            ancestors = await self.get(f"Items/{item_id}/Ancestors")
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return ""
        for ancestor in ancestors if isinstance(ancestors, list) else []:
            if ancestor.get("Type") == "CollectionFolder":
                return ancestor.get("Name") or ""
        return ""

    async def users(self):
        users = await self.get("Users")
        return [u for u in users if not (u.get("Policy") or {}).get("IsDisabled")] if isinstance(users, list) else []

    async def user_items(self, user_id: str, params: dict):
        """/Items?userId= on Jellyfin 10.9+, /Users/{id}/Items on older servers."""
        try:
            return (await self.get("Items", {**params, "userId": user_id})).get("Items") or []
        except aiohttp.ClientResponseError as exc:
            if exc.status not in (400, 404):
                raise
            return (await self.get(f"Users/{user_id}/Items", params)).get("Items") or []


class Seerr:
    def __init__(self, session: aiohttp.ClientSession, url: str, api_key: str):
        self.session, self.url, self.api_key = session, url.rstrip("/"), api_key

    async def get(self, path: str, params=None):
        async with self.session.get(
            f"{self.url}/api/v1/{path.lstrip('/')}", headers={"X-Api-Key": self.api_key},
            params=params, timeout=TIMEOUT,
        ) as response:
            response.raise_for_status()
            return await response.json()

    async def details(self, media_type: str, tmdb_id) -> dict | None:
        try:
            return await self.get(f"{media_type}/{tmdb_id}", {"language": "fr"})
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            log.warning("Seerr : détails indisponibles pour %s/%s (%s)", media_type, tmdb_id, exc)
            return None

    async def season_episodes(self, tmdb_id, season) -> dict[int, str | None] | None:
        """{episode number: air date or None}, from TMDB through Seerr (None when unavailable)."""
        try:
            payload = await self.get(f"tv/{tmdb_id}/season/{season}")
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            log.warning("Seerr : saison %s de %s indisponible (%s)", season, tmdb_id, exc)
            return None
        return {int(e["episodeNumber"]): (e.get("airDate") or None)
                for e in payload.get("episodes") or [] if e.get("episodeNumber") is not None}

    async def aired(self, tmdb_id, seasons, today: date) -> dict[int, set[int]]:
        """{season: episode numbers already aired}, from TMDB through Seerr."""
        result = {}
        for season in seasons:
            episodes = await self.season_episodes(tmdb_id, season)
            if episodes is not None:
                result[season] = {n for n, day in episodes.items() if day and day[:10] <= today.isoformat()}
        return result

    async def requests(self, take: int = 50, status: str = "all"):
        """Latest requests. status "processing": approved but not (fully) available yet."""
        payload = await self.get("request", {"take": take, "skip": 0, "filter": status,
                                             "sort": "added", "sortDirection": "desc"})
        return payload.get("results") or []

    async def users(self):
        users, skip = [], 0
        while True:
            payload = await self.get("user", {"take": 100, "skip": skip})
            batch = payload.get("results") or []
            users.extend(batch)
            skip += len(batch)
            if len(batch) < 100:
                return users

    async def watchlist(self, user_id) -> set[str]:
        keys, page = set(), 1
        while page <= 10:
            payload = await self.get(f"user/{user_id}/watchlist", {"page": page})
            for item in payload.get("results") or []:
                if item.get("mediaType") in ("movie", "tv") and item.get("tmdbId"):
                    keys.add(f"{item['mediaType']}:{item['tmdbId']}")
            if page >= int(payload.get("totalPages") or 1):
                break
            page += 1
        return keys


class Audience:
    """Who cares about a media: Seerr requesters and watchlists, Jellyfin favorites and viewers.

    Same reasons as Raidtech Calendar, computed on demand. Seerr watchlists are read once per batch.
    """

    def __init__(self, jellyfin: Jellyfin, seerr: Seerr | None, watching_days: int):
        self.jellyfin, self.seerr, self.watching_days = jellyfin, seerr, watching_days
        self._watchlists: list[tuple[dict, set[str]]] | None = None

    def new_batch(self):
        self._watchlists = None

    async def _seerr_watchlists(self):
        if self._watchlists is None:
            self._watchlists = []
            for user in await self.seerr.users():
                try:
                    self._watchlists.append((user, await self.seerr.watchlist(user["id"])))
                except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                    log.debug("Watchlist Seerr indisponible pour %s : %s", user.get("id"), exc)
        return self._watchlists

    async def compute(self, media_type: str, tmdb_id, item_id: str, details: dict | None) -> list[dict]:
        """[{jellyfin_user_id, seerr_user_id, reasons}] for identity.mentions_for."""
        people: dict[str, dict] = {}

        def add(jellyfin_id, seerr_id, reason):
            jellyfin_id = norm_guid(jellyfin_id) or None
            key = f"jf:{jellyfin_id}" if jellyfin_id else f"seerr:{seerr_id}"
            entry = people.setdefault(key, {"jellyfin_user_id": jellyfin_id, "seerr_user_id": seerr_id,
                                            "reasons": set()})
            entry["seerr_user_id"] = entry["seerr_user_id"] or seerr_id
            entry["reasons"].add(reason)

        if self.seerr and tmdb_id:
            for request in ((details or {}).get("mediaInfo") or {}).get("requests") or []:
                user = request.get("requestedBy") or {}
                if user.get("id") is not None:
                    add(user.get("jellyfinUserId"), int(user["id"]), "requested")
            try:
                for user, keys in await self._seerr_watchlists():
                    if f"{media_type}:{tmdb_id}" in keys:
                        add(user.get("jellyfinUserId"), int(user["id"]), "watchlist")
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError) as exc:
                log.warning("Watchlists Seerr indisponibles : %s", exc)

        try:
            since = (datetime.now(timezone.utc) - timedelta(days=self.watching_days)).isoformat()
            for user in await self.jellyfin.users():
                user_id = user.get("Id")
                found = await self.jellyfin.user_items(user_id, {"Ids": item_id})
                if found and (found[0].get("UserData") or {}).get("IsFavorite"):
                    add(user_id, None, "favorite")
                if media_type != "tv":
                    continue
                played = await self.jellyfin.user_items(user_id, {
                    "ParentId": item_id, "IncludeItemTypes": "Episode", "Recursive": "true",
                    "Filters": "IsPlayed", "SortBy": "DatePlayed", "SortOrder": "Descending", "Limit": 1})
                last = ((played[0].get("UserData") or {}).get("LastPlayedDate") or "") if played else ""
                if last and last.replace("Z", "+00:00") >= since:
                    add(user_id, None, "watching")
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            log.warning("Favoris / visionnages Jellyfin indisponibles : %s", exc)

        return [{**p, "reasons": sorted(p["reasons"])} for p in people.values()]
