# RabbitMQ Queue Types and Reliable Delivery

This demo uses Python/Pika to exercise RabbitMQ's three built-in queue types:
Classic, Quorum, and Stream. The Compose setup starts a local three-node cluster
so Quorum queues and Streams are actually replicated rather than merely
declared on a single broker.

## Start the cluster

From this directory:

```sh
docker compose up -d
docker compose exec rabbitmq1 rabbitmqctl cluster_status
```

Wait until `cluster_status` shows `rabbit@rabbitmq1`, `rabbit@rabbitmq2`, and
`rabbit@rabbitmq3`. All three nodes must be available when creating the sample
Quorum queue. The nodes share the local-only credentials `demo` /
`demo-local-only`.

| Node | AMQP | Management UI | Stream protocol |
| --- | ---: | ---: | ---: |
| `rabbitmq1` | `localhost:5672` | <http://localhost:15672> | `localhost:5552` |
| `rabbitmq2` | `localhost:5673` | <http://localhost:15673> | `localhost:5553` |
| `rabbitmq3` | `localhost:5674` | <http://localhost:15674> | `localhost:5554` |

The Python examples use AMQP 0-9-1 on port 5672, including for the Stream
example. The Stream protocol ports are exposed for native Stream clients.
All host ports bind to loopback.

## Install and run

