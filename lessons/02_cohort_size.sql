-- Lesson 2: cohort size, share, cumulative customers, and the
-- acquisition-channel mix inside each cohort (any channel outside the
-- five named ones lands in other_channels, so the mix always sums to
-- the cohort size). Mar 2025 is the planted
-- promo month: ~2.2x normal size and mostly Promo Campaign signups,
-- which is why its later retention must be read with that mix in mind.
SELECT s.cohort_month,
       s.cohort_size,
       ROUND(100.0 * s.cohort_size
             / (SELECT SUM(cohort_size) FROM v_cohort_sizes), 2)
           AS share_of_all_customers_pct,
       SUM(s.cohort_size) OVER (ORDER BY s.cohort_month)
           AS cumulative_customers,
       SUM(CASE WHEN cc.acquisition_channel = 'Organic'
                THEN 1 ELSE 0 END) AS organic,
       SUM(CASE WHEN cc.acquisition_channel = 'Referral'
                THEN 1 ELSE 0 END) AS referral,
       SUM(CASE WHEN cc.acquisition_channel = 'Paid Search'
                THEN 1 ELSE 0 END) AS paid_search,
       SUM(CASE WHEN cc.acquisition_channel = 'Social'
                THEN 1 ELSE 0 END) AS social,
       SUM(CASE WHEN cc.acquisition_channel = 'Promo Campaign'
                THEN 1 ELSE 0 END) AS promo_campaign,
       SUM(CASE WHEN cc.acquisition_channel NOT IN
                     ('Organic', 'Referral', 'Paid Search', 'Social',
                      'Promo Campaign')
                THEN 1 ELSE 0 END) AS other_channels,
       ROUND(100.0 * SUM(CASE WHEN cc.acquisition_channel
                                   = 'Promo Campaign'
                              THEN 1 ELSE 0 END) / s.cohort_size, 1)
           AS promo_share_pct
FROM v_cohort_sizes s
JOIN v_customer_cohort cc ON cc.cohort_month = s.cohort_month
GROUP BY s.cohort_month, s.cohort_size
ORDER BY s.cohort_month;
