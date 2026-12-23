-- =============================================================================
-- verify_independent.sql
-- Second, independent SQL queries for Q1, Q6, Q7, Q11, and Q12.
-- Each query uses a genuinely different computation path to cross-check Q-files.
-- =============================================================================

-- V_Q1: Independent delivered order count straight from raw_orders via COUNT(DISTINCT)
SELECT
    COUNT(DISTINCT order_id) AS q1_independent
FROM raw_orders
WHERE is_test = false
  AND status = 'DELIVERED'
  AND RIGHT(order_id, 2) <> '-R';

-- V_Q6: Independent margin per order via row-level AVG(cm_opt_a/b/c) on order_economics
-- (uses per-order allocated store cost instead of total calendar sum / total orders)
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
    COUNT(*) AS orders,
    ROUND(AVG(cm_opt_a), 2) AS cm_opt_a_indep,
    ROUND(AVG(cm_opt_b), 2) AS cm_opt_b_indep,
    ROUND(AVG(cm_opt_c), 2) AS cm_opt_c_indep,
    ROUND(SUM(night_store_cost_allocated), 2) AS sum_allocated_store_cost
FROM order_economics
WHERE since_launch = true
GROUP BY is_night
ORDER BY is_night DESC;

-- V_Q7: Independent city night margin via row-level AVG(cm_opt_a/b/c)
SELECT
    city,
    COUNT(*) AS night_orders,
    ROUND(SUM(night_store_cost_allocated), 2) AS sum_allocated_store_cost,
    ROUND(AVG(cm_opt_a), 2) AS cm_opt_a_indep,
    ROUND(AVG(cm_opt_b), 2) AS cm_opt_b_indep,
    ROUND(AVG(cm_opt_c), 2) AS cm_opt_c_indep
FROM order_economics
WHERE since_launch = true AND is_night = true
GROUP BY city
ORDER BY cm_opt_a_indep ASC;

-- V_Q11: Independent UTC count using regexp_matches on ISO-8601 UTC pattern
SELECT
    COUNT(*) FILTER (WHERE regexp_matches(created_at, '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')) AS q11_independent
FROM raw_orders;

-- V_Q12: Independent experiment orders/user starting from per-user LEFT JOIN (0 for non-buyers)
WITH user_orders AS (
    SELECT
        e.customer_id,
        e.experiment_group,
        COUNT(c.order_id) AS n_night_orders
    FROM raw_experiment e
    LEFT JOIN clean_orders c
        ON e.customer_id = c.customer_id
       AND c.since_launch = true
       AND c.is_night = true
    GROUP BY e.customer_id, e.experiment_group
)
SELECT
    experiment_group,
    COUNT(*) AS assigned_users,
    SUM(n_night_orders) AS night_orders,
    ROUND(AVG(n_night_orders), 6) AS night_orders_per_user_indep
FROM user_orders
GROUP BY experiment_group
ORDER BY experiment_group DESC;