Create a Python environment once:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s . -p 'test_*.py'
```

Start a consumer in one terminal:

```sh
python consumer.py --type classic
# or: python consumer.py --type quorum
# or: python consumer.py --type stream --stream-offset first
```

Publish from another terminal:

```sh
python producer.py --type classic "process order 123"
python producer.py --type quorum "process order 456"
python producer.py --type stream "order event 789"
```

For Stream consumers, `--stream-offset` accepts `first`, `last`, or `next`;
the default is `first` (the first retained message). `first` deliberately
replays retained events. The consumer's local SQLite ledger deduplicates
messages with the same queue name and `message_id`.

To simulate a retry after an uncertain publish result, reuse the same
application-generated ID:

```sh
python producer.py --type quorum --message-id order-123 "process order 123"
```

## Transactional outbox

The direct producer examples cannot atomically commit application data and a
RabbitMQ publish. `outbox_demo.py` demonstrates the transactional outbox
alternative: it stores a sample business record and its event in one SQLite
transaction, then a dispatcher publishes pending events and marks them sent
only after a publisher confirm.

Start the matching consumer, then enqueue and dispatch an event:

```sh
python consumer.py --type quorum
```

In another terminal:

```sh
python outbox_demo.py enqueue --type quorum order-1001 "order created"
python outbox_demo.py dispatch
```

`enqueue` creates a business row and an outbox row with the same transaction.
`dispatch` can be run again at any time; only rows without `sent_at` are
selected. It uses the outbox event's stable `message_id`, publisher confirms,
and mandatory routing. `RABBITMQ_OUTBOX_DB` changes the default
`outbox.sqlite3` path.

If publishing fails before a confirm, the event remains pending for a later
dispatch. If RabbitMQ accepted the event but the process crashed before saving
`sent_at`, the next dispatch can publish it again. The consumer's idempotency
ledger recognizes that duplicate. This closes the database-to-broker loss
window, but intentionally provides **at-least-once**, not exactly-once,
delivery.

The sample's `business_records` table stands in for application data. In a real
service, write the outbox row in the **same database transaction** as the
business update. A single `dispatch` invocation is a one-shot poller; schedule
or continuously run it in production, use a claim/lease or CDC strategy before
running multiple dispatchers, and monitor pending-event age and publish
failures. Retain or archive sent rows according to an explicit cleanup policy.

Stop the nodes without removing their data:

```sh
docker compose down
```

To reset this local cluster and delete its broker data, run
`docker compose down -v`. This removes the three named broker volumes.
The consumer's `consumer_state.sqlite3` ledger is separate; remove it as well
only when you intentionally want the demo consumer to forget processed IDs.

## Queue type comparison

| Type | Example queue | Replication and storage | Typical use |
| --- | --- | --- | --- |
| Classic | `demo.tasks` | Durable, single-node queue; message persistence is per-message | General work queues where node-level replication is not required |
| Quorum | `demo.tasks.quorum` | Durable Raft queue with three members; messages are replicated | Important work that needs availability through a node failure |
| Stream | `demo.events.stream` | Persistent replicated append-only log, retained for up to 7 days here | Event history, replay, and multiple independent readers |

The queue type is declared with `x-queue-type` and cannot be changed by
redeclaring an existing queue. The sample uses separate queue names so each
type can coexist. `durable=True` alone does not make a Classic queue replicated.

## Reliability mechanisms demonstrated

1. **Publisher confirms:** the producer enables confirm mode and only prints
   success after RabbitMQ confirms the publish. For Quorum queues, a confirm is
   issued after the message is replicated to a majority. `mandatory=True`
   makes an unroutable message fail rather than being silently dropped.
2. **Persistent broker storage:** all three queues are durable, and the
   producer marks messages persistent (`delivery_mode=2`). Classic requires
   both settings for restart persistence; Quorum queues and Streams are
   inherently persistent. The Compose named volumes retain each node's data
   across container recreation.
3. **Manual consumer acknowledgement:** automatic ack is disabled. The
   consumer writes the `message_id` and payload to SQLite in a transaction,
   commits, then acks. If it crashes between commit and ack, redelivery is
   detected by the unique `(queue_name, message_id)` key and skipped safely.
4. **Bounded in-flight work:** `prefetch_count=1` limits unacknowledged
   deliveries, so a failed consumer does not hold a large batch of work.
5. **Connection startup retry:** Pika retries connection establishment up to
   five times. This is not a reconnect loop after an established connection
   fails.
6. **Stream replay:** the Stream consumer chooses a starting offset and
   acknowledges only after the local transaction commits. Stream messages are
   not deleted by an individual consumer; retention eventually removes old
   data.

These are **at-least-once** mechanics, not end-to-end exactly-once delivery.
Publisher confirms and consumer acknowledgements protect different links.
If a publisher loses its connection before seeing a confirm, the broker may
already have accepted the message. Retrying can therefore create a duplicate;
reuse a stable `message_id` and make the consumer idempotent. The transactional
outbox example above prevents a process crash from committing business data
while losing the corresponding event.

## Operational cautions

- **Three nodes are required for the demonstrated Quorum queue.** With three
  members, a majority of two must be available. A one-node broker can declare
  a Quorum queue but provides no node-failure tolerance.
- **Classic is not replicated.** A durable Classic queue and persistent
  messages survive ordinary restarts, but not loss of their node's data.
- **Streams are logs, not destructive work queues.** Multiple consumers can
  replay messages. For production, persist consumer offsets/checkpoints and
  consider a native Stream protocol client for stream-specific features and
  throughput. The sample uses AMQP offsets for clarity.
- **Retries need a poison-message policy.** An unacked delivery is redelivered
  when the consumer disconnects. Repeated failures can loop indefinitely.
  Production consumers should use bounded delayed retries and a dead-letter
  policy; configure and verify the chosen dead-letter safety mode rather than
  assuming every dead-letter transfer is lossless.
- **The SQLite ledger is only an example.** Put the idempotency record and the
  business effect in the same durable transaction. For external side effects,
  use an idempotency key or an inbox/outbox design; local SQLite is not a
  distributed deduplication store.
- **Queue declarations must match.** Re-declaring a queue with incompatible
  type or arguments causes `PRECONDITION_FAILED`. A Stream's retention policy
  also means messages older than the retention window are no longer available.
- **Tune prefetch and retention.** A prefetch of one favors simple recovery
  over throughput. Monitor queue depth, unacknowledged messages, disk usage,
  and Stream retention.
- **Secure real deployments.** These credentials and the Erlang cookie are
  for a loopback-only local demo. Use unique secrets, least-privilege users,
  TLS on untrusted networks, and protected broker/cluster ports in production.
