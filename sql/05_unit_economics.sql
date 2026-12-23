-- =============================================================================
-- 05_unit_economics.sql
-- Phase 3 (M2): Unit Economics & Margin Waterfall (Option A primary)
-- All queries read strictly from order_economics & store_night_calendar
-- (derived from clean_orders).
-- =============================================================================

-- 1. Q8 sensitivity: among customers with >=1 night order since launch,
--    what % placed >=2 orders OF ANY KIND (night or day) since launch?
WITH night_custs AS (
    SELECT DISTINCT customer_id
    FROM clean_orders
    WHERE since_launch = true AND is_night = true
),
cust_all_orders AS (
    SELECT
        nc.customer_id,
        COUNT(*) AS total_orders_since_launch,
        SUM(CASE WHEN c.is_night THEN 1 ELSE 0 END) AS night_orders_since_launch
    FROM night_custs nc
    JOIN clean_orders c
        ON nc.customer_id = c.customer_id
       AND c.since_launch = true
    GROUP BY nc.customer_id
)
SELECT
    COUNT(*) AS night_customers,
    SUM(CASE WHEN night_orders_since_launch >= 2 THEN 1 ELSE 0 END) AS repeat_2plus_night,
    ROUND(100.0 * SUM(CASE WHEN night_orders_since_launch >= 2 THEN 1 ELSE 0 END) / COUNT(*), 2) AS pct_repeat_2plus_night,
    SUM(CASE WHEN total_orders_since_launch >= 2 THEN 1 ELSE 0 END) AS repeat_2plus_any,
    ROUND(100.0 * SUM(CASE WHEN total_orders_since_launch >= 2 THEN 1 ELSE 0 END) / COUNT(*), 2) AS pct_repeat_2plus_any
FROM cust_all_orders;

-- 2. Margin waterfall per order by HOUR BAND (since launch, Option A)
-- Note: For night hour bands, night_store_cost_allocated spreads each
-- store-night's ₹2,300 evenly over that store-night's orders.
-- We ALSO show store cost if split evenly per open hour (₹2,300 / 4 = ₹575/store-hour)
-- so you can see whether late-night hours (e.g. 03-04) justify staying open.
WITH band_stats AS (
    SELECT
        is_night,
        hour_band,
        COUNT(*) AS orders,
        ROUND(SUM(gmv) / COUNT(*), 2) AS avg_gmv,
        ROUND(SUM(discount) / COUNT(*), 2) AS avg_discount,
        ROUND(SUM(0.22 * (gmv - discount)) / COUNT(*), 2) AS goods_margin_22pct,
        ROUND(SUM(delivery_fee) / COUNT(*), 2) AS avg_delivery_fee,
        ROUND(SUM(net_rev_opt_a) / COUNT(*), 2) AS avg_net_rev,
        ROUND(SUM(rider_cost) / COUNT(*), 2) AS avg_rider_cost,
        ROUND(SUM(packaging_cost) / COUNT(*), 2) AS avg_packaging,
        ROUND(SUM(cm_before_store_opt_a) / COUNT(*), 2) AS cm_before_store,
        ROUND(SUM(night_store_cost_allocated) / COUNT(*), 2) AS avg_store_cost_per_order_alloc,
        ROUND(SUM(cm_opt_a) / COUNT(*), 2) AS cm_after_store_per_order_alloc,
        -- Equal-per-hour alternative: 16 stores x 56 nights x (2300/4) = 515,200 per night hour
        ROUND(CASE WHEN is_night THEN (16.0 * 56.0 * (2300.0 / 4.0)) / COUNT(*) ELSE 0.0 END, 2) AS store_cost_equal_hr_alloc,
        ROUND(SUM(cm_before_store_opt_a) / COUNT(*) - CASE WHEN is_night THEN (16.0 * 56.0 * (2300.0 / 4.0)) / COUNT(*) ELSE 0.0 END, 2) AS cm_after_store_equal_hr_alloc
    FROM order_economics
    WHERE since_launch = true
    GROUP BY is_night, hour_band
)
SELECT *
FROM band_stats
ORDER BY hour_band;

