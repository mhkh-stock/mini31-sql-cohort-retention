# Mini #31 — SQL Cohort Retention Pack

**Status:** published; built and verified locally, checks green.

**SAMPLE / DEMO data only.** Bannu Bazaar Online is a fictional
store invented for this pack (a fresh name, not reused from earlier
minis). Never claimed as real client work.

**Why this pack:** earlier minis taught querying, modelling and
tests — but not the cohort triangle, the one table every growth,
CRM and subscription team lives on. This pack builds it in **pure
SQL on SQLite** over 18 months of SAMPLE orders (Jul 2024 – Dec
2025): cohort assignment, the retention triangle in counts and %,
revenue and cumulative LTV per cohort-month, repeat rate, time to
second order, fair cohort-quality comparison, and a dormant /
churn-risk slice — with the traps that make naive cohort analysis
lie, planted and named.

## Business question

"Are newer customers actually worse, or do they just look worse
because they have had less time — and which acquisition channels
bring customers who stay?"

## The definition (one, everywhere)

Stated once in `data/schema.sql` as views, used by every lesson:

- **Active** in a month = at least one **Completed** order that
  month. **Cancelled and Refunded orders never count** — not for
  activity, not for cohort assignment, not for revenue.
- **Cohort** = month of the customer's **first Completed** order.
  Customers with no completed order belong to no cohort.
- **Month offset** = calendar months since the cohort month
  (offset 0 = cohort month, 100% by definition, not performance).
- A (cohort, offset) cell is **observable** only if that calendar
  month is inside the window. Unobservable cells are **absent**,
  never zero — that absence is right-censoring, and filling it
  with zeros is the classic cohort-analysis lie.

## Headline numbers (verified, SAMPLE data)

| Measure | Value |
|---|---|
| Customers in file | 1,537 (38 never completed an order → no cohort) |
| Cohort customers | 1,499 in 18 monthly cohorts (52–103 each, except promo) |
| Orders | 4,291 = 3,883 Completed + 295 Cancelled + 113 Refunded |
| Completed revenue | PKR 26,839,280 (PKR 2,209,940 of cancelled/refunded excluded) |
| Had a cancelled/refunded attempt before first completed order | 120 customers (cohort still = first completed month) |
| Pooled retention (observable denominators) | m1 22.85% · m3 19.30% · m6 14.61% · m12 10.44% |
| Repeat-purchase rate | 64.91% all cohorts; **76.05%** mature cohorts only (6+ months observable, 708 of 931) |
| Median time to second order | 52 days (973 repeaters); **62 days** among mature-cohort repeaters — recent cohorts can only show fast second orders, so the all-cohort median is biased down by censoring |
| Promo cohort Mar 2025 | 174 customers (58.0% Promo Campaign); m1 18.39%, m3 9.20%, m6 8.05% |
| Bulk buyer | one PKR 1,850,000 order (2024-09 cohort): cohort mean LTV PKR 50,715.97 vs PKR 19,645.74 without that customer; median PKR 13,630 |
| Best / worst channel at m3 | Referral 27.83% vs Promo Campaign 8.51% |
| Dormant 180d+ at 2025-12-31 | 448 customers (29.89% of cohort customers) |
| Triangle | 171 observable cells; 153 of 324 right-censored (absent, not zero) |

## The planted traps (reported, never removed)

- **Right-censoring:** the Dec 2025 cohort (103 customers) can only
  ever show offset 0 in this window; no recent cohort can show
  month-12 retention. Every rate in this pack uses an observable
  denominator, and Lesson 9 shows the denominator.
- **Promo cohort:** Mar 2025 is ~2x a normal cohort (174 vs 52–103
  for every other cohort) and 58.0% Promo Campaign acquisition. It retains
  far worse by m3 (9.20% vs 19.30% pooled) and drags the whole
  Middle era (Jan–Jun 2025) down with it.
- **One bulk buyer:** a single Wholesale customer places one
  PKR 1,850,000 completed order at offset 2 of the 2024-09 cohort.
  That cohort's mean LTV jumps to PKR 50,715.97 (PKR 19,645.74
  without the buyer) while its median is PKR 13,630 — and it also
  inflates the Paid Search channel mean (PKR 20,730.03 vs median
  PKR 9,340). Means alone would crown the wrong cohort and channel.
- **Cancelled/refunded noise:** 408 orders (295 + 113) are excluded
  by definition, including 120 customers whose first attempt was
  cancelled/refunded before their first completed order, and 38
  customers who never completed anything.

## The 10 lessons

| # | Lesson | SQL | Output |
|---|---|---|---|
| 1 | Cohort assignment (first completed month, from scratch) | `lessons/01_cohort_assignment.sql` | 19 rows (18 cohorts + no-cohort) |
| 2 | Cohort size, share, channel mix | `lessons/02_cohort_size.sql` | 18 rows |
| 3 | Retention triangle, counts (spine + LEFT JOIN) | `lessons/03_retention_triangle_counts.sql` | 171 cells |
| 4 | Retention triangle, % of cohort | `lessons/04_retention_triangle_pct.sql` | 171 cells |
| 5 | Revenue per cohort-month (two denominators) | `lessons/05_revenue_per_cohort_month.sql` | 171 cells |
| 6 | Cumulative LTV per customer (window SUM) | `lessons/06_cumulative_ltv_per_customer.sql` | 171 cells |
| 7 | Repeat-purchase rate (+ mature-only total) | `lessons/07_repeat_purchase_rate.sql` | 20 rows |
| 8 | Time to second order (ROW_NUMBER buckets) | `lessons/08_time_to_second_order.sql` | 8 rows |
| 9 | Cohort quality: era + channel, observable denominator per offset, mean vs median LTV | `lessons/09_cohort_quality_comparison.sql` | 8 rows |
| 10 | Churn-risk / dormant slice (90d / 180d) | `lessons/10_churn_risk_dormant.sql` | 18 rows |

