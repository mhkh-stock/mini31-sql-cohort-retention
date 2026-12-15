-- Lesson 4: retention triangle in PERCENT of cohort size.
-- Offset 0 is 100% by definition (the cohort is defined by ordering
-- that month) -- it is not an achievement. Read DOWN a column to
-- compare cohorts at the same age; read ACROSS a row for one
-- cohort's decay. Blank/absent cells are right-censored, not zero.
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
       ROUND(100.0 * COALESCE(a.active_customers, 0) / sp.cohort_size, 2)
           AS retention_pct
FROM spine sp
LEFT JOIN v_cohort_activity a
  ON a.cohort_month = sp.cohort_month
 AND a.month_offset = sp.month_offset
ORDER BY sp.cohort_month, sp.month_offset;
