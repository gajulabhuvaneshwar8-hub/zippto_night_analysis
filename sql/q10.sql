-- Q10: How many duplicate order rows did we remove?
-- Headline = all duplicate rows removed when deduplicating on order_id (after IST).
SELECT
    COUNT(*) AS total_duplicates_removed,
    SUM(CASE WHEN RIGHT(order_id, 2) <> '-R' AND is_test = false THEN 1 ELSE 0 END) AS non_refund_non_test,
    SUM(CASE WHEN RIGHT(order_id, 2) = '-R' THEN 1 ELSE 0 END) AS refund_dash_r,
    SUM(CASE WHEN is_test = true THEN 1 ELSE 0 END) AS test_rows
FROM audit_removed_duplicates;
