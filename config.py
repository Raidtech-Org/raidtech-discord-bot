import os
from dataclasses import dataclass
from pathlib import Path


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Variable obligatoire absente : {name}")
    return value


def optional(name: str) -> str | None:
    value = os.getenv(name, "").strip()
    return value or None


def positive_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        raise RuntimeError(f"{name} doit être un nombre entier")

    if value <= 0:
        raise RuntimeError(f"{name} doit être supérieur à zéro")

    return value


@dataclass(frozen=True)
class KumaConfig:
    channel_id: int
    statuspage_url: str | None
    api_url: str | None
    api_key: str | None
    button_url: str | None
    refresh_interval: int
    data_dir: Path


@dataclass(frozen=True)
class RoadmapConfig:
    channel_id: int
    api_url: str
    base_url: str
    poll_seconds: int
    db_path: Path


def optional_int(name: str) -> int | None:
    value = optional(name)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        raise RuntimeError(f"{name} doit être un nombre entier")


def flag(name: str, default: bool) -> bool:
    value = optional(name)
    if value is None:
        return default
    return value.lower() in ("1", "true", "yes", "oui", "on")


@dataclass(frozen=True)
class IdentityConfig:
    """Discord ↔ Jellyfin ↔ Seerr account directory.

    Verified links come from the same chain as Raidtech RPC and JellyfinSecurity:
    Discord ID → Authentik Discord source → Authentik uid → TwoFactorAuth SsoLinks → Jellyfin user.
    The Discord ID typed in Seerr is used as an unverified fallback, for mentions only.
    """
    data_dir: Path
    refresh_seconds: int
    authentik_url: str | None
    authentik_token: str | None
    authentik_source: str
    twofactor_dir: Path | None
    oidc_provider_id: str
    seerr_url: str | None
    seerr_api_key: str | None
    sync_seerr: bool
    link_url: str | None

    @property
    def verified_enabled(self) -> bool:
        return bool(self.authentik_url and self.authentik_token and self.twofactor_dir)

    @property
    def seerr_enabled(self) -> bool:
        return bool(self.seerr_url and self.seerr_api_key)

    @classmethod
    def from_env(cls):
        twofactor = optional("TWOFACTOR_USERS_DIR")
        config = cls(
            data_dir=Path(os.getenv("IDENTITY_DATA_DIR", "/app/data/identity")),
            refresh_seconds=positive_int("IDENTITY_REFRESH_SECONDS", 600),
            authentik_url=(optional("AUTHENTIK_URL") or "").rstrip("/") or None,
            authentik_token=optional("AUTHENTIK_TOKEN"),
            authentik_source=os.getenv("AUTHENTIK_DISCORD_SOURCE", "discord"),
            twofactor_dir=Path(twofactor) if twofactor else None,
            oidc_provider_id=os.getenv("JELLYFIN_OIDC_PROVIDER_ID", "connect-with-discord"),
            seerr_url=(optional("SEERR_URL") or "").rstrip("/") or None,
            seerr_api_key=optional("SEERR_API_KEY"),
            sync_seerr=flag("IDENTITY_SYNC_SEERR", True),
            link_url=optional("DISCORD_LINK_URL"),
        )
        return config if (config.verified_enabled or config.seerr_enabled) else None


@dataclass(frozen=True)
class MediaReleasesConfig:
    channel_id: int
    api_url: str
    api_token: str
    poll_seconds: int
    lookback_days: int
    db_path: Path
    role_id: int | None = None

    @classmethod
    def from_env(cls):
        channel_id = optional_int("MEDIA_RELEASES_CHANNEL_ID")
        api_url = optional("CALENDAR_API_URL")
        api_token = optional("CALENDAR_API_TOKEN")
        if not (channel_id and api_url and api_token):
            return None
        return cls(
            channel_id=channel_id,
            api_url=api_url,
            api_token=api_token,
            poll_seconds=positive_int("MEDIA_RELEASES_POLL_SECONDS", 300),
            lookback_days=positive_int("MEDIA_RELEASES_LOOKBACK_DAYS", 2),
            db_path=Path(os.getenv(
                "MEDIA_RELEASES_DB_PATH", "/app/data/media_releases/releases.db")),
            role_id=optional_int("MEDIA_RELEASES_ROLE_ID"),
        )


@dataclass(frozen=True)
class JellyfinLibraryConfig:
    """Announces what arrives in Jellyfin, grouped per series."""
    channel_id: int
    jellyfin_url: str
    jellyfin_api_key: str
    jellyfin_public_url: str
    seerr_url: str | None
    seerr_api_key: str | None
    seerr_public_url: str | None
    anime_libraries: tuple[str, ...]
    poll_seconds: int
    quiet_minutes: int
    merge_hours: int
    merge_recent: int
    watching_days: int
    db_path: Path

    @classmethod
    def from_env(cls):
        channel_id = optional_int("JELLYFIN_LIBRARY_CHANNEL_ID")
        url = (optional("JELLYFIN_URL") or "").rstrip("/")
        api_key = optional("JELLYFIN_API_KEY")
        if not (channel_id and url and api_key):
            return None
        seerr_url = (optional("SEERR_URL") or "").rstrip("/") or None
        return cls(
            channel_id=channel_id,
            jellyfin_url=url,
            jellyfin_api_key=api_key,
            jellyfin_public_url=(optional("JELLYFIN_PUBLIC_URL") or url).rstrip("/"),
            seerr_url=seerr_url,
            seerr_api_key=optional("SEERR_API_KEY"),
            seerr_public_url=(optional("SEERR_PUBLIC_URL") or seerr_url or "").rstrip("/") or None,
            anime_libraries=tuple(
                name.strip().lower()
                for name in os.getenv("JELLYFIN_ANIME_LIBRARIES", "anime").split(",") if name.strip()),
            poll_seconds=positive_int("JELLYFIN_LIBRARY_POLL_SECONDS", 60),
            quiet_minutes=positive_int("JELLYFIN_LIBRARY_QUIET_MINUTES", 2),
            merge_hours=positive_int("JELLYFIN_LIBRARY_MERGE_HOURS", 6),
            merge_recent=positive_int("JELLYFIN_LIBRARY_MERGE_RECENT", 3),
            watching_days=positive_int("WATCHING_DAYS", 60),
            db_path=Path(os.getenv(
                "JELLYFIN_LIBRARY_DB_PATH", "/app/data/jellyfin_library/library.db")),
        )


