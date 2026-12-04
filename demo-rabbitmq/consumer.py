import argparse
import os
import sqlite3

import pika

from rabbitmq_demo import QUEUE_SPECS, connect


def initialize_state(db: sqlite3.Connection) -> None:
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS processed_messages (
            queue_name TEXT NOT NULL,
            message_id TEXT NOT NULL,
            body TEXT NOT NULL,
            PRIMARY KEY (queue_name, message_id)
        )
        """
    )
    db.commit()


def record_message(
    db: sqlite3.Connection,
    queue_name: str,
    message_id: str,
    message: str,
) -> bool:
    with db:
        cursor = db.execute(
            """
            INSERT OR IGNORE INTO processed_messages
                (queue_name, message_id, body)
            VALUES (?, ?, ?)
            """,
            (queue_name, message_id, message),
        )
        is_new = cursor.rowcount == 1
        if not is_new:
            previous = db.execute(
                """
                SELECT body
                FROM processed_messages
                WHERE queue_name = ? AND message_id = ?
                """,
                (queue_name, message_id),
            ).fetchone()
            if previous is None or previous[0] != message:
                raise ValueError(
                    f"message_id {message_id!r} was already used "
                    "for a different payload"
                )
    return is_new


def main() -> None:
    parser = argparse.ArgumentParser(description="Consume a RabbitMQ demo queue.")
    parser.add_argument("--type", choices=QUEUE_SPECS, default="classic")
    parser.add_argument(
        "--stream-offset",
        choices=("first", "last", "next"),
        help="Stream start position; defaults to first retained message.",
    )
    args = parser.parse_args()
    if args.type != "stream" and args.stream_offset is not None:
        parser.error("--stream-offset is only valid for --type stream")

    state = sqlite3.connect(
        os.getenv("RABBITMQ_DEMO_DB", "consumer_state.sqlite3"),
        timeout=30,
    )
    try:
        initialize_state(state)
        connection, channel, spec = connect(args.type)

        with connection:
            channel.basic_qos(prefetch_count=1)
            consumer_arguments = None
            if args.type == "stream":
                consumer_arguments = {
                    "x-stream-offset": args.stream_offset or "first",
                }

            def handle_message(ch, method, properties, body: bytes) -> None:
                if not properties.message_id:
                    raise ValueError("Reliable consumption requires a message_id")

                message = body.decode("utf-8")
                is_new = record_message(
                    state,
                    spec.name,
                    properties.message_id,
                    message,
                )
                ch.basic_ack(delivery_tag=method.delivery_tag)
                status = "Processed" if is_new else "Duplicate skipped"
                print(f"{status}: {properties.message_id}: {message}")

            channel.basic_consume(
                queue=spec.name,
                on_message_callback=handle_message,
                auto_ack=False,
                arguments=consumer_arguments,
            )
            print(f"Consuming {args.type} queue {spec.name}; press Ctrl+C to stop.")
            channel.start_consuming()
    finally:
        state.close()


if __name__ == "__main__":
    main()
