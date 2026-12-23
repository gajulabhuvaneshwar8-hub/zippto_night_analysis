-- Q11: How many RAW rows have timestamps stamped in UTC?
-- Same logic as sql/01_q11_utc_count.sql (strings ending in 'Z' in raw_orders).
SELECT
    SUM(CASE WHEN RIGHT(created_at, 1) = 'Z' THEN 1 ELSE 0 END) AS utc_timestamp_rows,
    COUNT(*) AS raw_total_rows,
    ROUND(100.0 * SUM(CASE WHEN RIGHT(created_at, 1) = 'Z' THEN 1 ELSE 0 END) / COUNT(*), 4) AS utc_share_pct
FROM raw_orders;
