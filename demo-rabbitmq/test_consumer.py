import sqlite3
import tempfile
import unittest
from pathlib import Path

from consumer import initialize_state, record_message


class ConsumerIdempotencyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        db_path = Path(self.temp_dir.name) / "consumer.sqlite3"
        self.db = sqlite3.connect(db_path)
        self.addCleanup(self.db.close)
        initialize_state(self.db)

    def test_redelivery_with_same_id_and_payload_is_skipped(self) -> None:
        self.assertTrue(record_message(self.db, "demo.tasks", "msg-1", "payload"))
        self.assertFalse(record_message(self.db, "demo.tasks", "msg-1", "payload"))

    def test_reusing_id_for_different_payload_fails(self) -> None:
        record_message(self.db, "demo.tasks", "msg-1", "payload")

        with self.assertRaisesRegex(ValueError, "different payload"):
            record_message(self.db, "demo.tasks", "msg-1", "changed")

    def test_idempotency_is_scoped_to_queue(self) -> None:
        self.assertTrue(record_message(self.db, "demo.tasks", "msg-1", "payload"))
        self.assertTrue(
            record_message(self.db, "demo.tasks.quorum", "msg-1", "payload")
        )


if __name__ == "__main__":
    unittest.main()
