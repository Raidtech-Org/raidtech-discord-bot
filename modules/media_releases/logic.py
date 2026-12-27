"""Pure decision and formatting logic for release announcements (no Discord, no network)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from core.text import plain
from modules.identity.resolver import mention_lines  # noqa: F401 (re-exported)

# Local hour a release comes out when only its day is known (movies, many streaming services).
DEFAULT_HOUR = 9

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


def air_time(event: dict) -> datetime | None:
    """When the release comes out, if the calendar knows more than the day."""
    try:
        parsed = datetime.fromisoformat(event.get("airs_at") or "")
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def is_out(event: dict, tz: str, now: datetime | None = None) -> bool:
    """Out at its air time when known (it can fall on the day before or after), else at DEFAULT_HOUR."""
    out_at = air_time(event) or datetime.combine(
        date.fromisoformat(event["date"]), time(DEFAULT_HOUR), ZoneInfo(tz))
    return out_at <= (now or datetime.now(timezone.utc))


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
         lookback_days: int, retry: frozenset[str] | set[str] = frozenset(),
         tz: str = "Europe/Paris", now: datetime | None = None) -> list[Action]:
    """Decide what to post, edit or just remember.

    - Only released items are announced (see is_out), one message each.
    - On the very first run, older releases are remembered silently (no backlog flood).
    - `retry`: events whose post failed. They are still owed a message, however old they are now.
    - People are pinged once, when the item is actually watchable (available).
    - The admin role is pinged when a release is out but not in Jellyfin, and again if it goes missing.
    """
    oldest = (date.fromisoformat(today) - timedelta(days=lookback_days)).isoformat()
    actions = []
    for event in events:
        record = records.get(event["id"])
        # Once handled, a release stays so even if its air time moves.
        if record is None and not is_out(event, tz, now):
            continue
        status = status_of(event)
        if record is None:
            too_old = (not initialized and event["date"] < today) or event["date"] < oldest
            if too_old and event["id"] not in retry:
                actions.append(Action("silent", event, status))
            else:
                actions.append(Action("post", event, status, ping=status == "available",
                                      role_ping=status in ("pending", "missing")))
        elif record.message_id is not None and record.status != status:
            actions.append(Action("update", event, status,
                                  ping=status == "available" and not record.pinged,
                                  role_ping=status == "missing"))
    return actions


def release_text(event: dict, tz: str) -> str:
    """Discord timestamp: day and time when the air time is known, else the day."""
    airs_at = air_time(event)
    if airs_at:
        return f"📅 <t:{int(airs_at.timestamp())}:f>"
    noon = datetime.combine(date.fromisoformat(event["date"]), time(12), ZoneInfo(tz))
    return f"📅 <t:{int(noon.timestamp())}:D>"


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
        "description": f"**{plain(event.get('subtitle'))}**" + (f"\n\n{overview}" if overview else ""),
        "color": STATUS_COLOR[status],
        "fields": [
            {"name": "SORTIE", "value": release_text(event, tz), "inline": True},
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


def role_ping_content(event: dict, status: str, role_id: int, tz: str) -> str:
    label = f"**{plain(event.get('title'))}** · {plain(event.get('short'))}"
    if status == "missing":
        return f"⚠️ <@&{role_id}> {label} est toujours absent de Jellyfin."
    airs_at = air_time(event)
    out = (airs_at.astimezone(ZoneInfo(tz)).strftime("%d/%m à %H:%M") if airs_at
           else date.fromisoformat(event["date"]).strftime("%d/%m"))
    return f"📥 <@&{role_id}> À ajouter : {label} (sortie le {out}), pas encore sur Jellyfin."


def ping_content(event: dict, mentions, announce: bool) -> str | None:
    if not mentions:
        return None
    who = " ".join(f"<@{discord_id}>" for discord_id, _ in mentions)
    label = f"**{plain(event.get('title'))}** · {plain(event.get('short'))}"
    return f"🔔 {label} est dispo ! {who}" if announce else f"✅ {label} vient d'arriver sur Jellyfin ! {who}"
