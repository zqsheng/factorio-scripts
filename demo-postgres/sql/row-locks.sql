-- Row-lock clauses. Run one transaction at a time and inspect pg_locks from a
-- second session while the transaction remains open.

BEGIN;
SELECT * FROM inventory WHERE item_id = 1 FOR KEY SHARE;
ROLLBACK;

BEGIN;
SELECT * FROM inventory WHERE item_id = 1 FOR SHARE;
ROLLBACK;

BEGIN;
SELECT * FROM inventory WHERE item_id = 1 FOR NO KEY UPDATE;
ROLLBACK;

BEGIN;
SELECT * FROM inventory WHERE item_id = 1 FOR UPDATE;
ROLLBACK;

-- Row-lock wait policies.
BEGIN;
SELECT * FROM inventory WHERE item_id = 1 FOR UPDATE NOWAIT;
ROLLBACK;

BEGIN;
SELECT * FROM job_queue
WHERE status = 'pending'
ORDER BY job_id
LIMIT 1
FOR UPDATE SKIP LOCKED;
ROLLBACK;

-- UPDATE / DELETE acquire row locks too; the lock lasts through transaction end.
BEGIN;
UPDATE inventory SET quantity = quantity - 1 WHERE item_id = 1;
ROLLBACK;
