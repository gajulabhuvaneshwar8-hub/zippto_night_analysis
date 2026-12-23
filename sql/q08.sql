-- Q8: Night repeat rate: of customers with >=1 night order since launch,
-- what % placed 2 or more night orders?
WITH per_cust AS (
    SELECT
        customer_id,
        COUNT(*) AS night_orders
    FROM clean_orders
    WHERE since_launch = true AND is_night = true
    GROUP BY customer_id
)
SELECT
    COUNT(*) AS night_customers,
    SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) AS repeat_customers_2plus,
    ROUND(100.0 * SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) / COUNT(*), 2) AS night_repeat_rate_pct
FROM per_cust;
