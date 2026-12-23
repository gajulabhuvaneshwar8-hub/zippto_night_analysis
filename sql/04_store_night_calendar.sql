-- =============================================================================
-- 04_store_night_calendar.sql
-- Builds the full calendar of (night-enabled store x every night since launch)
-- and attaches per-order unit economics (derived strictly from clean_orders).
--
-- Dates are derived from the data:
--   First night = MIN(CAST(ordered_at_ist AS DATE)) WHERE since_launch AND is_night
--   Last night  = MAX(CAST(ordered_at_ist AS DATE)) WHERE since_launch AND is_night
-- Expected: 16 night-enabled stores x 56 nights (2026-09-28..2026-11-22) = 896
-- =============================================================================

CREATE OR REPLACE TABLE store_night_calendar AS
WITH bounds AS (
    SELECT
        MIN(CAST(ordered_at_ist AS DATE)) AS first_night,
        MAX(CAST(ordered_at_ist AS DATE)) AS last_night
    FROM clean_orders
    WHERE since_launch = true AND is_night = true
),
nights AS (
    SELECT CAST(d AS DATE) AS night_date
    FROM bounds,
         GENERATE_SERIES(bounds.first_night, bounds.last_night, INTERVAL 1 DAY) AS t(d)
),
night_stores AS (
    SELECT store_id, city
    FROM raw_stores
    WHERE night_enabled = true
),
orders_per_store_night AS (
    SELECT
        store_id,
        CAST(ordered_at_ist AS DATE) AS night_date,
        COUNT(*) AS night_orders
    FROM clean_orders
    WHERE since_launch = true AND is_night = true
    GROUP BY store_id, CAST(ordered_at_ist AS DATE)
)
SELECT
    ns.store_id,
    ns.city,
    n.night_date,
    2300.0 AS store_night_cost,
    COALESCE(o.night_orders, 0) AS night_orders,
    CASE
        WHEN COALESCE(o.night_orders, 0) > 0 THEN 2300.0 / o.night_orders
        ELSE NULL
    END AS allocated_cost_per_order
FROM night_stores ns
CROSS JOIN nights n
LEFT JOIN orders_per_store_night o
    ON ns.store_id = o.store_id
   AND n.night_date = o.night_date
ORDER BY ns.city, ns.store_id, n.night_date;

-- Per-order unit economics table (single reusable table derived from clean_orders)
-- Margin options:
--   Option A (PRIMARY, cost-sheet literal):
--     0.22 * (gmv - discount) + delivery_fee - rider_cost - 7 - store_cost
--   Option B (sensitivity: 22% margin lost on refunded goods):
--     0.22 * (gmv - discount - refund_amount) + delivery_fee - rider_cost - 7 - store_cost
--   Option C (sensitivity: full refund amount deducted):
--     0.22 * (gmv - discount) + delivery_fee - refund_amount - rider_cost - 7 - store_cost
CREATE OR REPLACE TABLE order_economics AS
SELECT
    c.*,
    CAST(c.ordered_at_ist AS DATE) AS order_date,
    rc.rider_cost_per_order AS rider_cost,
    7.0 AS packaging_cost,
    CASE
        WHEN c.since_launch = true AND c.is_night = true
            THEN COALESCE(snc.allocated_cost_per_order, 0.0)
        ELSE 0.0
    END AS night_store_cost_allocated,
    -- Revenue definitions
    0.22 * (c.gmv - c.discount) + c.delivery_fee AS net_rev_opt_a,
    0.22 * (c.gmv - c.discount - c.refund_amount) + c.delivery_fee AS net_rev_opt_b,
    0.22 * (c.gmv - c.discount) + c.delivery_fee - c.refund_amount AS net_rev_opt_c,
    -- Margin BEFORE fixed night store cost (for Phase 3 break-even)
    (0.22 * (c.gmv - c.discount) + c.delivery_fee) - rc.rider_cost_per_order - 7.0 AS cm_before_store_opt_a,
    -- Final contribution margins (Options A, B, C)
    (0.22 * (c.gmv - c.discount) + c.delivery_fee)
        - rc.rider_cost_per_order - 7.0
        - CASE WHEN c.since_launch AND c.is_night THEN COALESCE(snc.allocated_cost_per_order, 0.0) ELSE 0.0 END
        AS cm_opt_a,
    (0.22 * (c.gmv - c.discount - c.refund_amount) + c.delivery_fee)
        - rc.rider_cost_per_order - 7.0
        - CASE WHEN c.since_launch AND c.is_night THEN COALESCE(snc.allocated_cost_per_order, 0.0) ELSE 0.0 END
        AS cm_opt_b,
    (0.22 * (c.gmv - c.discount) + c.delivery_fee - c.refund_amount)
        - rc.rider_cost_per_order - 7.0
        - CASE WHEN c.since_launch AND c.is_night THEN COALESCE(snc.allocated_cost_per_order, 0.0) ELSE 0.0 END
        AS cm_opt_c
FROM clean_orders c
LEFT JOIN raw_rider_cost rc
    ON c.hour_ist = rc.hour
LEFT JOIN store_night_calendar snc
    ON c.store_id = snc.store_id
   AND CAST(c.ordered_at_ist AS DATE) = snc.night_date
   AND c.is_night = true;
