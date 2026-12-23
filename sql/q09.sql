-- Q9: Refund rate (refunded GMV / GMV, total/total) for night and day since launch.
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
    COUNT(*) AS orders,
    SUM(CASE WHEN refund_amount > 0 THEN 1 ELSE 0 END) AS refunded_orders,
    ROUND(SUM(refund_amount), 2) AS total_refund_gmv,
    ROUND(SUM(gmv), 2) AS total_gmv,
    ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 4) AS refund_rate_pct
FROM clean_orders
WHERE since_launch = true
GROUP BY is_night
ORDER BY is_night DESC;
