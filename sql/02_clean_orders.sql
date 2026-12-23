-- =============================================================================
-- 02_clean_orders.sql
-- Phase 1 cleaning pipeline. Every step creates a clearly named staging table
-- so row counts can be verified before and after every transformation.
--
-- Decisions confirmed by user:
--   1. Q10 headline = all duplicate rows removed when deduplicating on order_id
--      (with explicit breakdown: non-refund non-test, refund -R, test).
--   2. Duplicate tie-breaker: prefer source_system = 'app' over 'legacy_pos',
--      then prefer canonical-cased city spelling.
--   3. On-time = delivered_minutes <= promised_minutes.
--   4. Refund rows inherit night/day, week, city, and since-launch status from
--      the ORIGINAL order (refund_amount stored as positive INR on base order).
-- =============================================================================

-- Step 1: Parse timestamps to IST (+05:30 for UTC 'Z' rows) and standardize city.
-- Keep created_at_raw untouched for auditability.
CREATE OR REPLACE TABLE stg_orders_ist AS
SELECT
    order_id,
    customer_id,
    store_id,
    rider_id,
    city AS city_raw,
    CASE LOWER(TRIM(city))
        WHEN 'bengaluru' THEN 'Bengaluru'
        WHEN 'bangalore' THEN 'Bengaluru'
        WHEN 'blr'       THEN 'Bengaluru'
        WHEN 'mumbai'    THEN 'Mumbai'
        WHEN 'bombay'    THEN 'Mumbai'
        WHEN 'gurugram'  THEN 'Gurugram'
        WHEN 'gurgaon'   THEN 'Gurugram'
        WHEN 'hyderabad' THEN 'Hyderabad'
        WHEN 'hyd'       THEN 'Hyderabad'
        ELSE NULL
    END AS city,
    created_at AS created_at_raw,
    CASE
        WHEN RIGHT(created_at, 1) = 'Z'
            THEN strptime(created_at, '%Y-%m-%dT%H:%M:%SZ')::TIMESTAMP + INTERVAL 330 MINUTE
        ELSE strptime(created_at, '%Y-%m-%d %H:%M:%S')::TIMESTAMP
    END AS ordered_at_ist,
    source_system,
    status,
    gmv,
    discount,
    delivery_fee,
    promo_code,
    promised_minutes,
    delivered_minutes,
    is_test,
    -- Helper flags for transparent tie-breaking
    CASE WHEN source_system = 'app' THEN 0 ELSE 1 END AS source_rank,
    CASE WHEN city IN ('Bengaluru', 'Mumbai', 'Gurugram', 'Hyderabad') THEN 0 ELSE 1 END AS city_rank
FROM raw_orders;

-- Verify every duplicate pair has the exact same IST instant (0 seconds apart)
CREATE OR REPLACE TABLE audit_dup_pairs AS
SELECT
    order_id,
    COUNT(*) AS n_rows,
    DATE_DIFF('second', MIN(ordered_at_ist), MAX(ordered_at_ist)) AS ts_diff_seconds,
    COUNT(DISTINCT city) AS n_canonical_cities,
    COUNT(DISTINCT gmv) AS n_gmv,
    COUNT(DISTINCT status) AS n_status,
    COUNT(DISTINCT delivered_minutes) AS n_delivered_minutes
FROM stg_orders_ist
GROUP BY order_id
HAVING COUNT(*) > 1;

-- Step 2: Deduplicate ALL raw rows on order_id after IST conversion.
-- Keep row_num = 1 using our approved tie-breaker: app > legacy_pos, canonical city.
CREATE OR REPLACE TABLE stg_orders_ranked AS
SELECT
    *,
    ROW_NUMBER() OVER (
        PARTITION BY order_id
        ORDER BY source_rank ASC, city_rank ASC, created_at_raw ASC
    ) AS rn
FROM stg_orders_ist;

-- Removed duplicate rows (for Q10 headline & full breakdown)
CREATE OR REPLACE TABLE audit_removed_duplicates AS
SELECT *
FROM stg_orders_ranked
WHERE rn > 1;

-- Keep one row per unique order_id (including unique -R refund rows)
CREATE OR REPLACE TABLE stg_orders_dedup AS
SELECT * EXCLUDE (rn, source_rank, city_rank)
FROM stg_orders_ranked
WHERE rn = 1;

-- Step 3: Split out refund rows (order_id ending in '-R', status = 'REFUNDED').
-- Refund rows are NOT orders; they attach to their original base order.
CREATE OR REPLACE TABLE stg_refunds AS
SELECT
    LEFT(order_id, LENGTH(order_id) - 2) AS base_order_id,
    order_id AS refund_order_id,
    ordered_at_ist AS refund_at_ist,
    city AS refund_city,
    ABS(gmv) AS refund_amount
FROM stg_orders_dedup
WHERE RIGHT(order_id, 2) = '-R';

-- Audit orphan refunds (refund rows with no matching base order)
CREATE OR REPLACE TABLE audit_orphan_refunds AS
SELECT r.*
FROM stg_refunds r
LEFT JOIN (
    SELECT DISTINCT order_id
    FROM stg_orders_dedup
    WHERE RIGHT(order_id, 2) <> '-R'
) b
    ON r.base_order_id = b.order_id
WHERE b.order_id IS NULL;

