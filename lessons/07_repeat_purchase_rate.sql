-- Lesson 7: repeat-purchase rate per cohort. "Repeat" = a second
-- COMPLETED order ever (even in the cohort month); "retained beyond
-- month 0" = active in some later month. Recent cohorts look worse
-- mechanically -- they have had less time -- so months_observable
-- and the mature-only total row are part of the answer, not decoration.
WITH per_customer AS (
    SELECT cc.cohort_month, cc.cohort_index, cc.customer_id,
           COUNT(o.order_id) AS completed_orders,
           MAX(CASE WHEN o.month_index > cc.cohort_index
                    THEN 1 ELSE 0 END) AS active_after_month0
    FROM v_customer_cohort cc
    JOIN v_completed_orders o ON o.customer_id = cc.customer_id
    GROUP BY cc.cohort_month, cc.cohort_index, cc.customer_id
),
by_cohort AS (
    SELECT cohort_month, cohort_index, COUNT(*) AS customers,
           SUM(CASE WHEN completed_orders >= 2 THEN 1 ELSE 0 END)
               AS repeat_customers,
           SUM(active_after_month0) AS retained_beyond_month0
    FROM per_customer GROUP BY cohort_month, cohort_index
),
max_idx AS (SELECT MAX(month_index) AS m FROM v_completed_orders)
SELECT b.cohort_month, b.customers, b.repeat_customers,
       ROUND(100.0 * b.repeat_customers / b.customers, 2)
           AS repeat_purchase_rate_pct,
       b.retained_beyond_month0,
       ROUND(100.0 * b.retained_beyond_month0 / b.customers, 2)
           AS retained_beyond_month0_pct,
       (SELECT m FROM max_idx) - b.cohort_index AS months_observable
FROM by_cohort b
UNION ALL
SELECT 'ALL cohorts', SUM(customers), SUM(repeat_customers),
       ROUND(100.0 * SUM(repeat_customers) / SUM(customers), 2),
       SUM(retained_beyond_month0),
       ROUND(100.0 * SUM(retained_beyond_month0) / SUM(customers), 2),
       NULL
FROM by_cohort
UNION ALL
SELECT 'ALL mature cohorts (6+ months observable)',
       SUM(customers), SUM(repeat_customers),
       ROUND(100.0 * SUM(repeat_customers) / SUM(customers), 2),
       SUM(retained_beyond_month0),
       ROUND(100.0 * SUM(retained_beyond_month0) / SUM(customers), 2),
       NULL
FROM by_cohort, max_idx
WHERE max_idx.m - cohort_index >= 6
HAVING COUNT(*) > 0
ORDER BY cohort_month;
