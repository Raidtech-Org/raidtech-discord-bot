from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import discord
from bs4 import BeautifulSoup, NavigableString, Tag
from discord.ext import commands, tasks
from playwright.async_api import async_playwright


log = logging.getLogger("raidtech.roadmap")


# ============================================================
# HTML FORMATTING
# ============================================================

def render_html(node, base_url):
    if isinstance(node, NavigableString):
        return str(node)

    if not isinstance(node, Tag):
        return ""

    name = node.name.lower()

    if name in ("script", "style", "iframe", "noscript", "img"):
        return ""

    if name == "br":
        return "\n"

    content = "".join(
        render_html(child, base_url)
        for child in node.children
    ).strip()

    if not content:
        return ""

    if name in ("h1", "h2", "h3", "h4"):
        return f"\n**{content}**\n"

    if name in ("strong", "b"):
        return f"**{content}**"

    if name in ("em", "i"):
        return f"*{content}*"

    if name == "li":
        return f"\n• {content}"

    if name in ("ul", "ol"):
        return f"\n{content}\n"

    if name == "a":
        href = node.get("href")

        if href:
            return (
                f"[{content}]"
                f"({urljoin(base_url.rstrip('/') + '/', href)})"
            )

        return content

    if name in ("p", "div", "section"):
        return f"\n{content}\n"

    return content


def clean_content(html, base_url):
    soup = BeautifulSoup(html or "", "html.parser")

    for element in soup([
        "script",
        "style",
        "iframe",
        "noscript",
    ]):
        element.decompose()

    text = "".join(
        render_html(child, base_url)
        for child in soup.contents
    )

    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)

    # Limite Discord
    return text.strip()[:3500]


# ============================================================
# TAGS AND COLORS
# ============================================================

def get_color(event):
    for tag in event.get("tags") or []:
        if isinstance(tag, dict):
            color = str(
                tag.get("color") or ""
            ).lstrip("#")

            if re.fullmatch(r"[0-9a-fA-F]{6}", color):
                return int(color, 16)

    return 0x5865F2


def format_tags(event):
    tags = []

    for tag in event.get("tags") or []:
        if not isinstance(tag, dict):
            continue

        name = tag.get("name")
        color = str(
            tag.get("color") or ""
        ).lstrip("#")

        if not name:
            continue

        emoji = "🏷️"

        if re.fullmatch(r"[0-9a-fA-F]{6}", color):
            r, g, b = (
                int(color[i:i + 2], 16)
                for i in (0, 2, 4)
            )

            if b > r * 1.4 and b > g * 1.2:
                emoji = "🔵"
            elif g > r * 1.3 and g > b * 1.3:
                emoji = "🟢"
            elif r > g * 1.4 and r > b * 1.4:
                emoji = "🔴"
            elif r > 150 and b > 150:
                emoji = "🟣"

        tags.append(f"{emoji} **{name}**")

    return "  ".join(tags) or "Aucune catégorie"


# ============================================================
# DATABASE
# ============================================================