-- 3. Margin waterfall per order by CITY (Night vs Day, since launch, Option A)
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
    city,
    COUNT(*) AS orders,
    ROUND(SUM(gmv) / COUNT(*), 2) AS avg_gmv,
    ROUND(SUM(discount) / COUNT(*), 2) AS avg_discount,
    ROUND(SUM(0.22 * (gmv - discount)) / COUNT(*), 2) AS goods_margin_22pct,
    ROUND(SUM(delivery_fee) / COUNT(*), 2) AS avg_delivery_fee,
    ROUND(SUM(net_rev_opt_a) / COUNT(*), 2) AS avg_net_rev,
    ROUND(SUM(rider_cost) / COUNT(*), 2) AS avg_rider_cost,
    ROUND(SUM(packaging_cost) / COUNT(*), 2) AS avg_packaging,
    ROUND(SUM(cm_before_store_opt_a) / COUNT(*), 2) AS cm_before_store,
    ROUND(SUM(night_store_cost_allocated) / COUNT(*), 2) AS avg_store_cost,
    ROUND(SUM(cm_opt_a) / COUNT(*), 2) AS cm_after_store,
    ROUND(SUM(cm_opt_a), 2) AS total_cm_inr
FROM order_economics
WHERE since_launch = true
GROUP BY is_night, city
ORDER BY is_night DESC, cm_after_store ASC;

-- 4. Margin waterfall for NIGHT orders by EXPERIMENT GROUP (overall & by city)
SELECT
    experiment_group,
    COUNT(*) AS night_orders,
    ROUND(SUM(gmv) / COUNT(*), 2) AS avg_gmv,
    ROUND(SUM(discount) / COUNT(*), 2) AS avg_discount,
    ROUND(SUM(0.22 * (gmv - discount)) / COUNT(*), 2) AS goods_margin_22pct,
    ROUND(SUM(delivery_fee) / COUNT(*), 2) AS avg_delivery_fee,
    ROUND(SUM(net_rev_opt_a) / COUNT(*), 2) AS avg_net_rev,
    ROUND(SUM(rider_cost) / COUNT(*), 2) AS avg_rider_cost,
    ROUND(SUM(packaging_cost) / COUNT(*), 2) AS avg_packaging,
    ROUND(SUM(cm_before_store_opt_a) / COUNT(*), 2) AS cm_before_store,
    ROUND(SUM(night_store_cost_allocated) / COUNT(*), 2) AS avg_store_cost,
    ROUND(SUM(cm_opt_a) / COUNT(*), 2) AS cm_after_store,
    ROUND(SUM(cm_opt_a), 2) AS total_cm_inr
FROM order_economics
WHERE since_launch = true AND is_night = true
GROUP BY experiment_group
ORDER BY experiment_group DESC;

