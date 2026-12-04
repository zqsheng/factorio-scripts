import os

import pika


QUEUE = "demo.tasks"


def main() -> None:
    host = os.getenv("RABBITMQ_HOST", "localhost")
    port = int(os.getenv("RABBITMQ_PORT", "5672"))
    username = os.getenv("RABBITMQ_USER", "demo")
    password = os.getenv("RABBITMQ_PASSWORD", "demo-local-only")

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
        channel.basic_qos(prefetch_count=1)

        def handle_message(ch, method, properties, body: bytes) -> None:
            message = body.decode("utf-8")
            print(f"Received: {message}")
            ch.basic_ack(delivery_tag=method.delivery_tag)

        channel.basic_consume(
            queue=QUEUE,
            on_message_callback=handle_message,
            auto_ack=False,
        )
        print(f"Waiting for messages on {QUEUE}; press Ctrl+C to stop.")
        channel.start_consuming()


if __name__ == "__main__":
    main()
