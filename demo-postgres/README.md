# PostgreSQL Locks Demo

A local PostgreSQL 17 playground for PostgreSQL's SQL-visible lock mechanisms.
The SQL scripts are intentionally small so lock holders and waiters can be
observed from separate database sessions.

## Start

From this directory:

```sh
docker compose up -d
docker compose exec postgres psql -U demo -d locks_demo
```

The local-only connection is `postgresql://demo:demo-local-only@localhost:54329/locks_demo`.
The database is initialized on the first start. To stop it without removing
the data, run `docker compose down`.

Open two terminals with `docker compose exec postgres psql -U demo -d locks_demo`
to observe blocking. Run `sql/monitoring.sql` in either session.

## Lock examples

- `sql/table-locks.sql` covers all eight explicit table lock modes:
  `ACCESS SHARE`, `ROW SHARE`, `ROW EXCLUSIVE`,
  `SHARE UPDATE EXCLUSIVE`, `SHARE`, `SHARE ROW EXCLUSIVE`, `EXCLUSIVE`,
  and `ACCESS EXCLUSIVE`. Run one transaction block at a time in session A;
  inspect `pg_locks` from session B before the `COMMIT`.
- `sql/row-locks.sql` covers all four row-lock strengths:
  `FOR KEY SHARE`, `FOR SHARE`, `FOR NO KEY UPDATE`, and `FOR UPDATE`,
  plus `NOWAIT`, `SKIP LOCKED`, and locks acquired by writes.
- `sql/advisory-locks.sql` demonstrates session- and transaction-scoped
  advisory locks, shared and exclusive keys, blocking and try variants,
  bigint and two-integer key forms, and explicit release.
- `sql/predicate-locks.sql` and the exercise below demonstrate automatic
  predicate locks under `SERIALIZABLE`.
- `sql/monitoring.sql` shows the current backend's locks, waiting sessions,
  blockers, and visible predicate locks.

### Predicate lock / serialization exercise

1. In session A, run:

   ```sql
   BEGIN ISOLATION LEVEL SERIALIZABLE;
   SELECT count(*) FROM inventory WHERE quantity > 0;
   ```

2. Before either session updates, run the same `BEGIN` and `SELECT` in session B.
   Then update different rows:

   ```sql
   -- Session A
   UPDATE inventory SET quantity = quantity - 1 WHERE item_id = 1;
   -- Session B
   UPDATE inventory SET quantity = quantity - 1 WHERE item_id = 2;
   ```

3. Commit both sessions. PostgreSQL aborts a transaction with serialization
   failure (`SQLSTATE 40001`) when the read/write dependencies form a
   serialization cycle. Retry the whole transaction in application code. Run
   `sql/monitoring.sql` while both transactions are open to inspect
   `SIReadLock` entries.

## Scope and terminology

This demo includes every explicit table and row lock mode, PostgreSQL advisory
lock APIs, and automatic Serializable predicate locks. `LOCK TABLE` cannot
request a row lock; row locks are acquired by `SELECT ... FOR ...` and writes.
`NOWAIT` and `SKIP LOCKED` are wait policies, not additional lock modes.

PostgreSQL also takes internal locks such as relation, transaction ID, virtual
transaction ID, tuple, page, object, and extension locks. They appear in
`pg_locks` when relevant, but most are implementation details and cannot be
acquired directly with SQL. Predicate (SIREAD) locks are likewise managed by
Serializable Snapshot Isolation rather than explicitly acquired by users.
The exact internal lock entries depend on the statement and execution plan.

Advisory lock keys are application-defined and do not protect rows or tables
unless all participating code agrees to use the same key. Session-level locks
survive transaction rollback; release them explicitly or close the connection.