Reading the triangle: **across** a row is one cohort decaying with
age; **down** a column compares cohorts at the same age — the only
fair comparison. Early cohorts (Jul–Dec 2024) hold m1 28.02% /
m3 20.33% / m6 15.66%; the Middle era drops to m1 19.05% /
m3 16.40% / m6 13.93% under the promo cohort; Recent cohorts
(Jul–Dec 2025) are back to m1 23.44% / m3 23.91%, and their m6 is
honestly blank — not one Recent cohort can reach month 6 inside
the window. Lesson 9 shows the observable denominator behind
every such rate: the Recent m3 figure rests on 276 of its 568
customers (only Jul–Sep 2025 cohorts can reach month 3), and its
first-4-months LTV on the same 276 — same-age, but not the whole
era, and the table says so.

## What is inside

| Path | What |
|---|---|
| `data/schema.sql` | Raw tables + the definition as views (`v_completed_orders`, `v_customer_cohort`, `v_cohort_sizes`, `v_customer_month_activity`, `v_cohort_activity`) |
| `data/raw/customers_SAMPLE.csv` | 1,537 SAMPLE customers (channel, segment, city) |
| `data/raw/orders_SAMPLE.csv` | 4,291 SAMPLE orders (Completed/Cancelled/Refunded) |
| `data/README.md` | Data dictionary + planted traps |
| `lessons/01..10_*.sql` | The 10 numbered lessons (one SELECT each) |
| `src/generate_data.py` | Deterministic SAMPLE generator (seed 311) |
| `src/validate.py` | Input validation: governed statuses, positive integer amounts, no orphans/conflicting duplicates |
| `src/build.py` | Validate → load → lessons → summary, wide triangle, charts, guide (staged; bad input leaves previous outputs untouched) |
| `src/checks.py` | Independent verification from the raw CSVs (stdlib only) |
| `outputs/lesson_*.csv` | One result file per lesson |
| `outputs/retention_triangle_wide_pct.csv` | Triangle in wide form (blank = censored) |
| `outputs/summary.json` | Every headline number, machine-readable |
| `outputs/chart_retention_heatmap.png` | Retention % heatmap, censored cells grey |
| `outputs/chart_retention_curves.png` | Era retention curves + promo cohort |
| `outputs/chart_ltv_curves.png` | Cumulative LTV curves, bulk-buyer jump annotated |
| `outputs/cohort_retention_guide.md` / `.pdf` | Step-by-step guide with charts |

## How to run

```bash
pip install -r requirements.txt
python3 src/generate_data.py   # deterministic SAMPLE CSVs
python3 src/build.py           # lessons, charts, guide, summary
python3 src/checks.py          # independent verification, all pass
```

`data/demo.db` is rebuilt locally and gitignored (not uploaded).
Inputs are validated before anything is written: an unknown or
empty status, a bad amount/date, an orphan order or a conflicting
duplicate stops the build with a one-line FAIL naming the file and
line, leaving the previous database and outputs untouched —
nothing silently drops out of revenue or a cohort. Identical
re-landed rows are absorbed and counted, never double-counted,
and a channel outside the five named ones lands in Lesson 2's
`other_channels` column so the mix always sums to the cohort.

## Definitions

- **Retention at offset k** = customers with a Completed order in
  cohort month + k, divided by cohort size. Monthly *activity*
  retention: skipping a month and returning is normal and visible.
- **Repeat purchase** = a second Completed order ever (even inside
  the cohort month); **retained beyond month 0** = active in some
  later month. They differ: 64.91% vs 60.51% overall.
- **LTV** = cumulative Completed revenue per cohort customer
  (mean unless stated median). Revenue, not profit.
- **Dormant 90d/180d** = last Completed order more than 90/180
  days before 2025-12-31 (exactly 90 days ago still counts as
  active). A recency slice, not a churn model — recent cohorts
  cannot be 180d-dormant yet, by arithmetic.
- **Mature cohort** = reached month offset 6 inside the window
  (cohorts Jul 2024 – Jun 2025, 931 customers).

## Honest limits

- All data is SAMPLE with planted traps; the patterns demonstrate
  method, not a real store's behaviour.
- No costs, margins, discounts or refund reversals in LTV; no
  discounting of future revenue; no survival/churn model.
- Acquisition channel is taken as recorded — no attribution model
  is claimed, and channel quality here is confounded with cohort
  era (promo share grows over time by design).
- Calendar seasonality (e.g. Nov/Dec) is visible in the triangle
  but not modelled or adjusted for.
- Cohort sizes are small (52–174), so single-cohort percentages
  are noisy; pooled and era-level rates are the steadier read.
