-- Run one block at a time in session A. Observe the held lock from session B
-- with sql/monitoring.sql before committing or rolling back.

BEGIN;
LOCK TABLE inventory IN ACCESS SHARE MODE;
SELECT 'ACCESS SHARE' AS held_mode;
COMMIT;

BEGIN;
LOCK TABLE inventory IN ROW SHARE MODE;
SELECT 'ROW SHARE' AS held_mode;
COMMIT;

BEGIN;
LOCK TABLE inventory IN ROW EXCLUSIVE MODE;
SELECT 'ROW EXCLUSIVE' AS held_mode;
COMMIT;

BEGIN;
LOCK TABLE inventory IN SHARE UPDATE EXCLUSIVE MODE;
SELECT 'SHARE UPDATE EXCLUSIVE' AS held_mode;
COMMIT;

BEGIN;
LOCK TABLE inventory IN SHARE MODE;
SELECT 'SHARE' AS held_mode;
COMMIT;

BEGIN;
LOCK TABLE inventory IN SHARE ROW EXCLUSIVE MODE;
SELECT 'SHARE ROW EXCLUSIVE' AS held_mode;
COMMIT;

BEGIN;
LOCK TABLE inventory IN EXCLUSIVE MODE;
SELECT 'EXCLUSIVE' AS held_mode;
COMMIT;

BEGIN;
LOCK TABLE inventory IN ACCESS EXCLUSIVE MODE;
SELECT 'ACCESS EXCLUSIVE' AS held_mode;
COMMIT;

-- NOWAIT reports an error immediately instead of waiting for a conflicting lock.
BEGIN;
LOCK TABLE inventory IN ACCESS EXCLUSIVE MODE NOWAIT;
ROLLBACK;
