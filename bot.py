import asyncio
import logging

from dotenv import load_dotenv

from config import Settings
from core.bot import RaidtechBot


def main():
    load_dotenv()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
    )

    settings = Settings.from_env()
    bot = RaidtechBot(settings)

    try:
        asyncio.run(bot.start(settings.discord_token))
    except KeyboardInterrupt:
        logging.info("Arrêt demandé.")


if __name__ == "__main__":
    main()
