-- Lesson 6: cumulative LTV per cohort customer (window SUM over the
-- triangle). This is a MEAN: one bulk buyer can bend a whole cohort's
-- curve (watch Sep 2024 jump at offset 2). Lesson 9 adds the median.
-- Compare cohorts only at offsets all of them have reached.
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
,
cells AS (
    SELECT sp.cohort_month, sp.cohort_size, sp.month_offset,
           COALESCE(a.revenue_pkr, 0) AS revenue_pkr
    FROM spine sp
    LEFT JOIN v_cohort_activity a
      ON a.cohort_month = sp.cohort_month
     AND a.month_offset = sp.month_offset
)
SELECT cohort_month, cohort_size, month_offset, revenue_pkr,
       SUM(revenue_pkr) OVER (PARTITION BY cohort_month
                              ORDER BY month_offset)
           AS cumulative_revenue_pkr,
       ROUND(1.0 * SUM(revenue_pkr) OVER (PARTITION BY cohort_month
                                          ORDER BY month_offset)
             / cohort_size, 2) AS cumulative_ltv_per_customer_pkr
FROM cells
ORDER BY cohort_month, month_offset;
