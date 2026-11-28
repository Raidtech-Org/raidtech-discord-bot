
import asyncio
import logging
import tempfile
from pathlib import Path
from types import SimpleNamespace

from modules.roadmap import RoadmapCog, database


logging.basicConfig(level=logging.INFO)


class FakeBot:
    def __init__(self, db_path):
        self.settings = SimpleNamespace(
            roadmap=SimpleNamespace(
                db_path=Path(db_path),
                poll_seconds=300,
            )
        )


class FakeRoadmapCog(RoadmapCog):
    def __init__(self, bot):
        super().__init__(bot)
        self.notifications = []
        self.fail_next = False

    async def send_discord(self, event, action):
        if self.fail_next:
            self.fail_next = False
            print("  [SIMULATION] Échec d'envoi Discord")
            return False

        self.notifications.append((event["id"], action))
        print(f"  [SIMULATION] Notification {action} : {event['title']}")
        return True


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print("  [OK]", message)


async def main():
    with tempfile.TemporaryDirectory() as temp:
        db_path = Path(temp) / "notifier-test.db"

        cog = FakeRoadmapCog(FakeBot(db_path))
        cog.db = database(db_path)

        event = {
            "id": "test-001",
            "title": "Raidtech Test",
            "slug": "raidtech-test",
            "status": "Released",
            "date": "2026-11-28",
            "content": "Version initiale",
            "tags": ["Test"],
            "media": [],
        }

        print("\n=== TEST 1 : PREMIÈRE SYNCHRONISATION ===")
        await cog.process_events([])
        check(len(cog.notifications) == 0,
              "Aucune notification lors de la première synchronisation")

        initialized = cog.db.execute(
            "SELECT value FROM metadata WHERE key = 'initialized'"
        ).fetchone()
        check(initialized == ("1",), "Base initialisée")

        print("\n=== TEST 2 : NOUVELLE RELEASE ===")
        await cog.process_events([event])
        check(len(cog.notifications) == 1,
              "Une notification envoyée")
        check(cog.notifications[-1] == ("test-001", "new"),
              "Action new détectée")

        print("\n=== TEST 3 : AUCUN DOUBLON ===")
        await cog.process_events([event])
        check(len(cog.notifications) == 1,
              "Aucun doublon envoyé")

        print("\n=== TEST 4 : MODIFICATION ===")
        updated = dict(event)
        updated["content"] = "Version mise à jour"
        await cog.process_events([updated])
        check(len(cog.notifications) == 2,
              "Une notification de mise à jour envoyée")
        check(cog.notifications[-1] == ("test-001", "update"),
              "Action update détectée")

        print("\n=== TEST 5 : ÉVÉNEMENT NON PUBLIÉ ===")
        draft = dict(event)
        draft["id"] = "test-002"
        draft["status"] = "Feedback Status"
        await cog.process_events([draft])
        check(len(cog.notifications) == 2,
              "Aucune notification pour un événement non publié")

        print("\n=== TEST 6 : PASSAGE À RELEASED ===")
        released = dict(draft)
        released["status"] = "Released"
        await cog.process_events([released])
        check(len(cog.notifications) == 3,
              "Notification envoyée lors du passage à Released")
        check(cog.notifications[-1] == ("test-002", "new"),
              "Action new détectée")

        print("\n=== TEST 7 : ÉCHEC D'ENVOI ET NOUVELLE TENTATIVE ===")
        failed_event = {
            "id": "test-003",
            "title": "Notification à retenter",
            "slug": "notification-retry",
            "status": "Released",
            "date": "2026-11-28",
            "content": "Test de nouvelle tentative",
            "tags": [],
            "media": [],
        }

        cog.fail_next = True
        await cog.process_events([failed_event])

        saved = cog.db.execute(
            "SELECT event_id FROM events WHERE event_id = 'test-003'"
        ).fetchone()
        check(saved is None,
              "Événement non enregistré après échec d'envoi")

        await cog.process_events([failed_event])
        check(len(cog.notifications) == 4,
              "Nouvelle tentative réussie")
        check(cog.notifications[-1] == ("test-003", "new"),
              "Notification finalement envoyée")

        print("\n=== RÉSULTAT FINAL ===")
        print("Toutes les vérifications sont terminées.")

        cog.db.close()


if __name__ == "__main__":
    asyncio.run(main())
