"""/a-telecharger: everything left to download, in one embed (pure formatting, no Discord)."""
from __future__ import annotations

from datetime import date

LIMIT = 3900  # embed description is capped at 4096


def message_link(guild_id, item) -> str | None:
    if guild_id and item.get("message_id") and item.get("channel_id"):
        return f"https://discord.com/channels/{guild_id}/{item['channel_id']}/{item['message_id']}"
    return None


def linked(title: str, url: str | None) -> str:
    title = title.replace("[", "(").replace("]", ")")
    return f"[{title}]({url})" if url else title


def build_embed(requests: list[dict] | None, releases: list[dict] | None, guild_id=None) -> dict:
    """requests / releases: None when that module is off or could not be read."""
    blocks = []
    if requests is not None:
        lines = ["**📥 Demandes Seerr**"]
        for item in requests:
            url = message_link(guild_id, item) or item.get("url")
            lines.append(f"• **{linked(item['title'], url)}**")
            lines.extend(f"  {line}" for line in item["lines"])
        if not requests:
            lines.append("Rien à télécharger ✅")
        blocks.append("\n".join(lines))
    if releases is not None:
        lines = ["**📅 Sorties absentes de Jellyfin**"]
        for item in releases:
            icon = "⚠️" if item["status"] == "missing" else "⏳"
            day = date.fromisoformat(item["date"]).strftime("%d/%m")
            what = linked(item["title"], message_link(guild_id, item))
            lines.append(f"{icon} **{what}** · {item['short']} (sortie le {day})")
        if not releases:
            lines.append("Tout est sur Jellyfin ✅")
        blocks.append("\n".join(lines))

    text = "\n\n".join(blocks) or "Aucun module de suivi n'est activé."
    if len(text) > LIMIT:
        text = text[:LIMIT].rsplit("\n", 1)[0] + "\n…"
    count = len(requests or []) + len(releases or [])
    return {
        "title": "📋 À télécharger",
        "description": text,
        "color": 0xE5A65A if count else 0x4CBB7F,
        "footer": {"text": "⚠️ absent depuis plus de 2 jours · ⏳ sorti, pas encore ajouté"},
    }
