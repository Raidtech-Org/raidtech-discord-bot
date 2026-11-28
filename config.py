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


@dataclass(frozen=True)
class Settings:
    discord_token: str
    timezone: str
    kuma: KumaConfig
    roadmap: RoadmapConfig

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
