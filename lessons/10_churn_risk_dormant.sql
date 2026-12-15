-- Lesson 10: churn-risk / dormant slice as of the last day of the
-- last completed-order month (2025-12-31 on the SAMPLE window).
-- Dormant 90d = last COMPLETED order more than 90 days before
-- that date (exactly 90 days ago still counts as active).
-- Trap: recent cohorts CANNOT be 180-day dormant yet, so their low
-- dormant share is arithmetic, not loyalty. The revenue column is
-- the historical completed revenue sitting in dormant customers --
-- the size of the win-back prize, not a forecast.
WITH per_customer AS (
    SELECT cc.cohort_month, cc.cohort_index, cc.customer_id,
           MAX(o.order_date) AS last_completed_date,
           SUM(o.order_amount_pkr) AS ltv_to_date,
           CAST(julianday((SELECT date(
                      printf('%04d-%02d-01',
                             (MAX(month_index) - 1) / 12,
                             MAX(month_index)
                               - ((MAX(month_index) - 1) / 12) * 12),
                      '+1 month', '-1 day')
                    FROM v_completed_orders))
                - julianday(MAX(o.order_date))
                AS INTEGER) AS days_since_last_order
    FROM v_customer_cohort cc
    JOIN v_completed_orders o ON o.customer_id = cc.customer_id
    GROUP BY cc.cohort_month, cc.cohort_index, cc.customer_id
),
max_idx AS (SELECT MAX(month_index) AS m FROM v_completed_orders)
SELECT p.cohort_month, COUNT(*) AS customers,
       (SELECT m FROM max_idx) - p.cohort_index AS months_observable,
       SUM(CASE WHEN p.days_since_last_order <= 90
                THEN 1 ELSE 0 END) AS active_last_90d,
       SUM(CASE WHEN p.days_since_last_order > 90
                THEN 1 ELSE 0 END) AS dormant_90d,
       ROUND(100.0 * SUM(CASE WHEN p.days_since_last_order > 90
                              THEN 1 ELSE 0 END) / COUNT(*), 2)
           AS dormant_90d_pct,
       SUM(CASE WHEN p.days_since_last_order > 180
                THEN 1 ELSE 0 END) AS dormant_180d,
       ROUND(100.0 * SUM(CASE WHEN p.days_since_last_order > 180
                              THEN 1 ELSE 0 END) / COUNT(*), 2)
           AS dormant_180d_pct,
       SUM(CASE WHEN p.days_since_last_order > 180
                THEN p.ltv_to_date ELSE 0 END)
           AS historical_revenue_of_dormant_180d_pkr
FROM per_customer p
GROUP BY p.cohort_month, p.cohort_index
ORDER BY p.cohort_month;
