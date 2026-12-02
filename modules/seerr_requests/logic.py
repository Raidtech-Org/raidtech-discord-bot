"""Pure logic for Seerr request messages (no Discord, no network).

Requests are auto-approved and nothing downloads on its own: each message is the to-do list of what
to fetch, season by season, and it is edited as episodes land in Jellyfin.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from modules.jellyfin_library.logic import ranges, season_label, title_of

COLOR = {"todo": 0xE5A65A, "waiting": 0x5E9BE8, "done": 0x4CBB7F}
CINEMA_ONLY_DAYS = 90  # a movie in theaters for longer than this is treated as out digitally


@dataclass
class SeasonStatus:
    season: int
    state: str                  # "done" | "partial" | "todo" | "upcoming"
    missing: list[int] = field(default_factory=list)
    have: int = 0               # aired episodes already in Jellyfin
    aired: int = 0
    next_episode: tuple[int, str] | None = None  # (number, air date) of the next one to air
    ongoing: bool = False       # episodes still to air


def short_date(day: str) -> str:
    return date.fromisoformat(day[:10]).strftime("%d/%m")


def long_date(day: str) -> str:
    return date.fromisoformat(day[:10]).strftime("%d/%m/%Y")


def season_status(season: int, episodes: dict[int, str | None], present: set[int], today: date) -> SeasonStatus:
    """episodes: {number: air date or None} from TMDB; present: numbers in Jellyfin."""
    today_iso = today.isoformat()
    aired = sorted(n for n, day in episodes.items() if day and day[:10] <= today_iso)
    upcoming = sorted((day[:10], n) for n, day in episodes.items() if day and day[:10] > today_iso)
    undated = [n for n, day in episodes.items() if not day]
    missing = [n for n in aired if n not in present]
    status = SeasonStatus(season, "done", missing, len(aired) - len(missing), len(aired),
                          (upcoming[0][1], upcoming[0][0]) if upcoming else None,
                          bool(upcoming or undated))
    if not aired:
        status.state = "upcoming"
    elif missing:
        status.state = "todo" if status.have == 0 and not status.ongoing else "partial"
    return status


def season_line(status: SeasonStatus) -> str:
    label = f"**{season_label(status.season)}** : "
    upcoming = ""
    if status.next_episode:
        number, day = status.next_episode
        upcoming = f"📅 E{number:02d} le {short_date(day)}"
    if status.state == "upcoming":
        return label + "📅 pas encore sortie" + (f" (E{status.next_episode[0]:02d} le "
                                                 f"{short_date(status.next_episode[1])})" if status.next_episode else "")
    if status.state == "done":
        text = "✅ sur Jellyfin" if not status.ongoing else f"✅ {status.have}/{status.aired} sortis sur Jellyfin"
        return label + text + (f" · {upcoming}" if upcoming else "")
    if status.state == "todo":
        return label + f"⬇️ à télécharger ({status.aired} épisode{'s' if status.aired > 1 else ''})"
    text = f"⬇️ manque {ranges(status.missing)}"
    if status.have:
        text += f" ({status.have}/{status.aired} sur Jellyfin)"
    return label + text + (f" · {upcoming}" if upcoming else "")


def series_state(statuses: list[SeasonStatus]) -> str:
    if any(s.state in ("todo", "partial") for s in statuses):
        return "todo"
    if any(s.state == "upcoming" or s.ongoing for s in statuses):
        return "waiting"
    return "done"


def digital_release(details: dict, region: str = "FR") -> tuple[str | None, str | None]:
    """(digital date, theatrical date) from TMDB release dates (types 4/5 digital, 2/3 cinema)."""
    results = ((details.get("releases") or {}).get("results")) or []

    def first(types, country):
        dates = [d.get("release_date", "")[:10] for r in results if r.get("iso_3166_1") == country
                 for d in r.get("release_dates") or [] if d.get("type") in types and d.get("release_date")]
        return min(dates) if dates else None

    digital = first({4}, region) or first({4}, "US") or first({5}, region) or first({5}, "US")
    cinema = first({2, 3}, region) or (details.get("releaseDate") or "")[:10] or None
    return digital, cinema


def movie_line(available: bool, details: dict, today: date) -> tuple[str, str]:
    """(line, state)"""
    if available:
        return "✅ **Film** : sur Jellyfin", "done"
    digital, cinema = digital_release(details)
    today_iso = today.isoformat()
    if digital and digital > today_iso:
        return f"📅 **Film** : sortie numérique le {long_date(digital)}", "waiting"
    if not digital and cinema and cinema > today_iso:
        return f"📅 **Film** : au cinéma le {long_date(cinema)}", "waiting"
    # TMDB often has no digital date at all: past this delay, assume it is out digitally.
    if not digital and cinema and cinema > (today - timedelta(days=CINEMA_ONLY_DAYS)).isoformat():
        return f"🎬 **Film** : au cinéma depuis le {long_date(cinema)}, pas encore en numérique", "waiting"
    return "⬇️ **Film** : à télécharger", "todo"


def requested_seasons(request: dict) -> list[int]:
    return sorted({int(s["seasonNumber"]) for s in request.get("seasons") or []
                   if isinstance(s, dict) and s.get("seasonNumber") is not None})


def seasons_text(seasons: list[int]) -> str:
    if not seasons:
        return ""
    if len(seasons) == 1:
        return f"saison {seasons[0]}"
    return f"saisons {', '.join(map(str, seasons[:-1]))} et {seasons[-1]}"


def build_embed(media: dict, requester: str, lines: list[str], state: str, created_at: str | None) -> dict:
    icon = "🎬" if media["kind"] == "movie" else "📺"
    done = "\n\n**🎉 Tout est sur Jellyfin.**" if state == "done" else ""
    embed = {
        "author": {"name": "RAIDTECH  /  DEMANDES"},
        "title": f"📥 {icon} {title_of(media)}"[:256],
        "description": (f"Demandé par {requester}\n\n" + "\n".join(lines) + done)[:4000],
        "color": COLOR[state],
        "footer": {"text": "RAIDTECH • DEMANDES SEERR"},
    }
    if created_at:
        embed["timestamp"] = created_at
    if media.get("seerr_url"):
        embed["url"] = media["seerr_url"]
    if media.get("poster"):
        embed["thumbnail"] = {"url": media["poster"]}
    return embed


def link_buttons(media: dict) -> list[tuple[str, str, str]]:
    buttons = []
    if media.get("seerr_url"):
        buttons.append(("Seerr", media["seerr_url"], "🔎"))
    if media.get("jellyfin_url"):
        buttons.append(("Jellyfin", media["jellyfin_url"], "▶️"))
    return buttons


def role_ping(role_id: int | None, media: dict, seasons: list[int], requester_name: str) -> str | None:
    if not role_id:
        return None
    what = f"**{media['title']}**" + (f" · {seasons_text(seasons)}" if seasons else "")
    return f"📥 <@&{role_id}> Nouvelle demande : {what} (par {requester_name})"
