-- =============================================================================
-- 06_experiment.sql
-- Phase 4 (M4): Builds user-level table for ALL 42,000 assigned users
-- (including zero-order users) so every randomisation check, t-test,
-- bootstrap CI, and counterfactual uses exact ITT denominators.
-- =============================================================================

CREATE OR REPLACE TABLE user_experiment_table AS
WITH pre_launch AS (
    SELECT
        customer_id,
        COUNT(*) AS pre_orders,
        SUM(CASE WHEN NOT is_night THEN 1 ELSE 0 END) AS pre_day_orders,
        SUM(gmv) AS pre_gmv,
        SUM(cm_before_store_opt_a) AS pre_cm_before_store,
        SUM(CASE WHEN on_time THEN 1 ELSE 0 END) AS pre_on_time_orders
    FROM order_economics
    WHERE since_launch = false
    GROUP BY customer_id
),
post_night AS (
    SELECT
        customer_id,
        COUNT(*) AS post_night_orders,
        SUM(gmv) AS post_night_gmv,
        SUM(discount) AS post_night_discount,
        SUM(delivery_fee) AS post_night_fee,
        SUM(refund_amount) AS post_night_refund,
        SUM(cm_before_store_opt_a) AS post_night_cm_before_store,
        SUM(CASE WHEN on_time THEN 1 ELSE 0 END) AS post_night_on_time_orders
    FROM order_economics
    WHERE since_launch = true AND is_night = true
    GROUP BY customer_id
),
post_day AS (
    SELECT
        customer_id,
        COUNT(*) AS post_day_orders,
        SUM(gmv) AS post_day_gmv,
        SUM(cm_before_store_opt_a) AS post_day_cm_before_store
    FROM order_economics
    WHERE since_launch = true AND is_night = false
    GROUP BY customer_id
)
SELECT
    e.customer_id,
    e.experiment_group,
    e.assigned_at,
    c.city,
    c.signup_date,
    DATE_DIFF('day', CAST(c.signup_date AS DATE), DATE '2026-09-28') AS tenure_days,
    -- Pre-launch (weeks 1-8)
    COALESCE(pre.pre_orders, 0) AS pre_orders,
    COALESCE(pre.pre_day_orders, 0) AS pre_day_orders,
    COALESCE(pre.pre_gmv, 0.0) AS pre_gmv,
    COALESCE(pre.pre_cm_before_store, 0.0) AS pre_cm_before_store,
    COALESCE(pre.pre_on_time_orders, 0) AS pre_on_time_orders,
    -- Post-launch NIGHT (weeks 9-16)
    COALESCE(pn.post_night_orders, 0) AS post_night_orders,
    CASE WHEN COALESCE(pn.post_night_orders, 0) >= 1 THEN 1 ELSE 0 END AS converted_night,
    COALESCE(pn.post_night_gmv, 0.0) AS post_night_gmv,
    COALESCE(pn.post_night_discount, 0.0) AS post_night_discount,
    COALESCE(pn.post_night_fee, 0.0) AS post_night_fee,
    COALESCE(pn.post_night_refund, 0.0) AS post_night_refund,
    COALESCE(pn.post_night_cm_before_store, 0.0) AS post_night_cm_before_store,
    COALESCE(pn.post_night_on_time_orders, 0) AS post_night_on_time_orders,
    -- Post-launch DAY (weeks 9-16, cannibalisation check)
    COALESCE(pd.post_day_orders, 0) AS post_day_orders,
    COALESCE(pd.post_day_gmv, 0.0) AS post_day_gmv,
    COALESCE(pd.post_day_cm_before_store, 0.0) AS post_day_cm_before_store,
    -- Total post-launch pre-store margin (night + day)
    COALESCE(pn.post_night_cm_before_store, 0.0) + COALESCE(pd.post_day_cm_before_store, 0.0) AS post_total_cm_before_store
FROM raw_experiment e
JOIN raw_customers c
    ON e.customer_id = c.customer_id
LEFT JOIN pre_launch pre
    ON e.customer_id = pre.customer_id
LEFT JOIN post_night pn
    ON e.customer_id = pn.customer_id
LEFT JOIN post_day pd
    ON e.customer_id = pd.customer_id;

-- Weekly night orders per user (for novelty check)
CREATE OR REPLACE TABLE weekly_experiment_orders AS
WITH weeks AS (
    SELECT DISTINCT week
    FROM clean_orders
    WHERE since_launch = true
),
user_weeks AS (
    SELECT
        e.customer_id,
        e.experiment_group,
        w.week
    FROM raw_experiment e
    CROSS JOIN weeks w
),
ord AS (
    SELECT
        customer_id,
        week,
        COUNT(*) AS night_orders,
        SUM(cm_before_store_opt_a) AS night_cm_before_store
    FROM order_economics
    WHERE since_launch = true AND is_night = true
    GROUP BY customer_id, week
)
SELECT
    uw.week,
    uw.experiment_group,
    uw.customer_id,
    COALESCE(o.night_orders, 0) AS night_orders,
    CASE WHEN COALESCE(o.night_orders, 0) >= 1 THEN 1 ELSE 0 END AS converted_night,
    COALESCE(o.night_cm_before_store, 0.0) AS night_cm_before_store
FROM user_weeks uw
LEFT JOIN ord o
    ON uw.customer_id = o.customer_id
   AND uw.week = o.week;
