-- Q6: Contribution margin per order for night and day since launch.
-- Primary = Option A (cost-sheet literal, no refund deduction).
-- Options B (22% margin lost on refunds) and C (full refund deducted) included.
-- Night store cost comes from the full store_night_calendar (16 x 56 = 896 store-nights x 2,300).
WITH period_orders AS (
    SELECT
        is_night,
        COUNT(*) AS orders,
        SUM(net_rev_opt_a) AS total_net_rev_a,
        SUM(net_rev_opt_b) AS total_net_rev_b,
        SUM(net_rev_opt_c) AS total_net_rev_c,
        SUM(rider_cost) AS total_rider_cost,
        SUM(packaging_cost) AS total_packaging_cost
    FROM order_economics
    WHERE since_launch = true
    GROUP BY is_night
),
fixed_night AS (
    SELECT SUM(store_night_cost) AS total_store_cost
    FROM store_night_calendar
)
SELECT
    CASE WHEN p.is_night THEN 'Night' ELSE 'Day' END AS period,
    p.orders,
    ROUND(p.total_net_rev_a / p.orders, 2) AS net_rev_per_order_opt_a,
    ROUND(p.total_rider_cost / p.orders, 2) AS rider_cost_per_order,
    ROUND(p.total_packaging_cost / p.orders, 2) AS packaging_per_order,
    ROUND((CASE WHEN p.is_night THEN f.total_store_cost ELSE 0.0 END) / p.orders, 2) AS store_cost_per_order,
    -- Primary: Option A
    ROUND((p.total_net_rev_a - p.total_rider_cost - p.total_packaging_cost - CASE WHEN p.is_night THEN f.total_store_cost ELSE 0.0 END) / p.orders, 2) AS cm_per_order_opt_a,
    -- Sensitivity: Option B (lose 22% margin on refunded goods)
    ROUND((p.total_net_rev_b - p.total_rider_cost - p.total_packaging_cost - CASE WHEN p.is_night THEN f.total_store_cost ELSE 0.0 END) / p.orders, 2) AS cm_per_order_opt_b,
    -- Sensitivity: Option C (lose 100% of refunded GMV)
    ROUND((p.total_net_rev_c - p.total_rider_cost - p.total_packaging_cost - CASE WHEN p.is_night THEN f.total_store_cost ELSE 0.0 END) / p.orders, 2) AS cm_per_order_opt_c
FROM period_orders p
CROSS JOIN fixed_night f
ORDER BY p.is_night DESC;
