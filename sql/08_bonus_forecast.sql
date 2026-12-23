-- =============================================================================
-- 08_bonus_forecast.sql
-- Bonus 2 (read-only on clean_orders / order_economics):
-- Weekly night orders & pre-store margin since launch (Weeks 9-16),
-- separately for free_delivery, control, and total.
-- =============================================================================

SELECT
    week,
    SUM(CASE WHEN experiment_group = 'free_delivery' THEN 1 ELSE 0 END) AS free_delivery_orders,
    SUM(CASE WHEN experiment_group = 'control' THEN 1 ELSE 0 END) AS control_orders,
    COUNT(*) AS total_night_orders,
    ROUND(SUM(CASE WHEN experiment_group = 'free_delivery' THEN cm_before_store_opt_a ELSE 0.0 END), 2) AS free_pre_store_cm,
    ROUND(SUM(CASE WHEN experiment_group = 'control' THEN cm_before_store_opt_a ELSE 0.0 END), 2) AS ctrl_pre_store_cm
FROM order_economics
WHERE since_launch = true AND is_night = true
GROUP BY week
ORDER BY week;
