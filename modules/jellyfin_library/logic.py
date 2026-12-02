"""Pure logic for Jellyfin library announcements (no Discord, no network).

What arrives in Jellyfin is grouped per series, so a season imported file by file gives one message
saying what came in ("Saison 2 complète", "Saison 3 · E01 → E04") instead of one message per episode.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from modules.identity.resolver import mention_lines, norm_guid

# kind -> (icon, label, color)
KIND_STYLE = {
    "movie": ("🎬", "FILM", 0x5E9BE8),
    "series": ("📺", "SÉRIE", 0x4CBB7F),
    "anime": ("🍥", "ANIME", 0xE36FA8),
}

LANGUAGES = {
    "fre": "Français", "fra": "Français", "fr": "Français",
    "eng": "Anglais", "en": "Anglais",
    "jpn": "Japonais", "ja": "Japonais",
    "spa": "Espagnol", "es": "Espagnol",
    "ger": "Allemand", "deu": "Allemand", "de": "Allemand",
    "ita": "Italien", "it": "Italien",
    "kor": "Coréen", "ko": "Coréen",
    "chi": "Chinois", "zho": "Chinois", "zh": "Chinois",
    "por": "Portugais", "pt": "Portugais",
    "rus": "Russe", "ru": "Russe",
    "ara": "Arabe", "ar": "Arabe",
    "dut": "Néerlandais", "nld": "Néerlandais", "nl": "Néerlandais",
    "hin": "Hindi", "hi": "Hindi",
}
HDR = {"HDR10": "HDR10", "HDR10Plus": "HDR10+", "HLG": "HLG", "DOVI": "Dolby Vision",
       "DOVIWithHDR10": "Dolby Vision", "DOVIWithHLG": "Dolby Vision", "DOVIWithSDR": "Dolby Vision",
       "DOVIWithHDR10Plus": "Dolby Vision"}

MAX_SUMMARY_LINES = 12
DETAILED_EPISODES = 4  # up to this many loose episodes, each gets its own line with its title


# ------------------------------------------------------------------ Jellyfin items

def normalize(item: dict) -> dict | None:
    """Jellyfin Movie / Episode → {id, group, key, episodes}.

    `group` is what one Discord message covers (a movie, or every new episode of a series).
    `key` identifies the media itself, so a file replaced by a better version (new Jellyfin id)
    is not announced twice.
    """
    item_id = norm_guid(item.get("Id"))
    if not item_id or item.get("LocationType") == "Virtual":
        return None
    if item.get("Type") == "Movie":
        tmdb = (item.get("ProviderIds") or {}).get("Tmdb")
        return {"id": item_id, "group": f"movie:{item_id}",
                "key": f"movie:tmdb:{tmdb}" if tmdb else f"movie:{item_id}", "episodes": []}
    if item.get("Type") == "Episode":
        series = norm_guid(item.get("SeriesId"))
        if not series:
            return None
        season, first = item.get("ParentIndexNumber"), item.get("IndexNumber")
        if season is None or first is None:
            return {"id": item_id, "group": f"series:{series}", "key": f"item:{item_id}", "episodes": []}
        last = item.get("IndexNumberEnd") or first
        episodes = [(int(season), number) for number in range(int(first), int(last) + 1)]
        return {"id": item_id, "group": f"series:{series}", "key": f"ep:{series}:{season}:{first}",
                "episodes": episodes}
    return None


def due_groups(pending: list[tuple[str, str]], now: datetime, quiet_minutes: int) -> list[str]:
    """pending: [(group, seen_at iso)]. A group is due once nothing new came in for `quiet_minutes`."""
    last: dict[str, str] = {}
    for group, seen_at in pending:
        last[group] = max(last.get(group, ""), seen_at)
    limit = (now - timedelta(minutes=quiet_minutes)).isoformat()
    return sorted(group for group, seen in last.items() if seen <= limit)


def should_merge(posted_at: str | None, now: datetime, merge_hours: int) -> bool:
    """Episodes arriving a few hours after an announcement edit it instead of posting again."""
    return bool(posted_at) and posted_at >= (now - timedelta(hours=merge_hours)).isoformat()


# ------------------------------------------------------------------ episode summary

@dataclass
class SeasonPart:
    season: int
    added: list[int]
    complete: bool = False  # every aired episode of the season is now in Jellyfin
    whole: bool = False     # ... and all of them arrived in this announcement
    new: bool = False       # the season had nothing in Jellyfin before


def season_parts(added: set[tuple[int, int]], present: set[tuple[int, int]],
                 aired: dict[int, set[int]]) -> list[SeasonPart]:
    """added: episodes of this announcement; present: every episode in Jellyfin now;
    aired: {season: episode numbers already aired} (empty when unknown: nothing is called complete)."""
    parts = []
    for season in sorted({s for s, _ in added}):
        episodes = sorted({e for s, e in added if s == season})
        have = {e for s, e in present if s == season} | set(episodes)
        expected = aired.get(season) or set()
        complete = bool(expected) and expected <= have
        new = have <= set(episodes)
        parts.append(SeasonPart(season, episodes, complete, complete and new, new))
    return parts


def ranges(numbers) -> str:
    runs, start, prev = [], None, None
    for number in sorted(set(numbers)):
        if start is not None and number == prev + 1:
            prev = number
            continue
        if start is not None:
            runs.append((start, prev))
        start = prev = number
    if start is not None:
        runs.append((start, prev))
    text = []
    for a, b in runs:
        if a == b:
            text.append(f"E{a:02d}")
        elif b == a + 1:
            text.append(f"E{a:02d}, E{b:02d}")
        else:
            text.append(f"E{a:02d} → E{b:02d}")
    return ", ".join(text)


def season_label(season: int) -> str:
    return "Épisodes spéciaux" if season == 0 else f"Saison {season}"


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'s' if count > 1 else ''}"


def badge(parts: list[SeasonPart], new_series: bool) -> str:
    total = sum(len(p.added) for p in parts)
    if new_series:
        return "🆕 Nouvelle série"
    wholes = sum(1 for p in parts if p.whole)
    if wholes:
        return "📦 Saison complète" if wholes == 1 else "📦 Saisons complètes"
    if any(p.new and p.season > 0 for p in parts):
        return "🆕 Nouvelle saison"
    return "➕ Nouvel épisode" if total == 1 else "➕ Nouveaux épisodes"


def summary_lines(parts: list[SeasonPart], titles: dict[tuple[int, int], str]) -> list[str]:
    """Human summary of what arrived, whole seasons first collapsed into runs."""
    lines: list[str] = []

    # Consecutive whole seasons → one line ("Saisons 1 à 3 complètes").
    run: list[SeasonPart] = []

    def flush():
        if not run:
            return
        count = sum(len(p.added) for p in run)
        if len(run) == 1:
            lines.append(f"📦 **{season_label(run[0].season)}** complète · {plural(count, 'épisode')}")
        else:
            lines.append(f"📦 **Saisons {run[0].season} à {run[-1].season}** complètes · "
                         f"{plural(count, 'épisode')}")
        run.clear()

    loose = [p for p in parts if not p.whole]
    detailed = sum(len(p.added) for p in loose) <= DETAILED_EPISODES
    for part in parts:
        if part.whole and part.season > 0:
            if run and run[-1].season != part.season - 1:
                flush()
            run.append(part)
            continue
        flush()
        done = " · ✅ saison complète" if part.complete else ""
        if part.whole:  # specials, never merged into a run
            lines.append(f"📦 **{season_label(part.season)}** · {plural(len(part.added), 'épisode')}")
        elif detailed:
            for index, number in enumerate(part.added):
                title = titles.get((part.season, number))
                code = f"S{part.season:02d}E{number:02d}"
                line = f"**{code}**" + (f" · {title}" if title else "")
                lines.append(line + (done if index == len(part.added) - 1 else ""))
        else:
            lines.append(f"**{season_label(part.season)}** · {ranges(part.added)}{done}")
    flush()

    if len(lines) > MAX_SUMMARY_LINES:
        hidden = len(lines) - MAX_SUMMARY_LINES + 1
        lines = lines[:MAX_SUMMARY_LINES - 1] + [f"… et {hidden} autre{'s' if hidden > 1 else ''}"]
    return lines


def short_summary(parts: list[SeasonPart]) -> str:
    """One-liner for the ping message."""
    total = sum(len(p.added) for p in parts)
    if total == 1:
        part = parts[0]
        return f"S{part.season:02d}E{part.added[0]:02d}"
    if len(parts) == 1:
        part = parts[0]
        if part.whole:
            return f"{season_label(part.season)} complète"
        return f"{season_label(part.season)} · {ranges(part.added)}"
    if all(p.whole for p in parts):
        return f"{plural(len(parts), 'saison')} complète{'s' if len(parts) > 1 else ''}"
    return f"{plural(total, 'épisode')} sur {plural(len(parts), 'saison')}"


# ------------------------------------------------------------------ media details

def language(code) -> str | None:
    code = str(code or "").strip().lower()
    if not code or code in ("und", "unk", "mul", "zxx"):
        return None
    return LANGUAGES.get(code, code.upper())


def unique(values) -> list:
    seen = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return seen


def stream_info(streams: list[dict]) -> dict:
    """MediaStreams → {quality, audio, subtitles}."""
    video = next((s for s in streams or [] if s.get("Type") == "Video"), None)
    quality = None
    if video:
        width, height = int(video.get("Width") or 0), int(video.get("Height") or 0)
        if width >= 3200 or height >= 2000:
            quality = "4K"
        elif width >= 1800 or height >= 1000:
            quality = "1080p"
        elif width >= 1200 or height >= 700:
            quality = "720p"
        elif height:
            quality = f"{height}p"
        hdr = HDR.get(video.get("VideoRangeType") or "")
        if quality and hdr:
            quality = f"{quality} · {hdr}"
    return {
        "quality": quality,
        "audio": unique(language(s.get("Language")) for s in streams or [] if s.get("Type") == "Audio"),
        "subtitles": unique(language(s.get("Language")) for s in streams or [] if s.get("Type") == "Subtitle"),
    }


def runtime(ticks) -> str | None:
    minutes = round(int(ticks or 0) / 600_000_000)
    if minutes <= 0:
        return None
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d}"


def trim(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + "…"


def describe(item: dict, kind: str, public_url: str | None) -> dict:
    """Jellyfin Movie / Series → the media dict used by build_embed."""
    item_id = norm_guid(item.get("Id"))
    media = {
        "kind": kind,
        "title": item.get("Name") or "Sans titre",
        "year": item.get("ProductionYear"),
        "overview": item.get("Overview") or "",
        "tagline": (item.get("Taglines") or [None])[0],
        "rating": item.get("CommunityRating"),
        "runtime": runtime(item.get("RunTimeTicks")) if kind == "movie" else None,
        "genres": (item.get("Genres") or [])[:3],
        "directors": [p.get("Name") for p in item.get("People") or [] if p.get("Type") == "Director"][:2],
        "trailer": next((t.get("Url") for t in item.get("RemoteTrailers") or [] if t.get("Url")), None),
        "tmdb": (item.get("ProviderIds") or {}).get("Tmdb"),
        "jellyfin_url": None, "poster": None, "backdrop": None, "seerr_url": None,
        "quality": None, "audio": [], "subtitles": [],
    }
    if public_url:
        base = public_url.rstrip("/")
        server = f"&serverId={item['ServerId']}" if item.get("ServerId") else ""
        media["jellyfin_url"] = f"{base}/web/#/details?id={item_id}{server}"
        tags = item.get("ImageTags") or {}
        if tags.get("Primary"):
            media["poster"] = f"{base}/Items/{item_id}/Images/Primary?maxHeight=500&tag={tags['Primary']}"
        backdrops = item.get("BackdropImageTags") or []
        if backdrops:
            media["backdrop"] = f"{base}/Items/{item_id}/Images/Backdrop/0?maxWidth=1280&tag={backdrops[0]}"
    if kind == "movie":
        media.update(stream_info(item.get("MediaStreams") or []))
    return media


def apply_seerr(media: dict, details: dict | None, seerr_public_url: str | None, media_type: str):
    """Prefer TMDB images (always public) and add the Seerr link."""
    if details:
        if details.get("posterPath"):
            media["poster"] = f"https://image.tmdb.org/t/p/w500{details['posterPath']}"
        if details.get("backdropPath"):
            media["backdrop"] = f"https://image.tmdb.org/t/p/w1280{details['backdropPath']}"
        if not media.get("trailer"):
            for video in details.get("relatedVideos") or []:
                if video.get("type") == "Trailer" and video.get("url"):
                    media["trailer"] = video["url"]
                    break
    if seerr_public_url and media.get("tmdb"):
        media["seerr_url"] = f"{seerr_public_url.rstrip('/')}/{media_type}/{media['tmdb']}"


# ------------------------------------------------------------------ Discord

def title_of(media: dict) -> str:
    return media["title"] + (f" ({media['year']})" if media.get("year") else "")


def build_embed(media: dict, mentions, unlinked: int, lines: list[str] | None = None,
                badge_text: str | None = None, overview: str | None = None) -> dict:
    """Discord embed as a dict (discord.Embed.from_dict)."""
    icon, label, color = KIND_STYLE[media["kind"]]
    description = []
    if badge_text:
        description.append(f"**{badge_text}**")
    if lines:
        description.extend(lines)
    if media.get("tagline") and media["kind"] == "movie":
        description.append(f"*{trim(media['tagline'], 200)}*")
    text = trim(media.get("overview") if overview is None else overview, 350)
    if text:
        description.append(("\n" if description else "") + text)
    if media.get("directors"):
        description.append(f"\n🎬 Réalisé par {', '.join(media['directors'])}")

    fields = []

    def field(name, value):
        if value:
            fields.append({"name": name, "value": str(value)[:1024], "inline": True})

    field("GENRES", ", ".join(media.get("genres") or []))
    field("DURÉE", media.get("runtime"))
    if media.get("rating"):
        field("NOTE", f"★ {float(media['rating']):.1f}")
    field("QUALITÉ", media.get("quality"))
    field("AUDIO", ", ".join(media.get("audio") or []))
    field("SOUS-TITRES", ", ".join(media.get("subtitles") or []))
    if mentions or unlinked:
        fields.append({"name": "CONCERNE", "value": mention_lines(mentions, unlinked), "inline": False})

    embed = {
        "author": {"name": f"RAIDTECH  /  {label} AJOUTÉ{'E' if media['kind'] == 'series' else ''}"},
        "title": f"{icon} {title_of(media)}"[:256],
        "description": "\n".join(description)[:4000],
        "color": color,
        "fields": fields,
        "footer": {"text": "RAIDTECH • NOUVEAU SUR JELLYFIN"},
    }
    if media.get("jellyfin_url"):
        embed["url"] = media["jellyfin_url"]
    if media.get("poster"):
        embed["thumbnail"] = {"url": media["poster"]}
    if media.get("backdrop"):
        embed["image"] = {"url": media["backdrop"]}
    return embed


def link_buttons(media: dict) -> list[tuple[str, str, str]]:
    """[(label, url, emoji)]"""
    buttons = []
    if media.get("jellyfin_url"):
        buttons.append(("Regarder", media["jellyfin_url"], "▶️"))
    if media.get("trailer"):
        buttons.append(("Bande-annonce", media["trailer"], "🎞️"))
    if media.get("seerr_url"):
        buttons.append(("Seerr", media["seerr_url"], "🔎"))
    return buttons


def ping_content(media: dict, mentions, summary: str | None = None) -> str | None:
    if not mentions:
        return None
    who = " ".join(f"<@{discord_id}>" for discord_id, _ in mentions)
    label = f"**{media['title']}**" + (f" · {summary}" if summary else "")
    return f"🔔 {label} est dispo sur Jellyfin ! {who}"
