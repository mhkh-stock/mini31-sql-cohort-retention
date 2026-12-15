-- Lesson 3: retention triangle in COUNTS (long form).
-- The spine generates only observable cells, so the Dec 2025 cohort
-- has exactly one row (offset 0) and no fake zeros beyond the window.
-- A real zero (observable month, nobody returned) DOES appear.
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
       printf('%04d-%02d', (sp.cohort_index + sp.month_offset - 1) / 12,
              sp.cohort_index + sp.month_offset
              - ((sp.cohort_index + sp.month_offset - 1) / 12) * 12)
           AS calendar_month,
       COALESCE(a.active_customers, 0) AS active_customers
FROM spine sp
LEFT JOIN v_cohort_activity a
  ON a.cohort_month = sp.cohort_month
 AND a.month_offset = sp.month_offset
ORDER BY sp.cohort_month, sp.month_offset;