@dataclass(frozen=True)
class SeerrRequestsConfig:
    """One message per Seerr request, with what to download, edited as it lands in Jellyfin."""
    channel_id: int
    seerr_url: str
    seerr_api_key: str
    seerr_public_url: str
    jellyfin_url: str
    jellyfin_api_key: str
    jellyfin_public_url: str
    role_id: int | None
    poll_seconds: int
    refresh_minutes: int
    track_days: int
    db_path: Path

    @classmethod
    def from_env(cls):
        channel_id = optional_int("SEERR_REQUESTS_CHANNEL_ID")
        seerr_url = (optional("SEERR_URL") or "").rstrip("/")
        seerr_key = optional("SEERR_API_KEY")
        jellyfin_url = (optional("JELLYFIN_URL") or "").rstrip("/")
        jellyfin_key = optional("JELLYFIN_API_KEY")
        if not (channel_id and seerr_url and seerr_key and jellyfin_url and jellyfin_key):
            return None
        return cls(
            channel_id=channel_id,
            seerr_url=seerr_url,
            seerr_api_key=seerr_key,
            seerr_public_url=(optional("SEERR_PUBLIC_URL") or seerr_url).rstrip("/"),
            jellyfin_url=jellyfin_url,
            jellyfin_api_key=jellyfin_key,
            jellyfin_public_url=(optional("JELLYFIN_PUBLIC_URL") or jellyfin_url).rstrip("/"),
            role_id=optional_int("SEERR_REQUESTS_ROLE_ID") or optional_int("MEDIA_RELEASES_ROLE_ID"),
            poll_seconds=positive_int("SEERR_REQUESTS_POLL_SECONDS", 120),
            refresh_minutes=positive_int("SEERR_REQUESTS_REFRESH_MINUTES", 10),
            track_days=positive_int("SEERR_REQUESTS_TRACK_DAYS", 60),
            db_path=Path(os.getenv("SEERR_REQUESTS_DB_PATH", "/app/data/seerr_requests/requests.db")),
        )


@dataclass(frozen=True)
class Settings:
    discord_token: str
    timezone: str
    kuma: KumaConfig
    roadmap: RoadmapConfig
    guild_id: int | None = None
    identity: IdentityConfig | None = None
    media_releases: MediaReleasesConfig | None = None
    jellyfin_library: JellyfinLibraryConfig | None = None
    seerr_requests: SeerrRequestsConfig | None = None

    @classmethod
    def from_env(cls):
        statuspage_url = optional("KUMA_STATUSPAGE_URL")
        api_url = optional("KUMA_API_URL")
        api_key = optional("KUMA_API_KEY")

        if not statuspage_url and not (api_url and api_key):
            raise RuntimeError(
                "Configure KUMA_STATUSPAGE_URL ou les deux variables "
                "KUMA_API_URL et KUMA_API_KEY."
            )

        return cls(
            discord_token=required("DISCORD_BOT_TOKEN"),
            timezone=os.getenv("TZ", "Europe/Paris"),
            guild_id=optional_int("DISCORD_GUILD_ID"),
            identity=IdentityConfig.from_env(),
            media_releases=MediaReleasesConfig.from_env(),
            jellyfin_library=JellyfinLibraryConfig.from_env(),
            seerr_requests=SeerrRequestsConfig.from_env(),

            kuma=KumaConfig(
                channel_id=positive_int(
                    "KUMA_DISCORD_CHANNEL_ID", 1450114777639682265
                ),
                statuspage_url=statuspage_url,
                api_url=api_url,
                api_key=api_key,
                button_url=optional("KUMA_BUTTON_URL"),
                refresh_interval=positive_int(
                    "KUMA_REFRESH_INTERVAL", 30
                ),
                data_dir=Path(
                    os.getenv(
                        "KUMA_DATA_DIR", "/app/data/uptime_kuma"
                    )
                ),
            ),

            roadmap=RoadmapConfig(
                channel_id=positive_int(
                    "ROADMAP_DISCORD_CHANNEL_ID", 1570162166542246040
                ),
                api_url=required("ROADMAP_API_URL"),
                base_url=required("ROADMAP_BASE_URL").rstrip("/"),
                poll_seconds=positive_int(
                    "ROADMAP_POLL_SECONDS", 300
                ),
                db_path=Path(
                    os.getenv(
                        "ROADMAP_DB_PATH",
                        "/app/data/roadmap/notifier.db"
                    )
                ),
            ),
        )
