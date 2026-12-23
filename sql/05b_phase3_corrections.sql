-- =============================================================================
-- 05b_phase3_corrections.sql
-- Phase 3 corrections requested after review:
--   1. Actual store-night profit = SUM(order pre-store margin) - 2,300
--      (primary break-even metric, replacing pure order-count rule of thumb).
--   2. City x night-hour-band margin table (before and after store cost).
--   3. Fixed store-cost allocation split across experiment groups (audit why
--      "82% of loss" was misleading).
-- =============================================================================

-- 1. Actual store-night profit (896 store-nights, Option A)
CREATE OR REPLACE TABLE store_night_profit AS
WITH sn_orders AS (
    SELECT
        store_id,
        order_date AS night_date,
        COUNT(*) AS night_orders,
        SUM(cm_before_store_opt_a) AS sum_cm_before_store
    FROM order_economics
    WHERE since_launch = true AND is_night = true
    GROUP BY store_id, order_date
)
SELECT
    snc.store_id,
    snc.city,
    snc.night_date,
    snc.store_night_cost,
    COALESCE(o.night_orders, 0) AS night_orders,
    COALESCE(o.sum_cm_before_store, 0.0) AS sum_cm_before_store,
    COALESCE(o.sum_cm_before_store, 0.0) - snc.store_night_cost AS actual_profit_inr
FROM store_night_calendar snc
LEFT JOIN sn_orders o
    ON snc.store_id = o.store_id
   AND snc.night_date = o.night_date;

-- Summary of actual store-night profit (overall & by city)
SELECT
    'ALL CITIES' AS city,
    COUNT(*) AS store_nights,
    SUM(CASE WHEN actual_profit_inr >= 0 THEN 1 ELSE 0 END) AS profitable_store_nights,
    ROUND(100.0 * SUM(CASE WHEN actual_profit_inr >= 0 THEN 1 ELSE 0 END) / COUNT(*), 2) AS pct_profitable_actual,
    ROUND(MIN(actual_profit_inr), 2) AS min_profit_inr,
    ROUND(MEDIAN(actual_profit_inr), 2) AS median_profit_inr,
    ROUND(AVG(actual_profit_inr), 2) AS mean_profit_inr,
    ROUND(MAX(actual_profit_inr), 2) AS max_profit_inr,
    ROUND(SUM(actual_profit_inr), 2) AS total_profit_inr
FROM store_night_profit
UNION ALL
SELECT
    city,
    COUNT(*),
    SUM(CASE WHEN actual_profit_inr >= 0 THEN 1 ELSE 0 END),
    ROUND(100.0 * SUM(CASE WHEN actual_profit_inr >= 0 THEN 1 ELSE 0 END) / COUNT(*), 2),
    ROUND(MIN(actual_profit_inr), 2),
    ROUND(MEDIAN(actual_profit_inr), 2),
    ROUND(AVG(actual_profit_inr), 2),
    ROUND(MAX(actual_profit_inr), 2),
    ROUND(SUM(actual_profit_inr), 2)
FROM store_night_profit
GROUP BY city
ORDER BY CASE WHEN city = 'ALL CITIES' THEN 0 ELSE 1 END, pct_profitable_actual DESC;

-- 2. City x night-hour-band margin table (per order, before & after store cost)
SELECT
    city,
    hour_band,
    COUNT(*) AS night_orders,
    ROUND(SUM(gmv) / COUNT(*), 2) AS avg_gmv,
    ROUND(SUM(delivery_fee) / COUNT(*), 2) AS avg_fee,
    ROUND(SUM(cm_before_store_opt_a) / COUNT(*), 2) AS cm_before_store,
    ROUND(SUM(night_store_cost_allocated) / COUNT(*), 2) AS avg_store_cost_per_ord_alloc,
    ROUND(SUM(cm_opt_a) / COUNT(*), 2) AS cm_after_store_per_ord_alloc,
    -- Equal-per-hour sensitivity (4 night stores x 56 nights x 575/hr = 128,800 per city-hour)
    ROUND((4.0 * 56.0 * (2300.0 / 4.0)) / COUNT(*), 2) AS store_cost_equal_hr_sens,
    ROUND(SUM(cm_before_store_opt_a) / COUNT(*) - (4.0 * 56.0 * (2300.0 / 4.0)) / COUNT(*), 2) AS cm_after_store_equal_hr_sens
FROM order_economics
WHERE since_launch = true AND is_night = true
GROUP BY city, hour_band
ORDER BY city, hour_band;

-- 3. Fixed store-cost allocation breakdown by experiment group
SELECT
    experiment_group,
    COUNT(*) AS night_orders,
    ROUND(SUM(cm_before_store_opt_a), 2) AS total_cm_before_store,
    ROUND(AVG(cm_before_store_opt_a), 2) AS cm_before_store_per_order,
    ROUND(SUM(night_store_cost_allocated), 2) AS allocated_fixed_store_cost,
    ROUND(SUM(cm_opt_a), 2) AS allocated_cm_after_store
FROM order_economics
WHERE since_launch = true AND is_night = true
GROUP BY experiment_group
ORDER BY experiment_group DESC;
