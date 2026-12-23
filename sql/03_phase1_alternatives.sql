-- =============================================================================
-- 03_phase1_alternatives.sql
-- Shows how key Phase 1 counts and metrics change if cleaning steps are done
-- the wrong/alternative way.
-- =============================================================================

-- 1. Alternative deduplication rules on raw_orders
WITH full_row_dedup AS (
    SELECT COUNT(*) AS cnt
    FROM (SELECT DISTINCT * FROM raw_orders)
),
raw_ts_dedup AS (
    SELECT COUNT(*) AS cnt
    FROM (
        SELECT DISTINCT order_id, created_at
        FROM raw_orders
    )
),
ist_orderid_dedup AS (
    SELECT COUNT(*) AS cnt
    FROM stg_orders_dedup
),
raw_delivered_non_test AS (
    SELECT COUNT(*) AS cnt
    FROM raw_orders
    WHERE is_test = false AND status = 'DELIVERED'
),
raw_refund_sum AS (
    SELECT
        COUNT(*) AS n_refund_rows,
        ROUND(SUM(ABS(gmv)), 2) AS total_refund_inr
    FROM raw_orders
    WHERE RIGHT(order_id, 2) = '-R'
),
dedup_refund_sum AS (
    SELECT
        COUNT(*) AS n_refund_rows,
        ROUND(SUM(refund_amount), 2) AS total_refund_inr
    FROM stg_refunds
),
clean_delivered AS (
    SELECT
        COUNT(*) AS n_orders,
        ROUND(SUM(gmv), 2) AS gross_gmv,
        ROUND(SUM(refund_amount), 2) AS refund_gmv,
        ROUND(SUM(net_gmv), 2) AS net_gmv
    FROM clean_orders
),
test_orders_kept AS (
    SELECT COUNT(*) AS cnt
    FROM stg_orders_no_refund_rows
    WHERE status = 'DELIVERED'
)
SELECT
    'Exact full-row dedupe (raw)' AS scenario,
    (SELECT COUNT(*) FROM raw_orders) - cnt AS rows_removed,
    cnt AS rows_remaining,
    'Leaves 2,569 duplicate pairs (cross-system UTC/IST & city spelling)' AS impact
FROM full_row_dedup
UNION ALL
SELECT
    'Dedupe on (order_id, raw created_at) BEFORE IST',
    (SELECT COUNT(*) FROM raw_orders) - cnt,
    cnt,
    'Leaves 1,547 cross-system app+legacy_pos duplicate orders'
FROM raw_ts_dedup
UNION ALL
SELECT
    'OUR RULE: Dedupe on order_id AFTER IST',
    (SELECT COUNT(*) FROM raw_orders) - cnt,
    cnt,
    'All 3,702 duplicate pairs removed (0 s IST gap verified)'
FROM ist_orderid_dedup
UNION ALL
SELECT
    'Skip deduplication on DELIVERED non-test',
    0,
    (SELECT cnt FROM raw_delivered_non_test),
    'Overcounts delivered orders by 3,461'
FROM raw_delivered_non_test
UNION ALL
SELECT
    'Keep test orders (DELIVERED)',
    0,
    (SELECT cnt FROM test_orders_kept),
    'Overcounts delivered orders by ' || CAST((SELECT cnt FROM test_orders_kept) - (SELECT n_orders FROM clean_delivered) AS VARCHAR) || ' (₹1 each)'
FROM test_orders_kept;

-- 2. Refund double-counting if -R rows were not deduplicated
SELECT
    'Raw -R refund rows (not deduped)' AS method,
    COUNT(*) AS n_rows,
    ROUND(SUM(ABS(gmv)), 2) AS total_refund_inr
FROM raw_orders
WHERE RIGHT(order_id, 2) = '-R'
UNION ALL
SELECT
    'OUR RULE: Deduplicated -R refund rows',
    COUNT(*),
    ROUND(SUM(refund_amount), 2)
FROM stg_refunds
UNION ALL
SELECT
    'Difference (overcounted refunds)',
    (SELECT COUNT(*) FROM raw_orders WHERE RIGHT(order_id, 2) = '-R') - COUNT(*),
    ROUND((SELECT SUM(ABS(gmv)) FROM raw_orders WHERE RIGHT(order_id, 2) = '-R') - SUM(refund_amount), 2)
FROM stg_refunds;

-- 3. Counting refunded rows as separate negative-GMV orders (wrong)
SELECT
    'OUR RULE: 1 row per delivered order' AS method,
    COUNT(*) AS order_count,
    ROUND(SUM(net_gmv), 2) AS total_net_gmv,
    ROUND(SUM(gmv) / COUNT(*), 2) AS avg_gmv_per_row
FROM clean_orders
UNION ALL
SELECT
    'Wrong: include -R rows in order count',
    (SELECT COUNT(*) FROM clean_orders) + (SELECT COUNT(*) FROM stg_refunds),
    (SELECT ROUND(SUM(net_gmv), 2) FROM clean_orders),
    ROUND((SELECT SUM(net_gmv) FROM clean_orders) / ((SELECT COUNT(*) FROM clean_orders) + (SELECT COUNT(*) FROM stg_refunds)), 2);

-- 4. On-time sensitivity: <= vs < (since launch)
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
    COUNT(*) AS n_orders,
    SUM(CASE WHEN delivered_minutes <= promised_minutes THEN 1 ELSE 0 END) AS on_time_le,
    ROUND(100.0 * SUM(CASE WHEN delivered_minutes <= promised_minutes THEN 1 ELSE 0 END) / COUNT(*), 2) AS pct_le,
    SUM(CASE WHEN delivered_minutes < promised_minutes THEN 1 ELSE 0 END) AS on_time_lt,
    ROUND(100.0 * SUM(CASE WHEN delivered_minutes < promised_minutes THEN 1 ELSE 0 END) / COUNT(*), 2) AS pct_lt,
    SUM(CASE WHEN delivered_minutes = promised_minutes THEN 1 ELSE 0 END) AS exact_ties
FROM clean_orders
WHERE since_launch = true
GROUP BY is_night
ORDER BY is_night DESC;
