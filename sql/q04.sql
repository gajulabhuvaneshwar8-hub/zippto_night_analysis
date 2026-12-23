-- Q4: Average order value (GMV, NOT net GMV) of night and day orders since launch.
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
    COUNT(*) AS orders,
    ROUND(SUM(gmv), 2) AS total_gmv,
    ROUND(SUM(gmv) / COUNT(*), 2) AS aov_gmv
FROM clean_orders
WHERE since_launch = true
GROUP BY is_night
ORDER BY is_night DESC;