def database(db_path: Path):
    db_path.parent.mkdir(parents=True, exist_ok=True)

    db = sqlite3.connect(
        str(db_path),
        timeout=30,
    )

    db.execute("""
        CREATE TABLE IF NOT EXISTS events (
            event_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            updated_at TEXT
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)

    db.commit()
    return db


def fingerprint(event):
    relevant = {
        "title": event.get("title"),
        "slug": event.get("slug"),
        "status": event.get("status"),
        "date": event.get("date"),
        "content": event.get("content"),
        "tags": event.get("tags") or [],
        "media": event.get("media") or [],
    }

    raw = json.dumps(
        relevant,
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )

    return hashlib.sha256(
        raw.encode()
    ).hexdigest()


def save_event(db, event, digest):
    db.execute("""
        INSERT INTO events (
            event_id,
            status,
            fingerprint,
            updated_at
        )
        VALUES (?, ?, ?, ?)

        ON CONFLICT(event_id) DO UPDATE SET
            status = excluded.status,
            fingerprint = excluded.fingerprint,
            updated_at = excluded.updated_at
    """, (
        str(event["id"]),
        str(event.get("status") or ""),
        digest,
        event.get("updated_at"),
    ))

    db.commit()


# ============================================================
# ROADMAP COG
# ============================================================

class RoadmapCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.settings = bot.settings.roadmap
        self.db = None

    async def cog_load(self):
        self.db = database(self.settings.db_path)

        self.poll_loop.change_interval(
            seconds=self.settings.poll_seconds
        )

        self.poll_loop.start()

        log.info(
            "Module Roadmap chargé. Intervalle : %s secondes.",
            self.settings.poll_seconds,
        )

    def cog_unload(self):
        self.poll_loop.cancel()

        if self.db is not None:
            self.db.close()
            self.db = None

        log.info("Module Roadmap arrêté.")

    # --------------------------------------------------------
    # API
    # --------------------------------------------------------

    async def fetch_events(self):
        async with self.bot.http_session.get(
            self.settings.api_url,
            timeout=30,
        ) as response:
            response.raise_for_status()
            events = await response.json()

        if not isinstance(events, list):
            raise ValueError("Réponse API Roadmap invalide")

        return events

    def event_url(self, event):
        slug = event.get("slug")

        if not slug:
            raise ValueError("La release ne possède pas de slug")

        return f"{self.settings.base_url}/{slug}"

    # --------------------------------------------------------
    # PLAYWRIGHT SCREENSHOT
    # --------------------------------------------------------

    async def capture_release(self, url):
        browser = None

        try:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(
                    headless=True,
                    args=[
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                    ],
                )

                page = await browser.new_page(
                    viewport={
                        "width": 1440,
                        "height": 1200,
                    },
                    device_scale_factor=1,
                )

                await page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=60000,
                )

                await page.evaluate("""
                    async () => {
                        await document.fonts.ready;

                        const images = Array.from(
                            document.images
                        );

                        await Promise.all(
                            images.map(img => {
                                if (img.complete) {
                                    return Promise.resolve();
                                }

                                return new Promise(resolve => {
                                    img.addEventListener(
                                        'load',
                                        resolve,
                                        { once: true }
                                    );

                                    img.addEventListener(
                                        'error',
                                        resolve,
                                        { once: true }
                                    );

                                    setTimeout(resolve, 12000);
                                });
                            })
                        );
                    }
                """)

                await page.add_style_tag(content="""
                    *,
                    *::before,
                    *::after {
                        animation: none !important;
                        transition: none !important;
                        caret-color: transparent !important;
                    }
                """)

                await page.wait_for_timeout(1200)

                screenshot = await page.screenshot(
                    type="jpeg",
                    quality=82,
                    full_page=True,
                    animations="disabled",
                )

                log.info(
                    "Screenshot capturé : %s (%s octets)",
                    url,
                    len(screenshot),
                )

                return screenshot

        except Exception:
            log.exception(
                "Échec de la capture : %s",
                url,
            )
            return None

        finally:
            if browser is not None:
                await browser.close()

    # --------------------------------------------------------
    # DISCORD EMBED
    # --------------------------------------------------------

    def make_embed(self, event, action, has_image):
        is_new = action == "new"

        title = str(
            event.get("title") or "Nouvelle release"
        )[:250]

        description = clean_content(
            event.get("content"),
            self.settings.base_url,
        )

        status = str(
            event.get("status") or "Released"
        )

        date = str(
            event.get("date") or "Non renseignée"
        )

        embed = discord.Embed(
            title=title,
            url=self.event_url(event),
            description=(
                description
                or "*Aucune description disponible.*"
            ),
            color=get_color(event),
        )

        embed.set_author(
            name="RAIDTECH  /  ROADMAP"
        )

        embed.add_field(
            name="CATÉGORIES",
            value=format_tags(event)[:1024],
            inline=False,
        )

        embed.add_field(
            name="STATUT",
            value=f"🟢 {status}",
            inline=True,
        )

        embed.add_field(
            name="PUBLICATION",
            value=f"📅 {date}",
            inline=True,
        )

        embed.set_footer(
            text=(
                "RAIDTECH • NOUVELLE RELEASE"
                if is_new
                else "RAIDTECH • RELEASE MISE À JOUR"
            )
        )

        if has_image:
            embed.set_image(
                url="attachment://raidtech-release.jpg"
            )

        updated_at = event.get("updated_at")

        if updated_at:
            try:
                timestamp = datetime.fromisoformat(
                    str(updated_at).replace("Z", "+00:00")
                )
                embed.timestamp = timestamp
            except ValueError:
                log.warning(
                    "Date de mise à jour invalide : %s",
                    updated_at,
                )

        return embed

    # --------------------------------------------------------
    # DISCORD DELIVERY
    # --------------------------------------------------------

    async def resolve_channel(self):
        channel = self.bot.get_channel(
            self.settings.channel_id
        )

        if channel is None:
            channel = await self.bot.fetch_channel(
                self.settings.channel_id
            )

        if not isinstance(channel, discord.TextChannel):
            raise RuntimeError(
                "ROADMAP_DISCORD_CHANNEL_ID doit désigner "
                "un salon textuel."
            )

        return channel

    async def send_discord(self, event, action):
        url = self.event_url(event)

        screenshot = await self.capture_release(url)

        embed = self.make_embed(
            event,
            action,
            screenshot is not None,
        )

        for attempt in range(4):
            try:
                channel = await self.resolve_channel()

                if screenshot is not None:
                    file = discord.File(
                        io.BytesIO(screenshot),
                        filename="raidtech-release.jpg",
                    )

                    await channel.send(
                        embed=embed,
                        file=file,
                    )
                else:
                    await channel.send(embed=embed)

                log.info(
                    "Notification envoyée : %s (%s)",
                    event.get("title"),
                    action,
                )

                return True

            except discord.HTTPException as exc:
                log.warning(
                    "Échec Discord (tentative %s/4, HTTP %s) : %s",
                    attempt + 1,
                    exc.status,
                    exc,
                )

            except Exception:
                log.exception(
                    "Erreur pendant l'envoi de la notification"
                )

            if attempt < 3:
                await asyncio.sleep(3 * (attempt + 1))

        return False

    # --------------------------------------------------------
    # EVENT PROCESSING
    # --------------------------------------------------------

    async def process_events(self, events):
        db = self.db

        if db is None:
            return

        initialized = db.execute("""
            SELECT value
            FROM metadata
            WHERE key = 'initialized'
        """).fetchone()

        # Première synchronisation : aucun message envoyé.
        if not initialized:
            for event in events:
                if "id" in event:
                    save_event(
                        db,
                        event,
                        fingerprint(event),
                    )

            db.execute("""
                INSERT INTO metadata (key, value)
                VALUES ('initialized', '1')
            """)

            db.commit()

            log.info(
                "Synchronisation initiale terminée : "
                "%s événements enregistrés silencieusement.",
                len(events),
            )

            return

        new_count = 0
        update_count = 0
        ignored_count = 0
        error_count = 0

        for event in events:
            if "id" not in event:
                ignored_count += 1
                continue

            event_id = str(event["id"])

            status = str(
                event.get("status") or ""
            )

            digest = fingerprint(event)

            previous = db.execute("""
                SELECT status, fingerprint
                FROM events
                WHERE event_id = ?
            """, (event_id,)).fetchone()

            # Seules les releases sont surveillées.
            if status.casefold() != "released":
                save_event(db, event, digest)
                ignored_count += 1
                continue

            action = None

            if previous is None:
                action = "new"

            elif previous[0].casefold() != "released":
                action = "new"

            elif previous[1] != digest:
                action = "update"

            if action is None:
                save_event(db, event, digest)
                ignored_count += 1
                continue

            # La base est modifiée uniquement après un envoi réussi.
            if await self.send_discord(event, action):
                save_event(db, event, digest)

                if action == "new":
                    new_count += 1
                else:
                    update_count += 1

            else:
                # Ancienne empreinte conservée pour retenter l'envoi.
                error_count += 1

        log.info(
            "Synchronisation Roadmap : %s nouvelles, "
            "%s mises à jour, %s ignorées, %s erreurs",
            new_count,
            update_count,
            ignored_count,
            error_count,
        )

    # --------------------------------------------------------
    # POLLING LOOP
    # --------------------------------------------------------

    @tasks.loop(seconds=300)
    async def poll_loop(self):
        try:
            events = await self.fetch_events()
            await self.process_events(events)

        except Exception:
            log.exception(
                "Échec de la synchronisation Roadmap. "
                "État précédent conservé."
            )

    @poll_loop.before_loop
    async def before_poll_loop(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(RoadmapCog(bot))
