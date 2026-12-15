"""Deterministic SAMPLE data generator for Mini #31 — SQL Cohort
Retention Pack.

Fictional store: Bannu Bazaar Online (invented for this pack; not
used in any earlier mini). Every row is synthetic, seeded, and
labelled SAMPLE. Never claimed as real client work.

Window: 18 order months, Jul 2024 .. Dec 2025. A customer's cohort
is the month of their FIRST COMPLETED order (see README definition).

Planted traps (each is a teaching point, never hidden):
  * RIGHT-CENSORING: the Dec 2025 cohort can only ever show month
    offset 0 in this window; recent cohorts cannot show month-12
    retention no matter how loyal they are. Absent triangle cells
    mean "not observable yet", never zero.
  * PROMO COHORT: Mar 2025 is inflated ~2.2x by a discount campaign
    (mostly 'Promo Campaign' acquisition) and retains worse.
  * ONE BULK BUYER: a single Wholesale customer in the Sep 2024
    cohort places one PKR 1,850,000 order, which badly distorts
    that cohort's MEAN LTV while its median barely moves.
  * CANCELLED / REFUNDED orders exist throughout and are EXCLUDED
    from the retention definition. Some customers have a cancelled
    attempt before their first completed order (their cohort is
    the completed month, not the attempt), and some customers
    never complete an order at all (they belong to no cohort).
  * Acquisition quality drifts down as paid/promo share grows, so
    early vs recent cohorts differ — but only same-offset,
    same-observability comparisons are fair (Lesson 9).

Run: python3 src/generate_data.py   (rewrites data/raw/*_SAMPLE.csv)
"""

import csv
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
SEED = 311

# 18 cohort months: Jul 2024 .. Dec 2025
MONTHS = [(2024, m) for m in range(7, 13)] + [(2025, m) for m in range(1, 13)]
PROMO_IDX = 8            # Mar 2025
BULK_COHORT_IDX = 2      # Sep 2024
BULK_ORDER_PKR = 1_850_000

CITIES = ["Bannu", "Peshawar", "Kohat", "Dera Ismail Khan", "Mardan",
          "Swat", "Abbottabad", "Haripur"]
CHANNELS = ["Organic", "Referral", "Paid Search", "Social", "Promo Campaign"]
# monthly return propensity at offset 1, before decay / loyalty
CHANNEL_BASE = {"Organic": 0.34, "Referral": 0.42, "Paid Search": 0.26,
                "Social": 0.22, "Promo Campaign": 0.13}
CHANNEL_SPEND = {"Organic": 1.0, "Referral": 1.15, "Paid Search": 1.05,
                 "Social": 0.9, "Promo Campaign": 0.7}
FIRST = ["Ahmed", "Fatima", "Ali", "Ayesha", "Bilal", "Hira", "Usman",
         "Maryam", "Hassan", "Zainab", "Omar", "Iqra", "Hamza", "Noor",
         "Shahid", "Rabia", "Tariq", "Sana", "Imran", "Mahnoor",
         "Khalid", "Shazia", "Adnan", "Saima", "Waqas"]
LAST = ["Khan", "Ahmad", "Ali", "Shah", "Malik", "Hussain", "Iqbal",
        "Raza", "Aslam", "Yousaf", "Rehman", "Aziz", "Farooq", "Nazir"]


def month_start(idx):
    y, m = MONTHS[idx]
    return date(y, m, 1)


def days_in_month(idx):
    y, m = MONTHS[idx]
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return (nxt - date(y, m, 1)).days


def channel_for(rng, idx):
    if idx == PROMO_IDX:
        weights = [8, 5, 12, 15, 60]          # promo month: mostly promo
    else:
        # paid/social share grows over time, organic/referral shrink
        drift = idx / (len(MONTHS) - 1)
        weights = [34 - 14 * drift, 22 - 8 * drift, 20 + 10 * drift,
                   18 + 8 * drift, 6 + 4 * drift]
    return rng.choices(CHANNELS, weights=weights)[0]


def amount(rng, channel, wholesale):
    if wholesale:
        base = rng.randint(28_000, 85_000)
    else:
        # right-skewed basket: mostly small, a long tail
        base = int(rng.lognormvariate(8.35, 0.62))   # median ~ PKR 4,200
        base = max(650, min(base, 42_000))
    return max(500, round(base * CHANNEL_SPEND[channel] / 10) * 10)


