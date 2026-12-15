-- Lesson 5: revenue per cohort-month. Two denominators, two stories:
-- per COHORT customer (everyone acquired, retained or not) is the
-- honest unit-economics view; per ACTIVE customer flatters cohorts
-- whose small spenders churned away. Cancelled/Refunded revenue is
-- excluded everywhere (completed orders only).
WITH RECURSIVE offsets(n) AS (
    -- every offset the window can show: first cohort to last month
    SELECT 0 UNION ALL SELECT n + 1 FROM offsets
    WHERE n < (SELECT MAX(month_index) FROM v_completed_orders)
              - (SELECT MIN(cohort_index) FROM v_cohort_sizes)
),
spine AS (
    -- every OBSERVABLE (cohort, offset) cell; censored cells excluded
    SELECT s.cohort_month, s.cohort_index, s.cohort_size, o.n AS month_offset
    FROM v_cohort_sizes s
    CROSS JOIN offsets o
    WHERE s.cohort_index + o.n
          <= (SELECT MAX(month_index) FROM v_completed_orders)
)
SELECT sp.cohort_month, sp.cohort_size, sp.month_offset,
       COALESCE(a.active_customers, 0) AS active_customers,
       COALESCE(a.orders, 0) AS completed_orders,
       COALESCE(a.revenue_pkr, 0) AS revenue_pkr,
       ROUND(1.0 * COALESCE(a.revenue_pkr, 0) / sp.cohort_size, 2)
           AS revenue_per_cohort_customer_pkr,
       CASE WHEN COALESCE(a.active_customers, 0) > 0
            THEN ROUND(1.0 * a.revenue_pkr / a.active_customers, 2)
       END AS revenue_per_active_customer_pkr
FROM spine sp
LEFT JOIN v_cohort_activity a
  ON a.cohort_month = sp.cohort_month
 AND a.month_offset = sp.month_offset
ORDER BY sp.cohort_month, sp.month_offset;
