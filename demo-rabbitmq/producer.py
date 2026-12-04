import argparse
import uuid

import pika

from rabbitmq_demo import QUEUE_SPECS, connect


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish a RabbitMQ demo message.")
    parser.add_argument("--type", choices=QUEUE_SPECS, default="classic")
    parser.add_argument(
        "--message-id",
        help="Stable ID to reuse when retrying an uncertain publish.",
    )
    parser.add_argument("message", nargs="*")
    args = parser.parse_args()

    spec = QUEUE_SPECS[args.type]
    message = " ".join(args.message) or "Hello from RabbitMQ"
    message_id = args.message_id or str(uuid.uuid4())
    connection, channel, _ = connect(args.type)
    with connection:
        channel.confirm_delivery()
        channel.basic_publish(
            exchange="",
            routing_key=spec.name,
            body=message.encode("utf-8"),
            properties=pika.BasicProperties(
                delivery_mode=2,
                message_id=message_id,
                content_type="text/plain",
            ),
            mandatory=True,
        )
    print(f"Confirmed {args.type} publish: message_id={message_id}")


if __name__ == "__main__":
    main()
