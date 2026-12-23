-- Q2: Net GMV (GMV minus refunds) by city since launch, ranked highest to lowest.
SELECT
    RANK() OVER (ORDER BY SUM(net_gmv) DESC) AS city_rank,
    city,
    COUNT(*) AS orders,
    ROUND(SUM(gmv), 2) AS gross_gmv,
    ROUND(SUM(refund_amount), 2) AS refunds,
    ROUND(SUM(net_gmv), 2) AS net_gmv
FROM clean_orders
WHERE since_launch = true
GROUP BY city
ORDER BY city_rank;
