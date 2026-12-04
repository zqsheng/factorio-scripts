import argparse
import json
import os
import sqlite3
import uuid
from typing import Optional

import pika

from rabbitmq_demo import QUEUE_SPECS, connect


def open_database() -> sqlite3.Connection:
    db = sqlite3.connect(
        os.getenv("RABBITMQ_OUTBOX_DB", "outbox.sqlite3"),
        timeout=30,
    )
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA journal_mode = WAL")
    db.execute("PRAGMA synchronous = FULL")
    return db


def initialize_database(db: sqlite3.Connection) -> None:
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS business_records (
            record_id TEXT PRIMARY KEY,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS outbox_events (
            message_id TEXT PRIMARY KEY,
            record_id TEXT NOT NULL REFERENCES business_records(record_id),
            queue_type TEXT NOT NULL,
            queue_name TEXT NOT NULL,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            sent_at TEXT
        );

        CREATE INDEX IF NOT EXISTS outbox_events_pending
            ON outbox_events(created_at, message_id)
            WHERE sent_at IS NULL;
        """
    )
    db.commit()


def enqueue(
    db: sqlite3.Connection,
    queue_type: str,
    record_id: str,
    body: str,
    message_id: Optional[str] = None,
) -> str:
    spec = QUEUE_SPECS[queue_type]
    message_id = message_id or str(uuid.uuid4())
    event_body = json.dumps(
        {"record_id": record_id, "body": body},
        ensure_ascii=False,
    )
    with db:
        db.execute(
            "INSERT INTO business_records (record_id, body) VALUES (?, ?)",
            (record_id, body),
        )
        db.execute(
            """
            INSERT INTO outbox_events
                (message_id, record_id, queue_type, queue_name, body)
            VALUES (?, ?, ?, ?, ?)
            """,
            (message_id, record_id, queue_type, spec.name, event_body),
        )
    return message_id


def dispatch_pending(db: sqlite3.Connection, limit: int) -> int:
    events = db.execute(
        """
        SELECT message_id, queue_type, queue_name, body
        FROM outbox_events
        WHERE sent_at IS NULL
        ORDER BY created_at, rowid
        LIMIT ?
        """,
        (limit,),
    ).fetchall()

    dispatched = 0
    for message_id, queue_type, queue_name, body in events:
        connection, channel, spec = connect(queue_type)
        if queue_name != spec.name:
            connection.close()
            raise ValueError(
                f"Outbox queue mismatch for {message_id}: {queue_name}"
            )

        with connection:
            channel.confirm_delivery()
            channel.basic_publish(
                exchange="",
                routing_key=queue_name,
                body=body.encode("utf-8"),
                properties=pika.BasicProperties(
                    delivery_mode=2,
                    message_id=message_id,
                    content_type="application/json",
                ),
                mandatory=True,
            )

        with db:
            db.execute(
                """
                UPDATE outbox_events
                SET sent_at = CURRENT_TIMESTAMP
                WHERE message_id = ? AND sent_at IS NULL
                """,
                (message_id,),
            )
        dispatched += 1
        print(f"Confirmed and marked sent: {message_id} -> {queue_name}")

    if not events:
        print("No pending outbox events.")
    return dispatched


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Demonstrate the transactional outbox pattern."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    enqueue_parser = commands.add_parser(
        "enqueue",
        help="Atomically store a business record and an outbox event.",
    )
    enqueue_parser.add_argument("--type", choices=QUEUE_SPECS, default="classic")
    enqueue_parser.add_argument("record_id")
    enqueue_parser.add_argument("body", nargs="+")

    dispatch_parser = commands.add_parser(
        "dispatch",
        help="Publish pending outbox events with publisher confirms.",
    )
    dispatch_parser.add_argument("--limit", type=int, default=100)

    args = parser.parse_args()
    if args.command == "dispatch" and args.limit < 1:
        parser.error("--limit must be positive")

    db = open_database()
    try:
        initialize_database(db)
        if args.command == "enqueue":
            body = " ".join(args.body)
            message_id = enqueue(db, args.type, args.record_id, body)
            print(f"Stored record and outbox event: message_id={message_id}")
        else:
            dispatch_pending(db, args.limit)
    finally:
        db.close()


if __name__ == "__main__":
    main()
