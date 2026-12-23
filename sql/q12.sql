-- Q12: Experiment — night orders per ASSIGNED user since launch & % lift.
-- Denominator includes ALL assigned users in each group (including zero-order users).
WITH group_users AS (
    SELECT
        experiment_group,
        COUNT(*) AS assigned_users
    FROM raw_experiment
    GROUP BY experiment_group
),
group_night_orders AS (
    SELECT
        experiment_group,
        COUNT(*) AS night_orders
    FROM clean_orders
    WHERE since_launch = true AND is_night = true
    GROUP BY experiment_group
),
summary AS (
    SELECT
        u.experiment_group,
        u.assigned_users,
        COALESCE(o.night_orders, 0) AS night_orders,
        COALESCE(o.night_orders, 0)::DOUBLE / u.assigned_users AS night_orders_per_user
    FROM group_users u
    LEFT JOIN group_night_orders o
        ON u.experiment_group = o.experiment_group
)
SELECT
    experiment_group,
    assigned_users,
    night_orders,
    ROUND(night_orders_per_user, 6) AS night_orders_per_user,
    ROUND(
        100.0 * (
            night_orders_per_user
            / (SELECT night_orders_per_user FROM summary WHERE experiment_group = 'control')
            - 1.0
        ),
        2
    ) AS pct_lift_vs_control
FROM summary
ORDER BY experiment_group DESC;
