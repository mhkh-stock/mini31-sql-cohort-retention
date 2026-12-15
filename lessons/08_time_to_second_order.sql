-- Lesson 8: time to second completed order (ROW_NUMBER per customer).
-- "No second order yet" mixes true one-and-done customers with recent
-- customers who simply have not had time yet -- right-censoring again.
-- Read the bucket shares among repeaters for speed, and use mature
-- cohorts (Lesson 7) for the honest never-repeat share.
WITH ranked AS (
    SELECT customer_id, order_date,
           ROW_NUMBER() OVER (PARTITION BY customer_id
                              ORDER BY order_date, order_id) AS rn,
           MIN(order_date) OVER (PARTITION BY customer_id)
               AS first_date
    FROM v_completed_orders
),
second AS (
    SELECT customer_id,
           CAST(julianday(order_date) - julianday(first_date) AS INTEGER)
               AS days_to_second
    FROM ranked WHERE rn = 2
),
buckets AS (
    SELECT CASE
               WHEN days_to_second <= 7   THEN '0-7 days'
               WHEN days_to_second <= 30  THEN '8-30 days'
               WHEN days_to_second <= 60  THEN '31-60 days'
               WHEN days_to_second <= 90  THEN '61-90 days'
               WHEN days_to_second <= 180 THEN '91-180 days'
               WHEN days_to_second <= 365 THEN '181-365 days'
               ELSE 'over 365 days' END AS bucket,
           CASE
               WHEN days_to_second <= 7   THEN 1
               WHEN days_to_second <= 30  THEN 2
               WHEN days_to_second <= 60  THEN 3
               WHEN days_to_second <= 90  THEN 4
               WHEN days_to_second <= 180 THEN 5
               WHEN days_to_second <= 365 THEN 6
               ELSE 7 END AS bucket_order
    FROM second
)
SELECT bucket_order, bucket, COUNT(*) AS customers,
       ROUND(100.0 * COUNT(*)
             / (SELECT COUNT(*) FROM v_customer_cohort), 2)
           AS pct_of_all_cohort_customers,
       ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM second), 2)
           AS pct_of_repeaters
FROM buckets GROUP BY bucket_order, bucket
UNION ALL
SELECT 8, 'No second order yet',
       (SELECT COUNT(*) FROM v_customer_cohort)
         - (SELECT COUNT(*) FROM second),
       ROUND(100.0 * ((SELECT COUNT(*) FROM v_customer_cohort)
                      - (SELECT COUNT(*) FROM second))
             / (SELECT COUNT(*) FROM v_customer_cohort), 2),
       NULL
ORDER BY bucket_order;
