import os
from dataclasses import dataclass

import pika


@dataclass(frozen=True)
class QueueSpec:
    name: str
    arguments: dict[str, object]


QUEUE_SPECS = {
    "classic": QueueSpec("demo.tasks", {"x-queue-type": "classic"}),
    "quorum": QueueSpec(
        "demo.tasks.quorum",
        {
            "x-queue-type": "quorum",
            "x-quorum-initial-group-size": 3,
        },
    ),
    "stream": QueueSpec(
        "demo.events.stream",
        {
            "x-queue-type": "stream",
            "x-max-age": "7D",
        },
    ),
}


def connect(queue_type: str):
    spec = QUEUE_SPECS[queue_type]
    credentials = pika.PlainCredentials(
        os.getenv("RABBITMQ_USER", "demo"),
        os.getenv("RABBITMQ_PASSWORD", "demo-local-only"),
    )
    connection = pika.BlockingConnection(
        pika.ConnectionParameters(
            host=os.getenv("RABBITMQ_HOST", "localhost"),
            port=int(os.getenv("RABBITMQ_PORT", "5672")),
            credentials=credentials,
            heartbeat=60,
            blocked_connection_timeout=30,
            connection_attempts=5,
            retry_delay=2,
        )
    )
    channel = connection.channel()
    channel.queue_declare(
        queue=spec.name,
        durable=True,
        arguments=spec.arguments,
    )
    return connection, channel, spec
