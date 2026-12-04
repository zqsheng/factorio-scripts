-- Current backend's locks (include granted and waiting lock requests).
SELECT locktype, relation::regclass AS relation, page, tuple,
       virtualxid, transactionid, classid, objid, objsubid,
       mode, granted, fastpath
FROM pg_locks
WHERE pid = pg_backend_pid()
ORDER BY locktype, relation::regclass::text NULLS LAST, mode;

-- Sessions waiting on locks and the sessions blocking them.
SELECT waiting.pid AS waiting_pid,
       waiting.application_name AS waiting_application,
       waiting.wait_event_type,
       waiting.wait_event,
       pg_blocking_pids(waiting.pid) AS blocking_pids,
       waiting.query AS waiting_query
FROM pg_stat_activity AS waiting
WHERE waiting.wait_event_type = 'Lock';

-- Predicate locks currently visible to this database role.
SELECT pid, locktype, relation::regclass AS relation,
       page, tuple, mode, granted
FROM pg_locks
WHERE mode = 'SIReadLock'
ORDER BY pid, relation::regclass::text NULLS LAST, page, tuple;
