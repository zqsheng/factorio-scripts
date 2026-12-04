-- Session-level exclusive lock: explicitly release it or close this connection.
SELECT pg_advisory_lock(42, 1);
SELECT pg_advisory_unlock(42, 1);

-- Session-level shared lock: multiple readers can hold this key concurrently.
SELECT pg_advisory_lock_shared(42, 2);
SELECT pg_advisory_unlock_shared(42, 2);

-- Try variants return immediately with true/false instead of waiting.
SELECT pg_try_advisory_lock(42, 3);
SELECT pg_advisory_unlock(42, 3);
SELECT pg_try_advisory_lock_shared(42, 4);
SELECT pg_advisory_unlock_shared(42, 4);

-- Transaction-level locks are released automatically by COMMIT or ROLLBACK.
BEGIN;
SELECT pg_advisory_xact_lock(42, 5);
COMMIT;

BEGIN;
SELECT pg_advisory_xact_lock_shared(42, 6);
ROLLBACK;

-- Bigint-key overloads use a separate key representation.
SELECT pg_advisory_lock(420000000001::bigint);
SELECT pg_advisory_unlock(420000000001::bigint);
SELECT pg_try_advisory_xact_lock(420000000002::bigint);

-- Emergency cleanup for session-level advisory locks on this connection only.
SELECT pg_advisory_unlock_all();
