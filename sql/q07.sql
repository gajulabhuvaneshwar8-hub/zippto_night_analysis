-- Q7: Which city has the most negative contribution margin per night order?
-- Uses full calendar store-nights per city (4 night-enabled stores x 56 nights = 224 store-nights).
WITH city_night AS (
    SELECT
        city,
        COUNT(*) AS night_orders,
        SUM(gmv) AS total_gmv,
        SUM(discount) AS total_discount,
        SUM(delivery_fee) AS total_fee,
        SUM(refund_amount) AS total_refund,
        SUM(net_rev_opt_a) AS total_net_rev_a,
        SUM(net_rev_opt_b) AS total_net_rev_b,
        SUM(net_rev_opt_c) AS total_net_rev_c,
        SUM(rider_cost) AS total_rider_cost,
        SUM(packaging_cost) AS total_packaging_cost
    FROM order_economics
    WHERE since_launch = true AND is_night = true
    GROUP BY city
),
city_store_cost AS (
    SELECT
        city,
        COUNT(*) AS store_nights,
        SUM(store_night_cost) AS total_store_cost
    FROM store_night_calendar
    GROUP BY city
)
SELECT
    c.city,
    c.night_orders,
    s.store_nights,
    ROUND(s.total_store_cost, 2) AS total_store_cost,
    ROUND(s.total_store_cost / c.night_orders, 2) AS store_cost_per_order,
    ROUND((c.total_net_rev_a - c.total_rider_cost - c.total_packaging_cost - s.total_store_cost) / c.night_orders, 2) AS cm_per_order_opt_a,
    ROUND((c.total_net_rev_b - c.total_rider_cost - c.total_packaging_cost - s.total_store_cost) / c.night_orders, 2) AS cm_per_order_opt_b,
    ROUND((c.total_net_rev_c - c.total_rider_cost - c.total_packaging_cost - s.total_store_cost) / c.night_orders, 2) AS cm_per_order_opt_c
FROM city_night c
JOIN city_store_cost s ON c.city = s.city
ORDER BY cm_per_order_opt_a ASC;
