"""Independent checks for Mini #31 — SQL Cohort Retention Pack.

Recomputes the cohort assignment, retention triangle (counts, %,
revenue, cumulative LTV), repeat rate, time-to-second-order,
era/channel quality and dormant slice from data/raw/*_SAMPLE.csv
with the standard library only — no SQL — then compares against
every lesson CSV cell, outputs/summary.json, the wide triangle,
README.md and the guide. Also proves the generator is deterministic
and the build reproducible.

Run: python3 src/checks.py   (exit 0 = all checks pass)
"""

import base64
import calendar
import csv
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import zlib
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW, OUT = ROOT / "data" / "raw", ROOT / "outputs"
PY = sys.executable
sys.path.insert(0, str(ROOT / "src"))
from validate import load_inputs  # noqa: E402  (input rules only;
# every number below is still recomputed here, without SQL)

PASSED, FAILED = 0, []


def check(name, ok, detail=""):
    global PASSED
    if ok:
        PASSED += 1
    else:
        FAILED.append(f"{name} :: {detail}")


def close(a, b, tol=0.011):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol


def rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def month_index(d):            # date -> year*12+month, as in schema.sql
    return d.year * 12 + d.month


def month_label(idx):
    return f"{(idx - 1) // 12:04d}-{idx - ((idx - 1) // 12) * 12:02d}"


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def main():
    customers, orders, duplicates = load_inputs(
        RAW / "customers_SAMPLE.csv", RAW / "orders_SAMPLE.csv")
    cust = {c["customer_id"]: c for c in customers}
    for o in orders:
        o["d"] = date.fromisoformat(o["order_date"])
        o["amt"] = int(o["order_amount_pkr"])
    completed = [o for o in orders if o["status"] == "Completed"]

    # --- independent cohort model (Completed only) ---------------------
    first = {}
    for o in completed:
        if o["customer_id"] not in first or o["d"] < first[o["customer_id"]]:
            first[o["customer_id"]] = o["d"]
    cohort_of = {cid: month_index(d) for cid, d in first.items()}
    sizes = defaultdict(int)
    for idx in cohort_of.values():
        sizes[idx] += 1
    cohort_idxs = sorted(sizes)
    max_idx = max(month_index(o["d"]) for o in completed)
    active = defaultdict(set)          # (cohort_idx, offset) -> customers
    cell_rev = defaultdict(int)
    cell_orders = defaultdict(int)
    cust_orders = defaultdict(list)
    for o in completed:
        cid = o["customer_id"]
        cust_orders[cid].append(o)
        key = (cohort_of[cid], month_index(o["d"]) - cohort_of[cid])
        active[key].add(cid)
        cell_rev[key] += o["amt"]
        cell_orders[key] += 1
    observable = [(ci, k) for ci in cohort_idxs
                  for k in range(max_idx - ci + 1)]
    span = max_idx - cohort_idxs[0] + 1
    wy, wm = (max_idx - 1) // 12, max_idx - ((max_idx - 1) // 12) * 12
    window_end = date(wy, wm, calendar.monthrange(wy, wm)[1])

    summary = json.loads((OUT / "summary.json").read_text())
    readme = (ROOT / "README.md").read_text()
    guide = (OUT / "cohort_retention_guide.md").read_text()

    # --- raw + headline -------------------------------------------------
    check("raw customers", summary["raw"]["customers"] == len(customers))
    check("raw orders", summary["raw"]["orders"] == len(orders))
    for status in ("Completed", "Cancelled", "Refunded"):
        sub = [o for o in orders if o["status"] == status]
        got = summary["raw"]["by_status"][status]
        check(f"status {status}",
              got["orders"] == len(sub)
              and got["amount_pkr"] == sum(o["amt"] for o in sub))
    check("cohort customers",
          summary["cohort_customers"] == len(cohort_of))
    check("never completed",
          summary["never_completed_customers"]
          == len(customers) - len(cohort_of))
    prior = {o["customer_id"] for o in orders
             if o["status"] != "Completed"
             and o["customer_id"] in first
             and o["d"] < first[o["customer_id"]]}
    check("prior cancelled/refunded attempt",
          summary["had_prior_cancelled_or_refunded_attempt"] == len(prior),
          f"{summary['had_prior_cancelled_or_refunded_attempt']} vs {len(prior)}")
    check("cohort sizes", summary["cohort_sizes"] == {
        month_label(ci): sizes[ci] for ci in cohort_idxs})
    check("completed revenue", summary["completed_revenue_pkr"]
          == sum(o["amt"] for o in completed))
    check("triangle cells", summary["triangle"] == {
        "observable_cells": len(observable),
        "full_grid_cells": len(cohort_idxs) * span,
        "censored_cells": len(cohort_idxs) * span - len(observable)})
    check("window", summary["window"] == {
        "first_month": month_label(cohort_idxs[0]),
        "last_month": month_label(max_idx), "months": span,
        "cohort_months": len(cohort_idxs),
        "as_of": window_end.isoformat()})
    check("duplicates absorbed",
          summary["raw"]["duplicates_absorbed"] == duplicates)
    check("lesson rows", summary["lesson_rows"] == {
        p.stem: len(rows(OUT / f"lesson_{p.stem}.csv"))
        for p in sorted((ROOT / "lessons").glob("*.sql"))})

    # --- Lesson 1: cohort assignment ------------------------------------
    l1 = {r["cohort_month"]: r
          for r in rows(OUT / "lesson_01_cohort_assignment.csv")}
    for ci in cohort_idxs:
        members = [cid for cid, c in cohort_of.items() if c == ci]
        r = l1[month_label(ci)]
        check(f"L1 {month_label(ci)}",
              int(r["customers"]) == len(members)
              and r["earliest_first_order"]
              == min(first[c] for c in members).isoformat()
              and r["latest_first_order"]
              == max(first[c] for c in members).isoformat()
              and int(r["had_prior_cancelled_or_refunded_attempt"])
              == len([c for c in members if c in prior]))
    check("L1 no-cohort row",
          int(l1["none - never completed"]["customers"])
          == len(customers) - len(cohort_of))

    # --- Lesson 2: size + channel mix -----------------------------------
    channels = ["Organic", "Referral", "Paid Search", "Social",
                "Promo Campaign"]
    all_channels = sorted({cust[c]["acquisition_channel"]
                           for c in cohort_of})
    cum = 0
    for r in rows(OUT / "lesson_02_cohort_size.csv"):
        ci = month_index(date.fromisoformat(r["cohort_month"] + "-01"))
        cum += sizes[ci]
        members = [cid for cid, c in cohort_of.items() if c == ci]
        mix = {ch: sum(1 for c in members
                       if cust[c]["acquisition_channel"] == ch)
               for ch in channels}
        check(f"L2 {r['cohort_month']}",
              int(r["cohort_size"]) == sizes[ci]
              and int(r["cumulative_customers"]) == cum
              and close(r["share_of_all_customers_pct"],
                        100.0 * sizes[ci] / len(cohort_of))
              and all(int(r[ch.lower().replace(" ", "_")]) == mix[ch]
                      for ch in channels)
              and int(r["other_channels"]) == sum(
                  1 for c in members
                  if cust[c]["acquisition_channel"] not in channels)
              and sum(mix.values()) + int(r["other_channels"])
              == sizes[ci]
              and close(r["promo_share_pct"],
                        100.0 * mix["Promo Campaign"] / sizes[ci], 0.06))

    # --- Lessons 3-6: every triangle cell -------------------------------
    l3 = {(r["cohort_month"], int(r["month_offset"])): r
          for r in rows(OUT / "lesson_03_retention_triangle_counts.csv")}
    l4 = {(r["cohort_month"], int(r["month_offset"])): r
          for r in rows(OUT / "lesson_04_retention_triangle_pct.csv")}
    l5 = {(r["cohort_month"], int(r["month_offset"])): r
          for r in rows(OUT / "lesson_05_revenue_per_cohort_month.csv")}
    l6 = {(r["cohort_month"], int(r["month_offset"])): r
          for r in rows(OUT / "lesson_06_cumulative_ltv_per_customer.csv")}
    check("triangle row counts = observable cells (censored absent)",
          len(l3) == len(l4) == len(l5) == len(l6) == len(observable))
    for ci, k in observable:
        label, key = month_label(ci), (month_label(ci), k)
        n_active = len(active.get((ci, k), ()))
        rev = cell_rev.get((ci, k), 0)
        cum_rev = sum(cell_rev.get((ci, j), 0) for j in range(k + 1))
        check(f"L3 {label} m{k}",
              int(l3[key]["active_customers"]) == n_active
              and int(l3[key]["cohort_size"]) == sizes[ci]
              and l3[key]["calendar_month"] == month_label(ci + k))
        check(f"L4 {label} m{k}",
              close(l4[key]["retention_pct"],
                    100.0 * n_active / sizes[ci]))
        check(f"L5 {label} m{k}",
              int(l5[key]["revenue_pkr"]) == rev
              and int(l5[key]["completed_orders"])
              == cell_orders.get((ci, k), 0)
              and close(l5[key]["revenue_per_cohort_customer_pkr"],
                        rev / sizes[ci])
              and (close(l5[key]["revenue_per_active_customer_pkr"],
                         rev / n_active) if n_active
                   else l5[key]["revenue_per_active_customer_pkr"] == ""))
        check(f"L6 {label} m{k}",
              int(l6[key]["cumulative_revenue_pkr"]) == cum_rev
              and close(l6[key]["cumulative_ltv_per_customer_pkr"],
                        cum_rev / sizes[ci]))
    check("offset 0 is 100% everywhere",
          all(close(l4[(month_label(ci), 0)]["retention_pct"], 100.0)
              for ci in cohort_idxs))

    # wide triangle: values match, censored cells blank
    for r in rows(OUT / "retention_triangle_wide_pct.csv"):
        ci = month_index(date.fromisoformat(r["cohort_month"] + "-01"))
        for k in range(span):
            cell = r[f"m{k}"]
            if ci + k <= max_idx:
                ok = close(cell, 100.0 * len(active.get((ci, k), ()))
                           / sizes[ci])
            else:
                ok = cell == ""
            check(f"wide {r['cohort_month']} m{k}", ok, repr(cell))

    # pooled retention (observable denominators)
    for entry in summary["pooled_retention"]:
        k = entry["offset"]
        denom = sum(sizes[ci] for ci in cohort_idxs if ci + k <= max_idx)
        act = sum(len(active.get((ci, k), ())) for ci in cohort_idxs)
        check(f"pooled retention m{k}",
              entry["active_customers"] == act
              and entry["observable_customers"] == denom
              and close(entry["retention_pct"], 100.0 * act / denom))

    # --- Lesson 7: repeat rate ------------------------------------------
    def repeat_stats(members):
        rep = sum(1 for c in members if len(cust_orders[c]) >= 2)
        beyond = sum(1 for c in members
                     if any(month_index(o["d"]) > cohort_of[c]
                            for o in cust_orders[c]))
        return rep, beyond
    for r in rows(OUT / "lesson_07_repeat_purchase_rate.csv"):
        if r["cohort_month"].startswith("ALL mature"):
            members = [c for c, ci in cohort_of.items()
                        if max_idx - ci >= 6]
        elif r["cohort_month"].startswith("ALL"):
            members = list(cohort_of)
        else:
            ci = month_index(date.fromisoformat(r["cohort_month"] + "-01"))
            members = [c for c, c2 in cohort_of.items() if c2 == ci]
            check(f"L7 observable {r['cohort_month']}",
                  int(r["months_observable"]) == max_idx - ci)
        rep, beyond = repeat_stats(members)
        check(f"L7 {r['cohort_month']}",
              int(r["customers"]) == len(members)
              and int(r["repeat_customers"]) == rep
              and int(r["retained_beyond_month0"]) == beyond
              and close(r["repeat_purchase_rate_pct"],
                        100.0 * rep / len(members))
              and close(r["retained_beyond_month0_pct"],
                        100.0 * beyond / len(members)))
    rp = summary["repeat_purchase"]
    mature = [c for c, ci in cohort_of.items() if max_idx - ci >= 6]
    check("summary repeat mature",
          rp["mature_customers"] == len(mature)
          and close(rp["mature_cohorts_6m_plus_pct"],
                    100.0 * repeat_stats(mature)[0] / len(mature)))
    check("summary repeat all + retained beyond",
          close(rp["all_cohorts_pct"],
                100.0 * repeat_stats(list(cohort_of))[0] / len(cohort_of))
          and close(rp["retained_beyond_month0_pct"],
                    100.0 * repeat_stats(list(cohort_of))[1]
                    / len(cohort_of)))

    # --- Lesson 8: time to second order ---------------------------------
    days = []
    for cid, os_ in cust_orders.items():
        ds = sorted(o["d"] for o in os_)
        if len(ds) >= 2:
            days.append((ds[1] - ds[0]).days)
    bounds = [(0, 7), (8, 30), (31, 60), (61, 90), (91, 180),
              (181, 365), (366, 10 ** 9)]
    for r in rows(OUT / "lesson_08_time_to_second_order.csv"):
        order = int(r["bucket_order"])
        if order <= 7:
            lo, hi = bounds[order - 1]
            n = sum(1 for d in days if lo <= d <= hi)
            check(f"L8 bucket {r['bucket']}",
                  int(r["customers"]) == n
                  and close(r["pct_of_repeaters"], 100.0 * n / len(days))
                  and close(r["pct_of_all_cohort_customers"],
                            100.0 * n / len(cohort_of)))
        else:
            check("L8 no second order",
                  int(r["customers"]) == len(cohort_of) - len(days)
                  and close(r["pct_of_all_cohort_customers"],
                            100.0 * (len(cohort_of) - len(days))
                            / len(cohort_of))
                  and r["pct_of_repeaters"] == "")
    mature_days = []
    for cid in mature:
        ds = sorted(o["d"] for o in cust_orders[cid])
        if len(ds) >= 2:
            mature_days.append((ds[1] - ds[0]).days)
    check("summary median days to second",
          rp["median_days_to_second_order"] == median(days)
          and rp["repeaters"] == len(days)
          and rp["median_days_to_second_order_mature_cohorts"]
          == median(mature_days)
          and rp["mature_repeaters"] == len(mature_days))

    # --- Lesson 9: era + channel quality --------------------------------
    month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul",
                   "Aug", "Sep", "Oct", "Nov", "Dec"]
    era_width = (cohort_idxs[-1] - cohort_idxs[0] + 3) // 3

    def era_label(era_no):
        lo = cohort_idxs[0] + era_no * era_width
        hi = min(cohort_idxs[0] + (era_no + 1) * era_width - 1,
                 cohort_idxs[-1])
        name = ("Early", "Middle", "Recent")[era_no]
        def mn(idx):
            return month_names[idx - ((idx - 1) // 12) * 12 - 1]
        if (lo - 1) // 12 == (hi - 1) // 12:
            return f"{name} ({mn(lo)}-{mn(hi)} {(lo - 1) // 12})"
        return (f"{name} ({mn(lo)} {(lo - 1) // 12}-"
                f"{mn(hi)} {(hi - 1) // 12})")

    def era(ci):
        return era_label(min(2, (ci - cohort_idxs[0]) // era_width))
    segments = {}
    for cid, ci in cohort_of.items():
        segments.setdefault(("era", era(ci)), []).append(cid)
        segments.setdefault(
            ("channel", cust[cid]["acquisition_channel"]), []).append(cid)
    ltv = {cid: sum(o["amt"] for o in cust_orders[cid])
           for cid in cohort_of}
    ltv4 = {cid: sum(o["amt"] for o in cust_orders[cid]
                     if month_index(o["d"]) - cohort_of[cid] <= 3)
            for cid in cohort_of}
    for r in rows(OUT / "lesson_09_cohort_quality_comparison.csv"):
        members = segments[(r["dimension"], r["segment"])]
        ok = int(r["customers"]) == len(members)
        ok &= close(r["mean_ltv_to_date_pkr"],
                    sum(ltv[c] for c in members) / len(members))
        ok &= close(r["median_ltv_to_date_pkr"],
                    median([ltv[c] for c in members]))
        for k in (1, 3, 6):
            obs = [c for c in members if cohort_of[c] + k <= max_idx]
            ok &= int(r[f"observable_for_m{k}"]) == len(obs)
            cell = r[f"retention_m{k}_pct"]
            if obs:
                act = sum(1 for c in obs
                          if c in active.get((cohort_of[c], k), ()))
                ok &= close(cell, 100.0 * act / len(obs))
            else:
                ok &= cell == ""
        obs3 = [c for c in members if cohort_of[c] + 3 <= max_idx]
        ok &= close(r["mean_ltv_first_4_months_pkr"],
                    sum(ltv4[c] for c in obs3) / len(obs3))
        check(f"L9 {r['dimension']} {r['segment']}", ok)
    l9_rows = rows(OUT / "lesson_09_cohort_quality_comparison.csv")
    check("summary quality = lesson 9 cellwise",
          len(summary["quality_comparison"]) == len(l9_rows)
          and all(
              q["dimension"] == r["dimension"]
              and q["segment"] == r["segment"]
              and q["customers"] == int(r["customers"])
              and all(q[f"observable_for_m{k}"]
                      == int(r[f"observable_for_m{k}"])
                      and (q[f"retention_m{k}_pct"] is None
                           if r[f"retention_m{k}_pct"] == ""
                           else close(q[f"retention_m{k}_pct"],
                                      float(r[f"retention_m{k}_pct"])))
                      for k in (1, 3, 6))
              and close(q["mean_ltv_to_date_pkr"],
                        float(r["mean_ltv_to_date_pkr"]))
              and close(q["median_ltv_to_date_pkr"],
                        float(r["median_ltv_to_date_pkr"]))
              and close(q["mean_ltv_first_4_months_pkr"],
                        float(r["mean_ltv_first_4_months_pkr"]))
              for q, r in zip(summary["quality_comparison"], l9_rows)))

    # --- Lesson 10: dormant ---------------------------------------------
    last = {cid: max(o["d"] for o in cust_orders[cid]) for cid in cohort_of}
    for r in rows(OUT / "lesson_10_churn_risk_dormant.csv"):
        ci = month_index(date.fromisoformat(r["cohort_month"] + "-01"))
        members = [c for c, c2 in cohort_of.items() if c2 == ci]
        d90 = [c for c in members if (window_end - last[c]).days > 90]
        d180 = [c for c in members if (window_end - last[c]).days > 180]
        check(f"L10 {r['cohort_month']}",
              int(r["customers"]) == len(members)
              and int(r["dormant_90d"]) == len(d90)
              and int(r["dormant_180d"]) == len(d180)
              and int(r["active_last_90d"]) == len(members) - len(d90)
              and close(r["dormant_90d_pct"],
                        100.0 * len(d90) / len(members))
              and close(r["dormant_180d_pct"],
                        100.0 * len(d180) / len(members))
              and int(r["historical_revenue_of_dormant_180d_pkr"])
              == sum(ltv[c] for c in d180))
    dorm = summary["dormant_as_of_window_end"]
    check("summary dormant",
          dorm["dormant_90d"] == sum(
              1 for c in cohort_of if (window_end - last[c]).days > 90)
          and dorm["dormant_180d"] == sum(
              1 for c in cohort_of if (window_end - last[c]).days > 180)
          and dorm["as_of"] == window_end.isoformat()
          and close(dorm["dormant_180d_pct_of_cohort_customers"],
                    100.0 * dorm["dormant_180d"] / len(cohort_of)))

    # --- planted traps ----------------------------------------------------
    promo_share = {}
    for ci in cohort_idxs:
        members = [c for c, c2 in cohort_of.items() if c2 == ci]
        promo_share[ci] = sum(
            1 for c in members
            if cust[c]["acquisition_channel"] == "Promo Campaign")
    promo_ci = max(cohort_idxs, key=lambda ci: (
        promo_share[ci] / sizes[ci], sizes[ci], -ci))
    promo = summary["promo_cohort"]
    check("promo cohort is the highest promo-share cohort",
          promo["cohort_month"] == month_label(promo_ci)
          and promo["promo_campaign_customers"] == promo_share[promo_ci])
    check("promo cohort size is the max and ~2x normal (planted trap)",
          promo["size"] == sizes[promo_ci] == max(sizes.values())
          and promo["size"] > 1.6 * sorted(sizes.values())[-2])
    check("promo share", close(
        promo["promo_share_pct"],
        100.0 * sum(1 for c, ci in cohort_of.items()
                    if ci == promo_ci
                    and cust[c]["acquisition_channel"] == "Promo Campaign")
        / sizes[promo_ci], 0.06))
    for k in (1, 3, 6):
        check(f"promo retention m{k}", close(
            promo["retention_pct"][f"m{k}"],
            100.0 * len(active.get((promo_ci, k), ())) / sizes[promo_ci]))
    bulk_order = max(completed, key=lambda o: o["amt"])
    bulk = summary["bulk_buyer"]
    bci = cohort_of[bulk_order["customer_id"]]
    cohort_ltvs = [ltv[c] for c, ci in cohort_of.items() if ci == bci]
    excl = [ltv[c] for c, ci in cohort_of.items()
            if ci == bci and c != bulk_order["customer_id"]]
    check("bulk buyer is the single largest completed order",
          bulk["customer_id"] == bulk_order["customer_id"]
          and bulk["largest_order_pkr"] == bulk_order["amt"]
          and bulk["largest_order_date"] == bulk_order["order_date"]
          and bulk["largest_order_offset"]
          == month_index(bulk_order["d"]) - bci
          and bulk["cohort_customers"] == sizes[bci]
          and bulk["cohort_month"] == month_label(bci))
    check("bulk cohort mean/median LTV",
          close(bulk["cohort_mean_ltv_pkr"],
                sum(cohort_ltvs) / len(cohort_ltvs))
          and close(bulk["cohort_mean_ltv_excl_bulk_customer_pkr"],
                    sum(excl) / len(excl))
          and close(bulk["cohort_median_ltv_pkr"], median(cohort_ltvs))
          and bulk["cohort_mean_ltv_pkr"]
          > 2 * bulk["cohort_mean_ltv_excl_bulk_customer_pkr"])

    # --- README / guide carry the verified numbers -----------------------
    pool = {e["offset"]: e["retention_pct"]
            for e in summary["pooled_retention"]}
    needles = [
        f"{len(customers):,}", f"{len(cohort_of):,}", f"{len(orders):,}",
        f"PKR {summary['completed_revenue_pkr']:,}",
        f"{pool[1]:.2f}%", f"{pool[3]:.2f}%", f"{pool[6]:.2f}%",
        f"{pool[12]:.2f}%",
        f"{rp['mature_cohorts_6m_plus_pct']:.2f}%",
        f"{rp['all_cohorts_pct']:.2f}%",
        f"{promo['size']}", f"{promo['promo_share_pct']:.1f}%",
        f"PKR {bulk['largest_order_pkr']:,}",
        f"PKR {bulk['cohort_mean_ltv_pkr']:,.2f}",
        f"PKR {bulk['cohort_mean_ltv_excl_bulk_customer_pkr']:,.2f}",
        f"PKR {bulk['cohort_median_ltv_pkr']:,.0f}",
        f"{promo['retention_pct']['m3']:.2f}%",
        f"{promo['retention_pct']['m6']:.2f}%",
        f"{rp['retained_beyond_month0_pct']:.2f}%",
        f"{rp['median_days_to_second_order_mature_cohorts']:g} days",
        f"{dorm['dormant_180d_pct_of_cohort_customers']:.2f}%",
        f"{dorm['dormant_180d']:,}", f"{len(observable)} observable",
        "SAMPLE", "Bannu Bazaar Online", "right-censor",
    ]
    quality = {(r["dimension"], r["segment"]): r
               for r in summary["quality_comparison"]}
    for (dim, seg), r in quality.items():
        if dim == "era" and r["retention_m1_pct"] is not None:
            needles.append(f"m1 {r['retention_m1_pct']:.2f}%")
    chan_m3 = {seg: r["retention_m3_pct"]
               for (dim, seg), r in quality.items() if dim == "channel"}
    best = max(chan_m3, key=chan_m3.get)
    worst = min(chan_m3, key=chan_m3.get)
    needles += [f"{best} {chan_m3[best]:.2f}%",
                f"{worst} {chan_m3[worst]:.2f}%"]
    for needle in needles:
        check(f"README contains {needle!r}", needle in readme)
    for needle in ("SAMPLE", f"{len(cohort_of):,}",
                   f"PKR {summary['completed_revenue_pkr']:,}",
                   f"{pool[1]:.2f}%", f"{pool[3]:.2f}%",
                   f"{rp['mature_cohorts_6m_plus_pct']:.2f}%",
                   f"{promo['size']}", f"{dorm['dormant_180d']:,}",
                   f"{len(observable)} observable",
                   "right-censored"):
        check(f"guide contains {needle!r}", needle in guide)

    # --- artefacts ---------------------------------------------------------
    for name in ("chart_retention_heatmap.png",
                 "chart_retention_curves.png", "chart_ltv_curves.png"):
        data = (OUT / name).read_bytes()
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        check(f"{name} is a real PNG",
              data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 20_000
              and width > 1000 and height > 500,
              f"{width}x{height}")
    pdf = (OUT / "cohort_retention_guide.pdf").read_bytes()
    check("guide PDF is a real PDF",
          pdf[:5] == b"%PDF-" and len(pdf) > 50_000)
    pdf_text = ""
    for stream in re.findall(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        try:  # reportlab writes ASCII85 + Flate streams
            pdf_text += zlib.decompress(
                base64.a85decode(stream.strip(), adobe=True)
            ).decode("latin-1")
        except Exception:
            pass
    pdf_text = pdf_text.replace("\\(", "(").replace("\\)", ")")
    for needle in (f"{len(cohort_of):,}",
                   f"{summary['completed_revenue_pkr']:,}",
                   "SAMPLE", "right-censored"):
        check(f"guide PDF contains {needle!r}",
              needle.replace(",", "") in pdf_text.replace(",", "")
              or needle in pdf_text)
    lic = (ROOT / "LICENSE").read_bytes()
    canonical = ROOT.parents[3] / "LICENSE-all-rights-reserved.txt"
    check("LICENSE is the canonical 270-byte text",
          len(lic) == 270
          and (not canonical.exists()
               or lic == canonical.read_bytes()))

    # --- determinism + reproducibility ------------------------------------
    def digest(paths):
        h = hashlib.sha256()
        for p in paths:
            h.update(p.read_bytes())
        return h.hexdigest()
    raw_files = [RAW / "customers_SAMPLE.csv", RAW / "orders_SAMPLE.csv"]
    before = digest(raw_files)
    subprocess.run([PY, str(ROOT / "src" / "generate_data.py")],
                   check=True, capture_output=True)
    check("generator deterministic (seed 311)",
          digest(raw_files) == before)
    text_outputs = sorted(OUT.glob("lesson_*.csv")) + [
        OUT / "summary.json", OUT / "retention_triangle_wide_pct.csv",
        OUT / "cohort_retention_guide.md"]
    before = digest(text_outputs)
    subprocess.run([PY, str(ROOT / "src" / "build.py")],
                   check=True, capture_output=True)
    check("build reproducible (text outputs identical)",
          digest(text_outputs) == before)

    # every lesson SQL, executed against the rebuilt DB, must
    # reproduce its shipped CSV cell for cell
    conn = sqlite3.connect(ROOT / "data" / "demo.db")
    for sql_path in sorted((ROOT / "lessons").glob("*.sql")):
        cur = conn.execute(sql_path.read_text())
        header = [d[0] for d in cur.description]
        got = [[("" if v is None else str(v)) for v in row]
               for row in cur.fetchall()]
        with open(OUT / f"lesson_{sql_path.stem}.csv", newline="") as f:
            shipped = list(csv.reader(f))
        check(f"SQL {sql_path.name} reproduces its CSV",
              shipped == [header] + got)
    conn.close()

    # validator regressions: bad inputs fail cleanly by name,
    # identical duplicates are absorbed (never double-counted)
    cust_text = (RAW / "customers_SAMPLE.csv").read_text().splitlines()
    ord_text = (RAW / "orders_SAMPLE.csv").read_text().splitlines()

    def variant(cust_lines, ord_lines):
        with tempfile.TemporaryDirectory() as td:
            cp, op = Path(td) / "c.csv", Path(td) / "o.csv"
            if cust_lines is not None:
                cp.write_text("\n".join(cust_lines) + "\n")
            if ord_lines is not None:
                op.write_text("\n".join(ord_lines) + "\n")
            try:
                c, o, dup = load_inputs(cp, op)
                return ("ok", len(c), len(o), dup)
            except ValueError as exc:
                return ("fail", str(exc))

    def mutated(lines, idx, old, new):
        out = list(lines)
        out[idx] = out[idx].replace(old, new, 1)
        return out

    first_order = ord_text[1].split(",")
    cases = [
        ("unknown status rejected",
         cust_text, mutated(ord_text, 1, "Completed", "Pending"), "fail"),
        ("empty status rejected",
         cust_text, mutated(ord_text, 1, "Completed", ""), "fail"),
        ("lowercase status rejected",
         cust_text, mutated(ord_text, 1, "Completed", "completed"),
         "fail"),
        ("orphan order rejected",
         cust_text, mutated(ord_text, 1, first_order[1], "CUST-XXXX"),
         "fail"),
        ("bad amount rejected",
         cust_text,
         mutated(ord_text, 1, first_order[4], "abc"), "fail"),
        ("negative amount rejected",
         cust_text,
         mutated(ord_text, 1, first_order[4], "-500"), "fail"),
        ("fractional amount rejected",
         cust_text,
         mutated(ord_text, 1, first_order[4], "12.50"), "fail"),
        ("impossible date rejected",
         cust_text,
         mutated(ord_text, 1, first_order[2], "2025-13-45"), "fail"),
        ("non-ISO date rejected",
         cust_text,
         mutated(ord_text, 1, first_order[2], "15/06/2025"), "fail"),
        ("short row rejected",
         cust_text, ord_text + ["ORD-88888,CUST-0001,2025-06-01"],
         "fail"),
        ("extra column rejected",
         cust_text, [ord_text[0] + ",note"]
         + [ln + ",x" for ln in ord_text[1:]], "fail"),
        ("header-only orders rejected",
         cust_text, ord_text[:1], "fail"),
        ("missing orders file rejected", cust_text, None, "fail"),
        ("conflicting duplicate order rejected",
         cust_text, ord_text + [ord_text[1].replace(
             first_order[4], "99999")], "fail"),
        ("conflicting duplicate customer rejected",
         cust_text + [cust_text[1].replace("Organic", "Social")],
         ord_text, "fail"),
        ("signup after first order rejected",
         mutated(cust_text, 1, cust_text[1].split(",")[5],
                 "2026-06-01"), ord_text, "fail"),
    ]
    for name, cl, ol, want in cases:
        got = variant(cl, ol)
        check(f"validator: {name}", got[0] == want, str(got)[:160])
    got = variant(cust_text + [cust_text[1]], ord_text + [ord_text[1]])
    check("validator: identical duplicates absorbed, not counted",
          got[0] == "ok" and got[1] == len(customers)
          and got[2] == len(orders)
          and got[3] == {"customers": 1, "orders": 1}, str(got))

    print(f"checks: {PASSED + len(FAILED)} total, "
          f"{PASSED} passed, {len(FAILED)} failed")
    for failure in FAILED[:40]:
        print("FAIL", failure)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
