\timing on
BEGIN;
INSERT INTO catalog.jobs(employer_id,dedupe_key,title,role_family,description,status)
SELECT '00000000-0000-0000-0000-000000000001', g::text,
    CASE WHEN g % 20 = 0 THEN 'Backend engineer' ELSE 'Operations associate' END,
    CASE WHEN g % 20 = 0 THEN 'software' ELSE 'operations' END,
    'Synthetic job for database profiling', 'open'
FROM generate_series(1, :jobs) AS g;

ANALYZE catalog.jobs;
EXPLAIN (ANALYZE, BUFFERS)
SELECT id
FROM catalog.jobs
WHERE status='open' AND search_document @@ to_tsquery('simple','backend')
ORDER BY ts_rank(search_document,to_tsquery('simple','backend')) DESC,id
LIMIT 500;
ROLLBACK;
