-- Lesson 9: cohort quality, fairly compared. Two cuts: era (the
-- cohort window split into thirds: early / middle / recent) and
-- acquisition channel. Every retention rate uses ONLY customers
-- whose cohort could actually reach that offset, and the
-- observable denominator for EACH offset is shown next to it --
-- a recent-era m3 rate, for example, rests only on the recent
-- cohorts old enough to reach month 3. LTV is shown both to-date
-- (censoring-flattered for old cohorts, bulk-buyer-flattered for
-- Sep 2024) and for the first 4 months only (same-age comparison,
-- denominator = observable_for_m3), as mean AND median so the one
-- bulk buyer cannot hide.
WITH bounds AS (
    SELECT MIN(cohort_index) AS lo, MAX(cohort_index) AS hi,
           (MAX(cohort_index) - MIN(cohort_index) + 3) / 3 AS width
    FROM v_cohort_sizes
),
era_of AS (
    -- era number 0/1/2 plus a label built from its month range,
    -- e.g. 'Early (Jul-Dec 2024)' on the SAMPLE window
    SELECT e.era_no,
           CASE e.era_no WHEN 0 THEN 'Early' WHEN 1 THEN 'Middle'
                         ELSE 'Recent' END
           || ' (' || CASE
               WHEN (e.start_idx - 1) / 12 = (e.end_idx - 1) / 12
               THEN printf('%s-%s %d',
                    CASE e.start_idx - ((e.start_idx - 1) / 12) * 12
                        WHEN 1 THEN 'Jan' WHEN 2 THEN 'Feb'
                        WHEN 3 THEN 'Mar' WHEN 4 THEN 'Apr'
                        WHEN 5 THEN 'May' WHEN 6 THEN 'Jun'
                        WHEN 7 THEN 'Jul' WHEN 8 THEN 'Aug'
                        WHEN 9 THEN 'Sep' WHEN 10 THEN 'Oct'
                        WHEN 11 THEN 'Nov' ELSE 'Dec' END,
                    CASE e.end_idx - ((e.end_idx - 1) / 12) * 12
                        WHEN 1 THEN 'Jan' WHEN 2 THEN 'Feb'
                        WHEN 3 THEN 'Mar' WHEN 4 THEN 'Apr'
                        WHEN 5 THEN 'May' WHEN 6 THEN 'Jun'
                        WHEN 7 THEN 'Jul' WHEN 8 THEN 'Aug'
                        WHEN 9 THEN 'Sep' WHEN 10 THEN 'Oct'
                        WHEN 11 THEN 'Nov' ELSE 'Dec' END,
                    (e.start_idx - 1) / 12)
               ELSE printf('%s %d-%s %d',
                    CASE e.start_idx - ((e.start_idx - 1) / 12) * 12
                        WHEN 1 THEN 'Jan' WHEN 2 THEN 'Feb'
                        WHEN 3 THEN 'Mar' WHEN 4 THEN 'Apr'
                        WHEN 5 THEN 'May' WHEN 6 THEN 'Jun'
                        WHEN 7 THEN 'Jul' WHEN 8 THEN 'Aug'
                        WHEN 9 THEN 'Sep' WHEN 10 THEN 'Oct'
                        WHEN 11 THEN 'Nov' ELSE 'Dec' END,
                    (e.start_idx - 1) / 12,
                    CASE e.end_idx - ((e.end_idx - 1) / 12) * 12
                        WHEN 1 THEN 'Jan' WHEN 2 THEN 'Feb'
                        WHEN 3 THEN 'Mar' WHEN 4 THEN 'Apr'
                        WHEN 5 THEN 'May' WHEN 6 THEN 'Jun'
                        WHEN 7 THEN 'Jul' WHEN 8 THEN 'Aug'
                        WHEN 9 THEN 'Sep' WHEN 10 THEN 'Oct'
                        WHEN 11 THEN 'Nov' ELSE 'Dec' END,
                    (e.end_idx - 1) / 12)
               END || ')' AS era_label
    FROM (SELECT 0 AS era_no, lo AS start_idx,
                 MIN(lo + width - 1, hi) AS end_idx FROM bounds
          UNION ALL
          SELECT 1, lo + width, MIN(lo + 2 * width - 1, hi) FROM bounds
          UNION ALL
          SELECT 2, lo + 2 * width, hi FROM bounds) e
    WHERE e.start_idx <= e.end_idx
),
per_customer AS (
    SELECT cc.customer_id, cc.cohort_index, cc.acquisition_channel,
           (SELECT era_label FROM era_of
             WHERE era_no = MIN(2, (cc.cohort_index
                   - (SELECT lo FROM bounds))
                   / (SELECT width FROM bounds))) AS era,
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
       SUM(CASE WHEN s.cohort_index + 3 <= (SELECT m FROM max_idx)
                THEN 1 ELSE 0 END) AS observable_for_m3,
       ROUND(100.0 * SUM(CASE WHEN s.cohort_index + 3
                                   <= (SELECT m FROM max_idx)
                              THEN s.active_m3 ELSE 0 END)
             / NULLIF(SUM(CASE WHEN s.cohort_index + 3
                                    <= (SELECT m FROM max_idx)
                               THEN 1 ELSE 0 END), 0), 2)
           AS retention_m3_pct,
       SUM(CASE WHEN s.cohort_index + 6 <= (SELECT m FROM max_idx)
                THEN 1 ELSE 0 END) AS observable_for_m6,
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
         CASE WHEN s.segment LIKE 'Early%' THEN 0
              WHEN s.segment LIKE 'Middle%' THEN 1
              WHEN s.segment LIKE 'Recent%' THEN 2
              ELSE 3 END,
         retention_m3_pct DESC;
