# Data — Mini #31 SAMPLE data

**SAMPLE / DEMO data only.** Bannu Bazaar Online is a fictional
store invented for this pack (a fresh name, not reused from earlier
minis). Every row is synthetic and deterministically seeded
(`src/generate_data.py`, seed 311). Never claimed as real client work.

Window: 18 order months, Jul 2024 – Dec 2025. Cohort = month of
first **Completed** order; Cancelled/Refunded orders never create
activity, a cohort, or revenue (definition in `schema.sql`).

| File | Rows | What |
|---|---|---|
| `raw/customers_SAMPLE.csv` | 1,537 | Customers: city, segment (Retail/Wholesale), acquisition channel, signup date. 38 never complete an order |
| `raw/orders_SAMPLE.csv` | 4,291 | Orders: date, status (3,883 Completed / 295 Cancelled / 113 Refunded), amount PKR |
| `schema.sql` | — | Raw tables + definition views (completed-only, cohort, activity) |
| `demo.db` | — | Built SQLite DB; gitignored, rebuilt by `src/build.py`, not uploaded |

Acquisition channels: Organic, Referral, Paid Search, Social,
Promo Campaign. Signup dates never postdate the customer's first
order. `src/validate.py` enforces the input rules (governed
statuses, positive whole-PKR amounts, strict ISO dates, no orphan
orders, no conflicting duplicates) before any build output is
written. Paid/social share grows over the window while
organic/referral shrink, so channel mix and cohort era are
confounded by design (Lesson 9 reads them side by side).

Planted traps (each one a teaching point, never hidden):

- **Right-censoring:** recent cohorts cannot show later offsets;
  of the 18×18 triangle only 171 cells are observable, 153 are
  censored and must stay absent, not zero.
- **Promo cohort:** Mar 2025 has 174 customers (every other cohort
  52–103), 58.0% acquired via Promo Campaign, and retains badly.
- **One bulk buyer:** a single Wholesale customer in the 2024-09
  cohort with one PKR 1,850,000 completed order (2024-11-14),
  distorting mean LTV for that cohort and the Paid Search channel.
- **Cancelled/refunded noise:** 408 excluded orders, including 120
  customers with a cancelled/refunded attempt before their first
  completed order, and 38 customers who never complete an order.
