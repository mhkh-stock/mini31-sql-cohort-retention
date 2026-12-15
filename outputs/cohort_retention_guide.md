# Mini #31 guide — cohort retention in pure SQL

SAMPLE data only (fictional Bannu Bazaar Online). 18 cohort months, 2024-07 to 2025-12, SQLite.

## The definition (one, everywhere)

- Active in a month = at least one **Completed** order that month.
- Cohort = month of the first **Completed** order. Cancelled and
  Refunded orders never create activity, a cohort, or revenue.
- Offset = calendar months since the cohort month (0 = cohort month).
- Cells beyond 2025-12 are **absent** (right-censored), never zero.

## Run it

```bash
pip install -r requirements.txt
python3 src/generate_data.py   # deterministic SAMPLE CSVs (seed 311)
python3 src/build.py           # lessons, charts, guide, summary
python3 src/checks.py          # independent verification, all pass
```

## Headline numbers (SAMPLE)

| Measure | Value |
|---|---|
| Customers in file | 1,537 (38 never completed an order, so no cohort) |
| Cohort customers | 1,499 in 18 cohorts |
| Orders | 4,291 (3,883 Completed, 295 Cancelled, 113 Refunded) |
| Completed revenue | PKR 26,839,280 |
| Pooled retention | m1 22.85% / m3 19.30% / m6 14.61% / m12 10.44% (observable denominators) |
| Repeat-purchase rate, mature cohorts (reached month 6) | 76.05% (931 customers) |
| Median days to second order | 52 among 973 repeaters; 62 among mature-cohort repeaters (recent cohorts can only show fast second orders, so the all-cohort median is biased down) |
| Promo cohort 2025-03 | 174 customers, 58.0% Promo Campaign, m1 retention 18.39% |
| Bulk buyer | one PKR 1,850,000 order in the 2024-09 cohort: mean LTV PKR 50,716 vs PKR 19,646 without that customer; median PKR 13,630 |
| Dormant 180d+ at 2025-12-31 | 448 customers (29.89%) |
| Triangle | 171 observable cells, 153 censored of 324 |

## How to read the triangle

Across a row: one cohort decaying with age. Down a column: cohorts
compared at the same age — the only fair comparison. The grey
lower-right of the heatmap is the future: those cells do not exist
yet, and treating them as zeros is the classic cohort-analysis lie.
Offset 0 is 100% by definition, not by performance. Era and
channel rates in Lesson 9 show the observable denominator for
each offset, because a recent segment's m3/m6 rate rests only
on its oldest cohorts.

## The 10 lessons

| # | Lesson | Rows |
|---|---|---|
| 01 | Cohort assignment (first completed month) (`lessons/01_cohort_assignment.sql`) | 19 |
| 02 | Cohort size + channel mix (`lessons/02_cohort_size.sql`) | 18 |
| 03 | Retention triangle, counts (`lessons/03_retention_triangle_counts.sql`) | 171 |
| 04 | Retention triangle, % (`lessons/04_retention_triangle_pct.sql`) | 171 |
| 05 | Revenue per cohort-month (`lessons/05_revenue_per_cohort_month.sql`) | 171 |
| 06 | Cumulative LTV per customer (`lessons/06_cumulative_ltv_per_customer.sql`) | 171 |
| 07 | Repeat-purchase rate (`lessons/07_repeat_purchase_rate.sql`) | 20 |
| 08 | Time to second order (`lessons/08_time_to_second_order.sql`) | 8 |
| 09 | Cohort quality: era + channel (`lessons/09_cohort_quality_comparison.sql`) | 8 |
| 10 | Churn-risk / dormant slice (`lessons/10_churn_risk_dormant.sql`) | 18 |

## Honest limits

- SAMPLE data with planted traps; patterns show method,
  not a real store's behaviour.
- Retention here is monthly activity, not subscription
  survival: a customer can skip months and return.
- LTV is revenue, not profit: no costs, refunds excluded
  by definition, no discounting.
- Dormant is a recency slice, not a churn prediction model.
- Channel is acquisition channel as recorded; no attribution
  model is claimed.