def main():
    rng = random.Random(SEED)
    customers, orders = [], []
    cust_seq = order_seq = 0

    def add_customer(channel, city, segment, signup):
        nonlocal cust_seq
        cust_seq += 1
        cid = f"CUST-{cust_seq:04d}"
        customers.append({
            "customer_id": cid,
            "customer_name": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
            "city": city, "segment": segment,
            "acquisition_channel": channel,
            "signup_date": signup.isoformat()})
        return cid

    def add_order(cid, when, status, amt):
        nonlocal order_seq
        order_seq += 1
        orders.append({
            "order_id": f"ORD-{order_seq:05d}", "customer_id": cid,
            "order_date": when.isoformat(), "status": status,
            "order_amount_pkr": amt})

    for idx in range(len(MONTHS)):
        size = 52 + 3 * idx + rng.randint(-4, 4)
        if idx == PROMO_IDX:
            size = round(size * 2.2)
        for n in range(size):
            channel = channel_for(rng, idx)
            wholesale = rng.random() < 0.02
            first_day = month_start(idx) + timedelta(
                days=rng.randint(0, days_in_month(idx) - 1))
            signup = first_day - timedelta(days=rng.randint(0, 21))
            cid = add_customer(channel, rng.choice(CITIES),
                               "Wholesale" if wholesale else "Retail",
                               signup)
            loyalty = rng.betavariate(2.0, 3.2) * 2.1   # mean ~0.81
            # ~7%: a cancelled attempt BEFORE the first completed order.
            # Cohort must still be the first COMPLETED month.
            if rng.random() < 0.07 and idx > 0:
                attempt = first_day - timedelta(days=rng.randint(3, 40))
                if attempt >= date(2024, 7, 1):
                    add_order(cid, attempt, "Cancelled",
                              amount(rng, channel, wholesale))
            add_order(cid, first_day, "Completed",
                      amount(rng, channel, wholesale))
            if rng.random() < 0.12:      # second order in cohort month:
                # repeat buyer, but NOT retained beyond month 0
                day = month_start(idx) + timedelta(
                    days=rng.randint(0, days_in_month(idx) - 1))
                add_order(cid, day, "Completed",
                          amount(rng, channel, wholesale))
            # repeat months: propensity decays with offset; Nov/Dec bump
            for offset in range(1, len(MONTHS) - idx):
                m_idx = idx + offset
                p = (CHANNEL_BASE[channel] * loyalty
                     * (0.93 ** (offset - 1)))
                if MONTHS[m_idx][1] in (11, 12):
                    p *= 1.25
                if rng.random() < min(p, 0.85):
                    day = month_start(m_idx) + timedelta(
                        days=rng.randint(0, days_in_month(m_idx) - 1))
                    add_order(cid, day, "Completed",
                              amount(rng, channel, wholesale))
                    if rng.random() < 0.14:      # second order same month
                        day2 = month_start(m_idx) + timedelta(
                            days=rng.randint(0, days_in_month(m_idx) - 1))
                        add_order(cid, day2, "Completed",
                                  amount(rng, channel, wholesale))
            # scattered cancelled / refunded noise (excluded downstream)
            for _ in range(rng.choices([0, 1, 2], weights=[86, 11, 3])[0]):
                m_idx = rng.randint(idx, len(MONTHS) - 1)
                day = month_start(m_idx) + timedelta(
                    days=rng.randint(0, days_in_month(m_idx) - 1))
                status = rng.choices(["Cancelled", "Refunded"],
                                     weights=[65, 35])[0]
                add_order(cid, day, status,
                          amount(rng, channel, wholesale))

    # The one bulk buyer: Sep 2024 cohort, single huge completed order
    # at offset 2, no repeat behaviour. Distorts mean LTV, not median.
    bulk_signup = date(2024, 9, 3)
    bulk_id = add_customer("Paid Search", "Bannu", "Wholesale", bulk_signup)
    add_order(bulk_id, date(2024, 9, 10), "Completed", 96_000)
    add_order(bulk_id, date(2024, 11, 14), "Completed", BULK_ORDER_PKR)

    # Customers who NEVER complete an order: no cohort, ever.
    for _ in range(38):
        idx = rng.randint(0, len(MONTHS) - 1)
        channel = channel_for(rng, idx)
        signup = month_start(idx) + timedelta(
            days=rng.randint(0, days_in_month(idx) - 1))
        cid = add_customer(channel, rng.choice(CITIES), "Retail", signup)
        for _ in range(rng.randint(1, 2)):
            when = signup + timedelta(days=rng.randint(0, 45))
            if when <= date(2025, 12, 31):
                add_order(cid, when,
                          rng.choices(["Cancelled", "Refunded"],
                                      weights=[70, 30])[0],
                          amount(rng, channel, False))

    # Signup must not postdate the customer's first order (a second
    # order randomised inside the cohort month could otherwise land
    # before the signup date). Clamp, consuming no randomness, so
    # every order and headline stays exactly as seeded.
    earliest = {}
    for o in orders:
        cid = o["customer_id"]
        if cid not in earliest or o["order_date"] < earliest[cid]:
            earliest[cid] = o["order_date"]
    for c in customers:
        first = earliest.get(c["customer_id"])
        if first is not None and c["signup_date"] > first:
            c["signup_date"] = first

    customers.sort(key=lambda r: r["customer_id"])
    orders.sort(key=lambda r: (r["order_date"], r["order_id"]))
    for i, o in enumerate(orders, 1):   # ids chronological in the file
        o["order_id"] = f"ORD-{i:05d}"
    RAW.mkdir(parents=True, exist_ok=True)
    with open(RAW / "customers_SAMPLE.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(customers[0]))
        w.writeheader(); w.writerows(customers)
    with open(RAW / "orders_SAMPLE.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(orders[0]))
        w.writeheader(); w.writerows(orders)
    by_status = {}
    for o in orders:
        by_status[o["status"]] = by_status.get(o["status"], 0) + 1
    print(f"customers={len(customers)} orders={len(orders)} {by_status}")
    print(f"bulk buyer={bulk_id} promo cohort=2025-03 seed={SEED}")


if __name__ == "__main__":
    main()