-- 5. Break-even orders per store-night & share of store-nights clearing it (Overall & by City)
WITH city_unit AS (
    SELECT
        city,
        COUNT(*) AS night_orders,
        AVG(cm_before_store_opt_a) AS cm_before_store
    FROM order_economics
    WHERE since_launch = true AND is_night = true
    GROUP BY city
),
overall_unit AS (
    SELECT
        'ALL CITIES' AS city,
        COUNT(*) AS night_orders,
        AVG(cm_before_store_opt_a) AS cm_before_store
    FROM order_economics
    WHERE since_launch = true AND is_night = true
),
units AS (
    SELECT * FROM overall_unit
    UNION ALL
    SELECT * FROM city_unit
),
sn_all AS (
    SELECT 'ALL CITIES' AS city, store_id, night_date, night_orders
    FROM store_night_calendar
    UNION ALL
    SELECT city, store_id, night_date, night_orders
    FROM store_night_calendar
)
SELECT
    u.city,
    ROUND(u.cm_before_store, 2) AS cm_before_store,
    ROUND(2300.0 / u.cm_before_store, 2) AS breakeven_orders_per_store_night,
    COUNT(*) AS store_nights,
    MIN(s.night_orders) AS min_orders,
    CAST(QUANTILE_CONT(s.night_orders, 0.10) AS INT) AS p10_orders,
    CAST(QUANTILE_CONT(s.night_orders, 0.25) AS INT) AS p25_orders,
    ROUND(MEDIAN(s.night_orders), 1) AS median_orders,
    ROUND(AVG(s.night_orders), 2) AS mean_orders,
    CAST(QUANTILE_CONT(s.night_orders, 0.75) AS INT) AS p75_orders,
    CAST(QUANTILE_CONT(s.night_orders, 0.90) AS INT) AS p90_orders,
    MAX(s.night_orders) AS max_orders,
    SUM(CASE WHEN s.night_orders >= (2300.0 / u.cm_before_store) THEN 1 ELSE 0 END) AS store_nights_at_or_above_be,
    ROUND(100.0 * SUM(CASE WHEN s.night_orders >= (2300.0 / u.cm_before_store) THEN 1 ELSE 0 END) / COUNT(*), 2) AS pct_store_nights_clearing_be
FROM units u
JOIN sn_all s ON u.city = s.city
GROUP BY u.city, u.cm_before_store
ORDER BY CASE WHEN u.city = 'ALL CITIES' THEN 0 ELSE 1 END, u.cm_before_store DESC;

-- 6. Night margin by CITY x EXPERIMENT GROUP (free_delivery vs control)
-- Also shows break-even orders/store-night if every order paid ₹25 vs ₹0 fee!
SELECT
    city,
    experiment_group,
    COUNT(*) AS night_orders,
    ROUND(SUM(gmv) / COUNT(*), 2) AS avg_gmv,
    ROUND(SUM(discount) / COUNT(*), 2) AS avg_discount,
    ROUND(SUM(delivery_fee) / COUNT(*), 2) AS avg_fee,
    ROUND(SUM(cm_before_store_opt_a) / COUNT(*), 2) AS cm_before_store,
    ROUND(2300.0 / (SUM(cm_before_store_opt_a) / COUNT(*)), 2) AS breakeven_if_all_like_group,
    ROUND(SUM(night_store_cost_allocated) / COUNT(*), 2) AS avg_store_cost,
    ROUND(SUM(cm_opt_a) / COUNT(*), 2) AS cm_after_store
FROM order_economics
WHERE since_launch = true AND is_night = true
GROUP BY city, experiment_group
ORDER BY city, experiment_group DESC;

-- 7. Pick one real night order (with discount/promo or typical basket) for hand calculation
SELECT
    o.order_id,
    o.store_id,
    o.city,
    o.ordered_at_ist,
    o.hour_ist,
    o.experiment_group,
    o.promo_code,
    o.gmv,
    o.discount,
    o.delivery_fee,
    o.refund_amount,
    o.rider_cost,
    o.packaging_cost,
    snc.night_orders AS orders_in_this_store_night,
    ROUND(snc.store_night_cost, 2) AS store_night_cost,
    ROUND(o.night_store_cost_allocated, 4) AS allocated_store_cost,
    ROUND(o.net_rev_opt_a, 4) AS net_rev_opt_a,
    ROUND(o.cm_before_store_opt_a, 4) AS cm_before_store,
    ROUND(o.cm_opt_a, 4) AS cm_opt_a
FROM order_economics o
JOIN store_night_calendar snc
    ON o.store_id = snc.store_id
   AND o.order_date = snc.night_date
WHERE o.since_launch = true
  AND o.is_night = true
  AND o.promo_code = 'NIGHT15'
  AND o.experiment_group = 'control'
  AND o.refund_amount = 0
  AND snc.night_orders BETWEEN 25 AND 40
ORDER BY o.ordered_at_ist
LIMIT 1;
