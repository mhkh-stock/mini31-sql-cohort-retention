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

import csv
import hashlib
import json
import subprocess
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW, OUT = ROOT / "data" / "raw", ROOT / "outputs"
PY = sys.executable
WINDOW_END = date(2025, 12, 31)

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
    customers = rows(RAW / "customers_SAMPLE.csv")
    orders = rows(RAW / "orders_SAMPLE.csv")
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
        "full_grid_cells": len(cohort_idxs) ** 2,
        "censored_cells": len(cohort_idxs) ** 2 - len(observable)})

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
        for k in range(len(cohort_idxs)):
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
                  and close(r["pct_of_repeaters"], 100.0 * n / len(days)))
        else:
            check("L8 no second order",
                  int(r["customers"]) == len(cohort_of) - len(days))
    check("summary median days to second",
          rp["median_days_to_second_order"] == median(days)
          and rp["repeaters"] == len(days))

    # --- Lesson 9: era + channel quality --------------------------------
    def era(ci):
        label = month_label(ci)
        return ("Early (Jul-Dec 2024)" if label <= "2024-12" else
                "Middle (Jan-Jun 2025)" if label <= "2025-06" else
                "Recent (Jul-Dec 2025)")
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
    check("summary quality = lesson 9",
          len(summary["quality_comparison"]) == len(segments))

    # --- Lesson 10: dormant ---------------------------------------------
    last = {cid: max(o["d"] for o in cust_orders[cid]) for cid in cohort_of}
    for r in rows(OUT / "lesson_10_churn_risk_dormant.csv"):
        ci = month_index(date.fromisoformat(r["cohort_month"] + "-01"))
        members = [c for c, c2 in cohort_of.items() if c2 == ci]
        d90 = [c for c in members if (WINDOW_END - last[c]).days > 90]
        d180 = [c for c in members if (WINDOW_END - last[c]).days > 180]
        check(f"L10 {r['cohort_month']}",
              int(r["customers"]) == len(members)
              and int(r["dormant_90d"]) == len(d90)
              and int(r["dormant_180d"]) == len(d180)
              and int(r["active_last_90d"]) == len(members) - len(d90)
              and int(r["historical_revenue_of_dormant_180d_pkr"])
              == sum(ltv[c] for c in d180))
    dorm = summary["dormant_as_of_window_end"]
    check("summary dormant",
          dorm["dormant_90d"] == sum(
              1 for c in cohort_of if (WINDOW_END - last[c]).days > 90)
          and dorm["dormant_180d"] == sum(
              1 for c in cohort_of if (WINDOW_END - last[c]).days > 180))

    # --- planted traps ----------------------------------------------------
    promo_ci = month_index(date(2025, 3, 1))
    promo = summary["promo_cohort_2025_03"]
    check("promo cohort size is the max and ~2x normal",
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
          and bulk["cohort_month"] == month_label(bci))
    check("bulk cohort mean/median LTV",
          close(bulk["cohort_mean_ltv_pkr"],
                sum(cohort_ltvs) / len(cohort_ltvs))
          and close(bulk["cohort_mean_ltv_excl_bulk_pkr"],
                    sum(excl) / len(excl))
          and close(bulk["cohort_median_ltv_pkr"], median(cohort_ltvs))
          and bulk["cohort_mean_ltv_pkr"]
          > 2 * bulk["cohort_mean_ltv_excl_bulk_pkr"])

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
        f"PKR {bulk['cohort_mean_ltv_excl_bulk_pkr']:,.2f}",
        f"{dorm['dormant_180d']:,}", f"{len(observable)} observable",
        "SAMPLE", "Bannu Bazaar Online", "right-censor",
    ]
    for needle in needles:
        check(f"README contains {needle!r}", needle in readme)
    for needle in ("SAMPLE", f"{len(cohort_of):,}",
                   f"PKR {summary['completed_revenue_pkr']:,}"):
        check(f"guide contains {needle!r}", needle in guide)

    # --- artefacts ---------------------------------------------------------
    for name in ("chart_retention_heatmap.png",
                 "chart_retention_curves.png", "chart_ltv_curves.png"):
        data = (OUT / name).read_bytes()
        check(f"{name} is a real PNG",
              data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 20_000)
    pdf = (OUT / "cohort_retention_guide.pdf").read_bytes()
    check("guide PDF is a real PDF",
          pdf[:5] == b"%PDF-" and len(pdf) > 50_000)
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

    print(f"checks: {PASSED + len(FAILED)} total, "
          f"{PASSED} passed, {len(FAILED)} failed")
    for failure in FAILED[:40]:
        print("FAIL", failure)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
