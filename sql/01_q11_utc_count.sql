-- =============================================================================
-- 01_q11_utc_count.sql
-- Q11: How many RAW rows have timestamps stamped in UTC?
-- Run FIRST on raw_orders before any deduplication, filtering, or conversion.
-- A row is stamped in UTC if its raw created_at string ends in 'Z'.
-- =============================================================================

SELECT
    COUNT(*) AS raw_total_rows,
    SUM(CASE WHEN RIGHT(created_at, 1) = 'Z' THEN 1 ELSE 0 END) AS utc_timestamp_rows,
    SUM(CASE WHEN RIGHT(created_at, 1) <> 'Z' THEN 1 ELSE 0 END) AS ist_timestamp_rows,
    SUM(CASE WHEN source_system = 'legacy_pos' THEN 1 ELSE 0 END) AS legacy_pos_rows,
    SUM(CASE WHEN source_system = 'app' THEN 1 ELSE 0 END) AS app_rows,
    SUM(CASE WHEN (RIGHT(created_at, 1) = 'Z') <> (source_system = 'legacy_pos') THEN 1 ELSE 0 END) AS mismatch_rows
FROM raw_orders;
