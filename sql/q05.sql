-- Q5: On-time % (delivered_minutes <= promised_minutes) for night and day since launch.
-- Also shows strict '<' as a sensitivity.
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
    COUNT(*) AS orders,
    SUM(CASE WHEN on_time THEN 1 ELSE 0 END) AS on_time_orders_le,
    ROUND(100.0 * SUM(CASE WHEN on_time THEN 1 ELSE 0 END) / COUNT(*), 2) AS on_time_pct_le,
    SUM(CASE WHEN delivered_minutes < promised_minutes THEN 1 ELSE 0 END) AS on_time_orders_lt,
    ROUND(100.0 * SUM(CASE WHEN delivered_minutes < promised_minutes THEN 1 ELSE 0 END) / COUNT(*), 2) AS on_time_pct_lt,
    SUM(CASE WHEN delivered_minutes = promised_minutes THEN 1 ELSE 0 END) AS exact_ties
FROM clean_orders
WHERE since_launch = true
GROUP BY is_night
ORDER BY is_night DESC;
