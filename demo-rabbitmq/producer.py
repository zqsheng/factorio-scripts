import os
import sys

import pika


QUEUE = "demo.tasks"


def main() -> None:
    host = os.getenv("RABBITMQ_HOST", "localhost")
    port = int(os.getenv("RABBITMQ_PORT", "5672"))
    username = os.getenv("RABBITMQ_USER", "demo")
    password = os.getenv("RABBITMQ_PASSWORD", "demo-local-only")
    message = " ".join(sys.argv[1:]) or "Hello from RabbitMQ"

    credentials = pika.PlainCredentials(username, password)
    parameters = pika.ConnectionParameters(
        host=host,
        port=port,
        credentials=credentials,
        heartbeat=60,
        blocked_connection_timeout=30,
    )

    with pika.BlockingConnection(parameters) as connection:
        channel = connection.channel()
        channel.queue_declare(queue=QUEUE, durable=True)
        channel.confirm_delivery()
        channel.basic_publish(
            exchange="",
            routing_key=QUEUE,
            body=message.encode("utf-8"),
            properties=pika.BasicProperties(delivery_mode=2),
            mandatory=True,
        )
        print(f"Published: {message}")


if __name__ == "__main__":
    main()
