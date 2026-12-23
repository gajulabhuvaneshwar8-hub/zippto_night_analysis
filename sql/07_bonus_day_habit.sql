-- =============================================================================
-- 07_bonus_day_habit.sql
-- Bonus 1 (read-only on clean_orders / order_economics):
-- Compares daytime orders per customer-week BEFORE launch (Weeks 1-8) vs
-- AFTER launch (Weeks 9-16) for night users (>=1 night order since launch)
-- vs other customers (all 42,000 assigned users included).
-- =============================================================================

-- Query 1: Customer-level panel (1 row per customer, all 42,000 customers)
WITH night_users AS (
    SELECT DISTINCT customer_id
    FROM clean_orders
    WHERE since_launch = true AND is_night = true
),
pre_day AS (
    SELECT customer_id, COUNT(*) AS pre_day_orders
    FROM clean_orders
    WHERE since_launch = false AND is_night = false
    GROUP BY customer_id
),
post_day AS (
    SELECT customer_id, COUNT(*) AS post_day_orders
    FROM clean_orders
    WHERE since_launch = true AND is_night = false
    GROUP BY customer_id
)
SELECT
    e.customer_id,
    e.experiment_group,
    CASE WHEN nu.customer_id IS NOT NULL THEN 1 ELSE 0 END AS is_night_user,
    COALESCE(pre.pre_day_orders, 0) AS pre_day_orders,
    COALESCE(post.post_day_orders, 0) AS post_day_orders,
    COALESCE(pre.pre_day_orders, 0) / 8.0 AS pre_day_per_wk,
    COALESCE(post.post_day_orders, 0) / 8.0 AS post_day_per_wk,
    (COALESCE(post.post_day_orders, 0) - COALESCE(pre.pre_day_orders, 0)) / 8.0 AS delta_day_per_wk
FROM raw_experiment e
LEFT JOIN night_users nu ON e.customer_id = nu.customer_id
LEFT JOIN pre_day pre ON e.customer_id = pre.customer_id
LEFT JOIN post_day post ON e.customer_id = post.customer_id;

-- Query 2: Weekly daytime orders per customer (for parallel-trends visual check)
WITH night_users AS (
    SELECT DISTINCT customer_id
    FROM clean_orders
    WHERE since_launch = true AND is_night = true
),
user_grp AS (
    SELECT
        e.customer_id,
        CASE WHEN nu.customer_id IS NOT NULL THEN 'Night users' ELSE 'Other customers' END AS user_type
    FROM raw_experiment e
    LEFT JOIN night_users nu ON e.customer_id = nu.customer_id
),
grp_sizes AS (
    SELECT user_type, COUNT(*) AS n_users
    FROM user_grp
    GROUP BY user_type
),
wk_day AS (
    SELECT
        u.user_type,
        c.week,
        COUNT(*) AS day_orders
    FROM user_grp u
    JOIN clean_orders c
        ON u.customer_id = c.customer_id
       AND c.is_night = false
    GROUP BY u.user_type, c.week
)
SELECT
    w.week,
    w.user_type,
    g.n_users,
    w.day_orders,
    ROUND(w.day_orders::DOUBLE / g.n_users, 5) AS day_orders_per_user
FROM wk_day w
JOIN grp_sizes g ON w.user_type = g.user_type
ORDER BY w.week, w.user_type;
