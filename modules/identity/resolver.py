"""Pure account-matching logic (no Discord, no network) so it can be tested in isolation."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("raidtech.identity")


class LinkSourceError(RuntimeError):
    """A link source could not be read reliably: keep the previous data instead of unlinking."""


def norm_guid(value) -> str:
    """Jellyfin ids show up with and without dashes depending on the endpoint."""
    return str(value or "").replace("-", "").lower()


def scan_twofactor(directory: Path, provider_id: str) -> dict[str, str]:
    """TwoFactorAuth plugin files → {Authentik uid (OIDC subject): Jellyfin user id}.

    Mirrors Raidtech RPC: an empty or unreadable folder means a broken mount, never "nobody is linked".
    """
    if not directory.is_dir():
        raise LinkSourceError(f"dossier introuvable : {directory}")
    files = 0
    links: dict[str, str] = {}
    for path in sorted(directory.glob("*.json")):
        files += 1
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise LinkSourceError(f"lecture impossible : {path.name} ({exc})") from None
        if not isinstance(data, dict):
            continue
        user_id = data.get("UserId") if isinstance(data.get("UserId"), str) else path.stem
        for link in data.get("SsoLinks") or []:
            if isinstance(link, dict) and link.get("ProviderId") == provider_id and link.get("Subject"):
                links[str(link["Subject"])] = norm_guid(user_id)
    if files == 0:
        raise LinkSourceError("aucun fichier .json (montage ?)")
    return links


@dataclass
class Person:
    name: str = ""
    jellyfin_user_id: str | None = None
    seerr_user_id: int | None = None
    discord_id: str | None = None
    verified: bool = False          # linked through Authentik + JellyfinSecurity
    seerr_discord_id: str | None = None  # what Seerr currently stores

    @property
    def level(self) -> str:
        if self.verified:
            return "verified"
        if self.discord_id:
            return "seerr"
        return "none"


@dataclass
class Directory:
    people: list[Person] = field(default_factory=list)

    def __post_init__(self):
        self.by_jellyfin = {p.jellyfin_user_id: p for p in self.people if p.jellyfin_user_id}
        self.by_seerr = {p.seerr_user_id: p for p in self.people if p.seerr_user_id is not None}
        self.by_discord = {p.discord_id: p for p in self.people if p.discord_id}

    def find(self, jellyfin_user_id=None, seerr_user_id=None) -> Person | None:
        if jellyfin_user_id and norm_guid(jellyfin_user_id) in self.by_jellyfin:
            return self.by_jellyfin[norm_guid(jellyfin_user_id)]
        if seerr_user_id is not None:
            return self.by_seerr.get(int(seerr_user_id))
        return None

    def for_discord(self, discord_id) -> Person | None:
        return self.by_discord.get(str(discord_id))


def build_directory(
    subject_to_jellyfin: dict[str, str],
    discord_to_subject: dict[str, str],
    seerr_users: list[dict],
    jellyfin_names: dict[str, str] | None = None,
) -> Directory:
    """Merge every link source into one person per account.

    seerr_users items: {"id", "name", "jellyfin_user_id", "discord_id"}.
    A verified link always wins over a Discord ID typed in Seerr, and a Discord account can only
    belong to one person: an unverified claim on a verified Discord ID is ignored.
    """
    jellyfin_names = jellyfin_names or {}
    people: dict[str, Person] = {}

    def by_jellyfin(jellyfin_id: str) -> Person:
        key = f"jf:{jellyfin_id}"
        if key not in people:
            people[key] = Person(name=jellyfin_names.get(jellyfin_id, ""), jellyfin_user_id=jellyfin_id)
        return people[key]

    verified_ids = set()
    for discord_id, subject in discord_to_subject.items():
        jellyfin_id = subject_to_jellyfin.get(subject)
        if not jellyfin_id:
            continue
        person = by_jellyfin(jellyfin_id)
        person.discord_id, person.verified = str(discord_id), True
        verified_ids.add(str(discord_id))

    for user in seerr_users:
        jellyfin_id = norm_guid(user.get("jellyfin_user_id")) or None
        person = by_jellyfin(jellyfin_id) if jellyfin_id else people.setdefault(
            f"seerr:{user['id']}", Person())
        person.seerr_user_id = int(user["id"])
        person.name = person.name or user.get("name") or ""
        claimed = str(user.get("discord_id") or "").strip() or None
        person.seerr_discord_id = claimed
        if person.verified or not claimed:
            continue
        if claimed in verified_ids:
            log.warning("Discord ID Seerr de %s déjà lié (vérifié) à un autre compte : ignoré", person.name)
            continue
        person.discord_id = claimed

    return Directory(list(people.values()))


REASON_LABELS = {
    "requested": "a demandé",
    "watchlist": "watchlist",
    "favorite": "favori",
    "watching": "regarde la série",
}


def mention_lines(mentions: list[tuple[str, list[str]]], unlinked: int) -> str:
    """Embed field listing who is concerned and why (mentions in embeds never notify)."""
    lines = [f"<@{discord_id}> · {', '.join(REASON_LABELS.get(r, r) for r in reasons)}"
             for discord_id, reasons in mentions]
    if unlinked:
        lines.append(f"+ {unlinked} personne{'s' if unlinked > 1 else ''} sans Discord lié")
    text = "\n".join(lines)
    return text if len(text) <= 1024 else text[:1000].rsplit("\n", 1)[0] + "\n…"


def resolve_audience(directory: Directory, audience: list[dict], muted: set[str]):
    """Calendar audience → (mentions [(discord_id, reasons)], unlinked_count)."""
    mentions: dict[str, set[str]] = {}
    unlinked = 0
    for entry in audience:
        person = directory.find(entry.get("jellyfin_user_id"), entry.get("seerr_user_id"))
        if not person or not person.discord_id:
            unlinked += 1
            continue
        if person.discord_id in muted:
            continue
        mentions.setdefault(person.discord_id, set()).update(entry.get("reasons") or [])
    ordered = sorted(mentions.items(), key=lambda item: item[0])
    return [(discord_id, sorted(reasons)) for discord_id, reasons in ordered], unlinked
