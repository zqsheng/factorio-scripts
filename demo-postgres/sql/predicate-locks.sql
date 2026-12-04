-- Predicate (SIREAD) locks are acquired automatically in SERIALIZABLE
-- transactions. They are not requested with a LOCK TABLE/SELECT clause.
--
-- Open two psql sessions and run the matching steps from README.md to observe
-- serialization failure (SQLSTATE 40001) and predicate locks in pg_locks.
BEGIN ISOLATION LEVEL SERIALIZABLE;
SELECT count(*) FROM inventory WHERE quantity > 0;
-- In both sessions, run the SELECT before either session updates a different
-- inventory row. Then update and commit in both sessions to create write skew.
-- COMMIT;