-- Audit refund timestamp lag relative to original order (IST)
CREATE OR REPLACE TABLE audit_refund_lag AS
SELECT
    r.refund_order_id,
    r.base_order_id,
    b.ordered_at_ist AS base_ordered_at_ist,
    r.refund_at_ist,
    DATE_DIFF('minute', b.ordered_at_ist, r.refund_at_ist) AS lag_minutes,
    (HOUR(b.ordered_at_ist) BETWEEN 0 AND 3) AS base_is_night,
    (HOUR(r.refund_at_ist) BETWEEN 0 AND 3) AS refund_is_night,
    (b.ordered_at_ist >= TIMESTAMP '2026-09-28 00:00:00') AS base_since_launch,
    (r.refund_at_ist >= TIMESTAMP '2026-09-28 00:00:00') AS refund_since_launch,
    (b.city = r.refund_city) AS same_city
FROM stg_refunds r
INNER JOIN stg_orders_dedup b
    ON r.base_order_id = b.order_id;

-- Non-refund orders only
CREATE OR REPLACE TABLE stg_orders_no_refund_rows AS
SELECT *
FROM stg_orders_dedup
WHERE RIGHT(order_id, 2) <> '-R';

-- Step 4: Remove test orders (is_test = true)
CREATE OR REPLACE TABLE stg_orders_no_test AS
SELECT *
FROM stg_orders_no_refund_rows
WHERE is_test = false;

-- Step 5: Keep DELIVERED orders only (drop CANCELLED)
CREATE OR REPLACE TABLE stg_orders_delivered AS
SELECT *
FROM stg_orders_no_test
WHERE status = 'DELIVERED';

-- Step 6: Build final clean_orders (single source of truth for all downstream work).
-- Attach deduplicated refund_amount by base_order_id.
-- Refund inherits night/day, week, city, and since-launch from the original order.
CREATE OR REPLACE TABLE clean_orders AS
SELECT
    o.order_id,
    o.customer_id,
    o.store_id,
    o.city,
    o.created_at_raw,
    o.ordered_at_ist,
    HOUR(o.ordered_at_ist) AS hour_ist,
    (HOUR(o.ordered_at_ist) BETWEEN 0 AND 3) AS is_night,
    CASE
        WHEN HOUR(o.ordered_at_ist) = 0 THEN '00-01'
        WHEN HOUR(o.ordered_at_ist) = 1 THEN '01-02'
        WHEN HOUR(o.ordered_at_ist) = 2 THEN '02-03'
        WHEN HOUR(o.ordered_at_ist) = 3 THEN '03-04'
        WHEN HOUR(o.ordered_at_ist) BETWEEN 4 AND 5 THEN '04-06'
        WHEN HOUR(o.ordered_at_ist) BETWEEN 6 AND 10 THEN '06-11'
        WHEN HOUR(o.ordered_at_ist) BETWEEN 11 AND 15 THEN '11-16'
        WHEN HOUR(o.ordered_at_ist) BETWEEN 16 AND 21 THEN '16-22'
        WHEN HOUR(o.ordered_at_ist) BETWEEN 22 AND 23 THEN '22-24'
    END AS hour_band,
    CAST(FLOOR(DATE_DIFF('day', DATE '2026-08-03', CAST(o.ordered_at_ist AS DATE)) / 7) AS INTEGER) + 1 AS week,
    (o.ordered_at_ist >= TIMESTAMP '2026-09-28 00:00:00') AS since_launch,
    o.gmv,
    o.discount,
    o.delivery_fee,
    COALESCE(r.refund_amount, 0.0) AS refund_amount,
    o.gmv - COALESCE(r.refund_amount, 0.0) AS net_gmv,
    o.promo_code,
    o.promised_minutes,
    o.delivered_minutes,
    (o.delivered_minutes <= o.promised_minutes) AS on_time,
    o.source_system,
    e.experiment_group
FROM stg_orders_delivered o
LEFT JOIN (
    -- Sum per base_order_id as defensive safeguard (already 1:1 after dedupe)
    SELECT base_order_id, SUM(refund_amount) AS refund_amount
    FROM stg_refunds
    GROUP BY base_order_id
) r
    ON o.order_id = r.base_order_id
LEFT JOIN raw_experiment e
    ON o.customer_id = e.customer_id;

-- Step 7: M1 Cleaning Waterfall table
CREATE OR REPLACE TABLE cleaning_waterfall AS
SELECT 1 AS step, 'Raw orders.csv rows' AS stage,
       (SELECT COUNT(*) FROM raw_orders) AS rows_remaining,
       0 AS rows_removed
UNION ALL
SELECT 2, 'Deduplicate on order_id (after UTC->IST conversion)',
       (SELECT COUNT(*) FROM stg_orders_dedup),
       (SELECT COUNT(*) FROM raw_orders) - (SELECT COUNT(*) FROM stg_orders_dedup)
UNION ALL
SELECT 3, 'Separate refund (-R) rows and attach to base orders',
       (SELECT COUNT(*) FROM stg_orders_no_refund_rows),
       (SELECT COUNT(*) FROM stg_orders_dedup) - (SELECT COUNT(*) FROM stg_orders_no_refund_rows)
UNION ALL
SELECT 4, 'Remove test orders (is_test = true)',
       (SELECT COUNT(*) FROM stg_orders_no_test),
       (SELECT COUNT(*) FROM stg_orders_no_refund_rows) - (SELECT COUNT(*) FROM stg_orders_no_test)
UNION ALL
SELECT 5, 'Drop CANCELLED orders (keep DELIVERED only)',
       (SELECT COUNT(*) FROM stg_orders_delivered),
       (SELECT COUNT(*) FROM stg_orders_no_test) - (SELECT COUNT(*) FROM stg_orders_delivered)
UNION ALL
SELECT 6, 'Final clean_orders (join refunds & experiment_group)',
       (SELECT COUNT(*) FROM clean_orders),
       (SELECT COUNT(*) FROM stg_orders_delivered) - (SELECT COUNT(*) FROM clean_orders);
