# RabbitMQ Python Demo

A minimal RabbitMQ work queue using Python and Pika. It demonstrates publishing
to a queue and consuming messages with publisher confirms, persistent messages,
manual acknowledgements, and prefetch-based flow control.

## Start RabbitMQ

From this directory:

```sh
docker compose up -d
docker compose ps
```

AMQP is available at `amqp://demo:demo-local-only@localhost:5672/`.
The management UI is at <http://localhost:15672> (`demo` / `demo-local-only`).
Both ports are bound to loopback for local development.

## Run the demo

In one terminal, create an isolated Python environment and start the consumer:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python consumer.py
```

In a second terminal, activate the same environment and publish a message:

```sh
. .venv/bin/activate
python producer.py "process order 123"
```

Stop the consumer with Ctrl+C. Stop RabbitMQ without deleting its data with:

```sh
docker compose down
```

The named volume keeps broker data across container recreation. To reset this
local demo and remove that data, use `docker compose down -v`.

## What the example does

- Uses the default exchange (`exchange=""`) to route directly to `demo.tasks`.
- Declares the queue as durable on both producer and consumer. Queue declaration
  is idempotent only when the existing queue has matching properties.
- Enables publisher confirms so the producer waits for the broker's
  acknowledgement; `mandatory=True` also makes an unroutable publish visible.
- Marks each message persistent (`delivery_mode=2`) so it can survive a broker
  restart when used with a durable queue.
- Uses manual consumer acknowledgement and acknowledges only after the example
  has handled the message.
- Limits each consumer to one unacknowledged message with `prefetch_count=1`.

## Important considerations

- **Acknowledgement is not exactly-once processing.** If a consumer finishes
  work but disconnects before its ack reaches RabbitMQ, the message can be
  redelivered. Make handlers idempotent (or deduplicate) before performing
  non-repeatable side effects. Ack only after durable work succeeds.
- **Unacked work can be retried forever.** A crash or rejected message may be
  redelivered. Production queues should define a deliberate retry policy and a
  dead-letter exchange/queue; avoid immediate requeue loops.
- **Durable does not mean replicated.** A durable queue plus persistent
  messages protects against ordinary broker restarts, but this single-node demo
  is not highly available. Choose an appropriate replicated queue type (such as
  a quorum queue) and failure policy for production.
- **Publisher confirms and consumer acks solve different problems.** Confirms
  report whether the broker accepted a publish; consumer acks report whether a
  delivery was handled. Neither alone provides end-to-end exactly-once
  semantics.
- **Match topology declarations.** Applications that declare the same queue
  with different durability, exclusivity, or arguments get a channel-level
  `PRECONDITION_FAILED` error. Exchanges, queues, and bindings also have
  distinct roles; a routing key only selects a queue through exchange bindings.
- **Plan capacity and flow control.** Set prefetch based on message size,
  processing time, and worker count. Bound queue growth with queue limits and
  monitor ready/unacknowledged messages.
- **Handle connection failures.** This short-lived producer and long-running
  consumer do not implement reconnection or application-level retry. Real
  services need bounded reconnect/backoff, clear shutdown behavior, and
  appropriate heartbeat/timeouts.
- **Do not use the demo credentials in production.** Configure dedicated users
  with least-privilege permissions, rotate secrets, use TLS across untrusted
  networks, and restrict broker ports. The guest account and credentials here
  are only for a loopback-bound local demo.
