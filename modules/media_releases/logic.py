"""Pure decision and formatting logic for release announcements (no Discord, no network)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from modules.identity.resolver import mention_lines  # noqa: F401 (re-exported)

STATUS_TEXT = {
    "available": "✅ Disponible sur Jellyfin",
    "pending": "⏳ Pas encore sur Jellyfin",
    "missing": "⚠️ Toujours absent de Jellyfin",
    "cinema": "🎬 Au cinéma",
}
STATUS_COLOR = {
    "available": 0x4CBB7F,
    "pending": 0x5E9BE8,
    "missing": 0xE5645A,
    "cinema": 0xE5A65A,
}


def status_of(event: dict) -> str:
    if event.get("kind") == "movie" and event.get("short") == "Cinéma":
        return "cinema"  # nothing to expect in Jellyfin yet
    if event.get("available"):
        return "available"
    if event.get("missing"):
        return "missing"
    return "pending"


@dataclass
class Record:
    message_id: int | None
    status: str
    pinged: bool


@dataclass
class Action:
    kind: str  # "post" | "update" | "silent"
    event: dict
    status: str
    ping: bool = False       # people concerned: it just became watchable
    role_ping: bool = False  # admin role: out today but not in Jellyfin yet, or still missing


def plan(events: list[dict], records: dict[str, Record], today: str, initialized: bool,
         lookback_days: int) -> list[Action]:
    """Decide what to post, edit or just remember.

    - Only released items (date ≤ today) are announced, one message each.
    - On the very first run, older releases are remembered silently (no backlog flood).
    - People are pinged once, when the item is actually watchable (available).
    - The admin role is pinged when a release is out but not in Jellyfin, and again if it goes missing.
    """
    oldest = (date.fromisoformat(today) - timedelta(days=lookback_days)).isoformat()
    actions = []
    for event in events:
        if event["date"] > today:
            continue
        status = status_of(event)
        record = records.get(event["id"])
        if record is None:
            if (not initialized and event["date"] < today) or event["date"] < oldest:
                actions.append(Action("silent", event, status))
            else:
                actions.append(Action("post", event, status, ping=status == "available",
                                      role_ping=status in ("pending", "missing")))
        elif record.message_id is not None and record.status != status:
            actions.append(Action("update", event, status,
                                  ping=status == "available" and not record.pinged,
                                  role_ping=status == "missing"))
    return actions


def release_timestamp(day: str, tz: str) -> int:
    return int(datetime.combine(date.fromisoformat(day), time(12), ZoneInfo(tz)).timestamp())


def build_embed(event: dict, status: str, mentions, unlinked: int, tz: str) -> dict:
    """Discord embed as a dict (discord.Embed.from_dict)."""
    icon = "🎬" if event.get("kind") == "movie" else "📺"
    overview = (event.get("overview") or "").strip()
    if len(overview) > 350:
        overview = overview[:350].rsplit(" ", 1)[0] + "…"
    links = event.get("links") or {}
    embed = {
        "author": {"name": "RAIDTECH  /  SORTIES"},
        "title": f"{icon} {event.get('title') or 'Sortie'}"[:256],
        "description": f"**{event.get('subtitle') or ''}**" + (f"\n\n{overview}" if overview else ""),
        "color": STATUS_COLOR[status],
        "fields": [
            {"name": "SORTIE", "value": f"📅 <t:{release_timestamp(event['date'], tz)}:D>", "inline": True},
            {"name": "STATUT", "value": STATUS_TEXT[status], "inline": True},
        ],
        "footer": {"text": "RAIDTECH • CALENDRIER DES SORTIES"},
    }
    if links.get("seerr"):
        embed["url"] = links["seerr"]
    if event.get("poster"):
        embed["thumbnail"] = {"url": event["poster"]}
    if mentions or unlinked:
        embed["fields"].append({"name": "CONCERNE", "value": mention_lines(mentions, unlinked), "inline": False})
    return embed


def link_buttons(event: dict, status: str, calendar_url: str | None) -> list[tuple[str, str, str]]:
    """[(label, url, emoji)] for the message's link buttons."""
    links = event.get("links") or {}
    buttons = []
    if status == "available" and links.get("jellyfin"):
        buttons.append(("Regarder", links["jellyfin"], "▶️"))
    if links.get("seerr"):
        buttons.append(("Seerr", links["seerr"], "🔎"))
    if calendar_url:
        buttons.append(("Calendrier", calendar_url, "📅"))
    return buttons


def role_ping_content(event: dict, status: str, role_id: int) -> str:
    label = f"**{event.get('title')}** · {event.get('short')}"
    if status == "missing":
        return f"⚠️ <@&{role_id}> {label} est toujours absent de Jellyfin."
    day = date.fromisoformat(event["date"]).strftime("%d/%m")
    return f"📥 <@&{role_id}> À ajouter : {label} (sortie le {day}), pas encore sur Jellyfin."


def ping_content(event: dict, mentions, announce: bool) -> str | None:
    if not mentions:
        return None
    who = " ".join(f"<@{discord_id}>" for discord_id, _ in mentions)
    label = f"**{event.get('title')}** · {event.get('short')}"
    return f"🔔 {label} est dispo ! {who}" if announce else f"✅ {label} vient d'arriver sur Jellyfin ! {who}"
