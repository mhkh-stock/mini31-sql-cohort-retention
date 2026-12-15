-- Lesson 9: cohort quality, fairly compared. Two cuts: era (early /
-- middle / recent cohorts) and acquisition channel. Every retention
-- rate uses ONLY customers whose cohort could actually reach that
-- offset (observable denominator), and LTV is shown both to-date
-- (censoring-flattered for old cohorts, bulk-buyer-flattered for
-- Sep 2024) and for the first 4 months only (same-age comparison),
-- as mean AND median so the one bulk buyer cannot hide.
WITH per_customer AS (
    SELECT cc.customer_id, cc.cohort_index, cc.acquisition_channel,
           CASE WHEN cc.cohort_month <= '2024-12'
                    THEN 'Early (Jul-Dec 2024)'
                WHEN cc.cohort_month <= '2025-06'
                    THEN 'Middle (Jan-Jun 2025)'
                ELSE 'Recent (Jul-Dec 2025)' END AS era,
           (SELECT SUM(order_amount_pkr) FROM v_completed_orders o
             WHERE o.customer_id = cc.customer_id) AS ltv_to_date,
           (SELECT COALESCE(SUM(revenue_pkr), 0)
              FROM v_customer_month_activity a
             WHERE a.customer_id = cc.customer_id
               AND a.month_offset <= 3) AS ltv_first_4_months,
           EXISTS (SELECT 1 FROM v_customer_month_activity a
                    WHERE a.customer_id = cc.customer_id
                      AND a.month_offset = 1) AS active_m1,
           EXISTS (SELECT 1 FROM v_customer_month_activity a
                    WHERE a.customer_id = cc.customer_id
                      AND a.month_offset = 3) AS active_m3,
           EXISTS (SELECT 1 FROM v_customer_month_activity a
                    WHERE a.customer_id = cc.customer_id
                      AND a.month_offset = 6) AS active_m6
    FROM v_customer_cohort cc
),
segmented AS (
    SELECT 'era' AS dimension, era AS segment, * FROM per_customer
    UNION ALL
    SELECT 'channel', acquisition_channel, * FROM per_customer
),
ranked AS (
    SELECT dimension, segment, ltv_to_date,
           ROW_NUMBER() OVER (PARTITION BY dimension, segment
                              ORDER BY ltv_to_date) AS rn,
           COUNT(*) OVER (PARTITION BY dimension, segment) AS n
    FROM segmented
),
medians AS (
    SELECT dimension, segment, AVG(ltv_to_date) AS median_ltv
    FROM ranked WHERE rn IN ((n + 1) / 2, (n + 2) / 2)
    GROUP BY dimension, segment
),
max_idx AS (SELECT MAX(month_index) AS m FROM v_completed_orders)
SELECT s.dimension, s.segment, COUNT(*) AS customers,
       SUM(CASE WHEN s.cohort_index + 1 <= (SELECT m FROM max_idx)
                THEN 1 ELSE 0 END) AS observable_for_m1,
       ROUND(100.0 * SUM(CASE WHEN s.cohort_index + 1
                                   <= (SELECT m FROM max_idx)
                              THEN s.active_m1 ELSE 0 END)
             / NULLIF(SUM(CASE WHEN s.cohort_index + 1
                                    <= (SELECT m FROM max_idx)
                               THEN 1 ELSE 0 END), 0), 2)
           AS retention_m1_pct,
       ROUND(100.0 * SUM(CASE WHEN s.cohort_index + 3
                                   <= (SELECT m FROM max_idx)
                              THEN s.active_m3 ELSE 0 END)
             / NULLIF(SUM(CASE WHEN s.cohort_index + 3
                                    <= (SELECT m FROM max_idx)
                               THEN 1 ELSE 0 END), 0), 2)
           AS retention_m3_pct,
       ROUND(100.0 * SUM(CASE WHEN s.cohort_index + 6
                                   <= (SELECT m FROM max_idx)
                              THEN s.active_m6 ELSE 0 END)
             / NULLIF(SUM(CASE WHEN s.cohort_index + 6
                                    <= (SELECT m FROM max_idx)
                               THEN 1 ELSE 0 END), 0), 2)
           AS retention_m6_pct,
       ROUND(AVG(s.ltv_to_date), 2) AS mean_ltv_to_date_pkr,
       ROUND(m.median_ltv, 2) AS median_ltv_to_date_pkr,
       ROUND(1.0 * SUM(CASE WHEN s.cohort_index + 3
                                 <= (SELECT m FROM max_idx)
                            THEN s.ltv_first_4_months ELSE 0 END)
             / NULLIF(SUM(CASE WHEN s.cohort_index + 3
                                    <= (SELECT m FROM max_idx)
                               THEN 1 ELSE 0 END), 0), 2)
           AS mean_ltv_first_4_months_pkr
FROM segmented s
JOIN medians m ON m.dimension = s.dimension AND m.segment = s.segment
GROUP BY s.dimension, s.segment
ORDER BY CASE s.dimension WHEN 'era' THEN 0 ELSE 1 END,
         CASE s.segment
             WHEN 'Early (Jul-Dec 2024)' THEN 0
             WHEN 'Middle (Jan-Jun 2025)' THEN 1
             WHEN 'Recent (Jul-Dec 2025)' THEN 2
             ELSE 3 END,
         retention_m3_pct DESC;
