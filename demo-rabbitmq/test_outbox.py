import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from outbox_demo import dispatch_pending, enqueue, initialize_database
from rabbitmq_demo import QUEUE_SPECS


class FakeConnection:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class FakeChannel:
    def __init__(self, fail_publish: bool = False) -> None:
        self.confirmed = False
        self.fail_publish = fail_publish

    def confirm_delivery(self) -> None:
        self.confirmed = True

    def basic_publish(self, **kwargs) -> None:
        if not self.confirmed:
            raise AssertionError("publisher confirms must be enabled first")
        if self.fail_publish:
            raise RuntimeError("publish was not confirmed")


class TransactionalOutboxTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        db_path = Path(self.temp_dir.name) / "outbox.sqlite3"
        self.db = sqlite3.connect(db_path)
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA foreign_keys = ON")
        initialize_database(self.db)

    def test_enqueue_stores_record_and_event_together(self) -> None:
        message_id = enqueue(
            self.db,
            "quorum",
            "order-1",
            "order created",
            message_id="event-1",
        )

        record = self.db.execute(
            "SELECT body FROM business_records WHERE record_id = ?",
            ("order-1",),
        ).fetchone()
        event = self.db.execute(
            """
            SELECT message_id, queue_name, body, sent_at
            FROM outbox_events
            WHERE record_id = ?
            """,
            ("order-1",),
        ).fetchone()

        self.assertEqual(message_id, "event-1")
        self.assertEqual(record, ("order created",))
        event_id, queue_name, event_body, sent_at = event
        self.assertEqual(event_id, "event-1")
        self.assertEqual(queue_name, "demo.tasks.quorum")
        self.assertIsNone(sent_at)
        self.assertEqual(
            json.loads(event_body),
            {"record_id": "order-1", "body": "order created"},
        )

    def test_outbox_insert_failure_rolls_back_business_record(self) -> None:
        enqueue(
            self.db,
            "classic",
            "order-1",
            "first event",
            message_id="event-1",
        )

        with self.assertRaises(sqlite3.IntegrityError):
            enqueue(
                self.db,
                "quorum",
                "order-2",
                "second event",
                message_id="event-1",
            )

        records = self.db.execute(
            "SELECT record_id FROM business_records ORDER BY record_id"
        ).fetchall()
        events = self.db.execute(
            "SELECT record_id FROM outbox_events ORDER BY record_id"
        ).fetchall()
        self.assertEqual(records, [("order-1",)])
        self.assertEqual(events, [("order-1",)])

    def test_confirmed_publish_marks_event_sent(self) -> None:
        enqueue(self.db, "classic", "order-1", "order created", "event-1")
        channel = FakeChannel()

        with patch(
            "outbox_demo.connect",
            return_value=(FakeConnection(), channel, QUEUE_SPECS["classic"]),
        ):
            self.assertEqual(dispatch_pending(self.db, 10), 1)

        sent_at = self.db.execute(
            "SELECT sent_at FROM outbox_events WHERE message_id = ?",
            ("event-1",),
        ).fetchone()[0]
        self.assertIsNotNone(sent_at)

    def test_failed_publish_leaves_event_pending(self) -> None:
        enqueue(self.db, "classic", "order-1", "order created", "event-1")
        channel = FakeChannel(fail_publish=True)

        with patch(
            "outbox_demo.connect",
            return_value=(FakeConnection(), channel, QUEUE_SPECS["classic"]),
        ):
            with self.assertRaisesRegex(RuntimeError, "not confirmed"):
                dispatch_pending(self.db, 10)

        sent_at = self.db.execute(
            "SELECT sent_at FROM outbox_events WHERE message_id = ?",
            ("event-1",),
        ).fetchone()[0]
        self.assertIsNone(sent_at)


if __name__ == "__main__":
    unittest.main()
