-- Mini #31 schema — Bannu Bazaar Online SAMPLE data (fictional store).
-- Raw tables mirror the CSVs exactly. The views below state the ONE
-- retention definition used by every lesson, so it cannot drift:
--
--   * A customer is ACTIVE in a month only via a COMPLETED order.
--     Cancelled and Refunded orders never create activity, never
--     create a cohort, and never add revenue.
--   * COHORT = month of the customer's first COMPLETED order.
--     Customers with no completed order belong to no cohort.
--   * MONTH OFFSET = calendar months since the cohort month
--     (offset 0 = cohort month itself, retention 100% by definition).
--   * A (cohort, offset) cell is OBSERVABLE only if that calendar
--     month is inside the data window (the completed-order months
--     present in the file; Jul 2024 .. Dec 2025 on the SAMPLE).
--     Unobservable cells are absent, never zero (right-censoring).
--
-- Inputs are validated by src/validate.py before loading (governed
-- statuses, positive integer amounts, no orphans or conflicting
-- duplicates); the table constraints below are a second line of
-- defence so a bad row can never load silently.
--
-- demo.db is rebuilt by src/build.py and is NOT uploaded to GitHub.

CREATE TABLE raw_customers (
    customer_id TEXT PRIMARY KEY, customer_name TEXT NOT NULL,
    city TEXT NOT NULL, segment TEXT NOT NULL,
    acquisition_channel TEXT NOT NULL, signup_date TEXT NOT NULL
);
CREATE TABLE raw_orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES raw_customers(customer_id),
    order_date TEXT NOT NULL,
    status TEXT NOT NULL
        CHECK (status IN ('Completed', 'Cancelled', 'Refunded')),
    order_amount_pkr INTEGER NOT NULL CHECK (order_amount_pkr > 0)
);

-- Completed orders only, with a numeric month index (year*12+month)
-- so offsets are plain integer subtraction.
CREATE VIEW v_completed_orders AS
SELECT order_id, customer_id, order_date,
       substr(order_date, 1, 7) AS order_month,
       CAST(substr(order_date, 1, 4) AS INTEGER) * 12
         + CAST(substr(order_date, 6, 2) AS INTEGER) AS month_index,
       order_amount_pkr
FROM raw_orders
WHERE status = 'Completed';

-- One row per cohort customer: first completed order defines cohort.
CREATE VIEW v_customer_cohort AS
SELECT c.customer_id,
       c.acquisition_channel, c.segment, c.city,
       MIN(o.order_date)  AS first_completed_date,
       substr(MIN(o.order_date), 1, 7) AS cohort_month,
       MIN(o.month_index) AS cohort_index
FROM v_completed_orders o
JOIN raw_customers c ON c.customer_id = o.customer_id
GROUP BY c.customer_id, c.acquisition_channel, c.segment, c.city;

CREATE VIEW v_cohort_sizes AS
SELECT cohort_month, cohort_index, COUNT(*) AS cohort_size
FROM v_customer_cohort
GROUP BY cohort_month, cohort_index;

-- One row per (customer, active month): the retention atom.
CREATE VIEW v_customer_month_activity AS
SELECT cc.customer_id, cc.cohort_month, cc.cohort_index,
       o.month_index - cc.cohort_index AS month_offset,
       COUNT(*) AS orders_in_month,
       SUM(o.order_amount_pkr) AS revenue_pkr
FROM v_completed_orders o
JOIN v_customer_cohort cc ON cc.customer_id = o.customer_id
GROUP BY cc.customer_id, cc.cohort_month, cc.cohort_index, month_offset;

-- One row per (cohort, offset) that has any activity. Zero-activity
-- observable cells are added by the lessons via a spine LEFT JOIN;
-- unobservable (censored) cells never appear anywhere.
CREATE VIEW v_cohort_activity AS
SELECT cohort_month, cohort_index, month_offset,
       COUNT(*) AS active_customers,
       SUM(orders_in_month) AS orders,
       SUM(revenue_pkr) AS revenue_pkr
FROM v_customer_month_activity
GROUP BY cohort_month, cohort_index, month_offset;
