-- Lesson 1: cohort assignment = month of FIRST COMPLETED order.
-- Written from scratch on raw_orders (no views) so the definition is
-- visible: Cancelled/Refunded rows are filtered out BEFORE the MIN,
-- so a cancelled attempt in an earlier month does not pull the
-- cohort earlier. Customers with no completed order get no cohort.
WITH first_completed AS (
    SELECT customer_id, MIN(order_date) AS first_completed_date
    FROM raw_orders
    WHERE status = 'Completed'
    GROUP BY customer_id
),
prior_attempts AS (
    SELECT f.customer_id
    FROM first_completed f
    JOIN raw_orders o
      ON o.customer_id = f.customer_id
     AND o.status IN ('Cancelled', 'Refunded')
     AND o.order_date < f.first_completed_date
    GROUP BY f.customer_id
)
SELECT substr(f.first_completed_date, 1, 7) AS cohort_month,
       COUNT(*) AS customers,
       MIN(f.first_completed_date) AS earliest_first_order,
       MAX(f.first_completed_date) AS latest_first_order,
       SUM(CASE WHEN p.customer_id IS NOT NULL THEN 1 ELSE 0 END)
           AS had_prior_cancelled_or_refunded_attempt
FROM first_completed f
LEFT JOIN prior_attempts p ON p.customer_id = f.customer_id
GROUP BY cohort_month
UNION ALL
SELECT 'none - never completed', COUNT(*), NULL, NULL, NULL
FROM raw_customers c
WHERE NOT EXISTS (SELECT 1 FROM first_completed f
                  WHERE f.customer_id = c.customer_id)
ORDER BY cohort_month;
