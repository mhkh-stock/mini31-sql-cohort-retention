"""Build pipeline for Mini #31 — SQL Cohort Retention Pack.

Validates the SAMPLE CSVs (src/validate.py), loads them into
SQLite (data/demo.db, gitignored), runs the 10 numbered lessons in
lessons/ to outputs/lesson_*.csv, then writes outputs/summary.json,
the wide retention triangle, 3 charts, and the cohort-retention
guide (.md + .pdf).

Retention definition (stated in data/schema.sql, used everywhere):
active = COMPLETED order only; cohort = first completed month;
cancelled/refunded never count; unobservable (right-censored)
triangle cells are absent, never zero.

Everything in the outputs is derived from the input files: the
window, eras (cohort window in thirds), the promo cohort (highest
Promo Campaign share), the bulk buyer (largest completed order)
and every chart/guide number. All outputs are staged and swapped
in only on full success, so a bad input leaves the previous
demo.db and outputs untouched with a clean one-line FAIL.

Run: python3 src/build.py
"""

import calendar
import csv
import json
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate import CUSTOMER_COLUMNS, ORDER_COLUMNS, load_inputs

ROOT = Path(__file__).resolve().parent.parent


def q(conn, sql, args=()):
    return conn.execute(sql, args).fetchall()


def one(conn, sql, args=()):
    return conn.execute(sql, args).fetchone()[0]


def write_csv(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return None
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def month_label(idx):
    return f"{(idx - 1) // 12:04d}-{idx - ((idx - 1) // 12) * 12:02d}"


def month_name(label):
    names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
             "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return f"{names[int(label[5:7]) - 1]} {label[:4]}"


def pooled_retention(conn, offset):
    """Active at offset / customers in cohorts old enough to reach it."""
    active, denom = q(conn, """
        SELECT COALESCE(SUM(a.active_customers), 0),
               (SELECT SUM(cohort_size) FROM v_cohort_sizes
                 WHERE cohort_index + ? <=
                       (SELECT MAX(month_index) FROM v_completed_orders))
        FROM v_cohort_activity a WHERE a.month_offset = ?""",
        (offset, offset))[0]
    if not denom:
        return None
    return {"offset": offset, "active_customers": active,
            "observable_customers": denom,
            "retention_pct": round(100.0 * active / denom, 2)}


def main(root=ROOT):
    root = Path(root)
    raw, out, lessons = (root / "data" / "raw", root / "outputs",
                         root / "lessons")
    db = root / "data" / "demo.db"
    try:
        customers, orders, duplicates = load_inputs(
            raw / "customers_SAMPLE.csv", raw / "orders_SAMPLE.csv")
    except ValueError as exc:
        raise SystemExit(f"FAIL: {exc}") from None

    stage = Path(tempfile.mkdtemp(prefix=".build-stage-", dir=root))
    tmp_db = db.with_suffix(".tmp.db")
    try:
        summary = build(root, stage, tmp_db, customers, orders, duplicates)
        # full success: swap staged outputs and the DB into place
        out.mkdir(parents=True, exist_ok=True)
        for f in sorted(stage.iterdir()):
            shutil.move(str(f), out / f.name)
        tmp_db.replace(db)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        tmp_db.unlink(missing_ok=True)
    print(f"customers={summary['raw']['customers']} "
          f"orders={summary['raw']['orders']} "
          f"cohort_customers={summary['cohort_customers']} "
          f"revenue=PKR {summary['completed_revenue_pkr']:,}")
    print("build OK -> outputs/ (demo.db rebuilt, gitignored)")
    return summary


def build(root, stage, tmp_db, customers, orders, duplicates):
    lessons = root / "lessons"
    tmp_db.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp_db)
    try:
        conn.executescript((root / "data" / "schema.sql").read_text())
        conn.executemany(
            f"INSERT INTO raw_customers VALUES "
            f"({','.join('?' * len(CUSTOMER_COLUMNS))})",
            [[c[k] for k in CUSTOMER_COLUMNS] for c in customers])
        conn.executemany(
            f"INSERT INTO raw_orders VALUES "
            f"({','.join('?' * len(ORDER_COLUMNS))})",
            [[o[k] for k in ORDER_COLUMNS] for o in orders])
        conn.commit()

        # --- run the 10 lessons ---------------------------------------
        lesson_rows, lesson_data = {}, {}
        for sql_path in sorted(lessons.glob("*.sql")):
            cur = conn.execute(sql_path.read_text())
            header = [d[0] for d in cur.description]
            rows = cur.fetchall()
            stem = sql_path.stem
            write_csv(stage / f"lesson_{stem}.csv", header, rows)
            lesson_rows[stem] = len(rows)
            lesson_data[stem] = (header, rows)
            print(f"lesson {stem}: {len(rows)} rows")

        # --- derived window -------------------------------------------
        sizes = q(conn, "SELECT cohort_month, cohort_index, cohort_size "
                        "FROM v_cohort_sizes ORDER BY cohort_month")
        first_idx = sizes[0][1]
        last_idx = one(conn, "SELECT MAX(month_index) "
                             "FROM v_completed_orders")
        span = last_idx - first_idx + 1
        last_year, last_month = (last_idx - 1) // 12, \
            last_idx - ((last_idx - 1) // 12) * 12
        as_of = (f"{last_year:04d}-{last_month:02d}-"
                 f"{calendar.monthrange(last_year, last_month)[1]:02d}")

        # --- headline numbers -----------------------------------------
        by_status = {s: {"orders": n, "amount_pkr": amt}
                     for s, n, amt in q(
                         conn, "SELECT status, COUNT(*), "
                               "SUM(order_amount_pkr) FROM raw_orders "
                               "GROUP BY status")}
        for status in ("Completed", "Cancelled", "Refunded"):
            by_status.setdefault(status, {"orders": 0, "amount_pkr": 0})
        cohort_customers = one(conn, "SELECT COUNT(*) FROM v_customer_cohort")
        activity = {(r[0], r[1]): r[2] for r in q(
            conn, "SELECT cohort_month, month_offset, active_customers "
                  "FROM v_cohort_activity")}
        size_of = {m: s for m, _, s in sizes}
        index_of = {m: i for m, i, _ in sizes}

        # promo cohort = highest Promo Campaign share (ties: larger
        # cohort, then earliest) -- derived, never typed
        promo_counts = dict(q(conn, """
            SELECT cohort_month, COUNT(*) FROM v_customer_cohort
             WHERE acquisition_channel = 'Promo Campaign'
             GROUP BY cohort_month"""))
        promo_month = max(
            size_of, key=lambda m: (promo_counts.get(m, 0) / size_of[m],
                                    size_of[m], -index_of[m]))
        promo = {
            "cohort_month": promo_month,
            "size": size_of[promo_month],
            "promo_campaign_customers": promo_counts.get(promo_month, 0),
            "promo_share_pct": round(
                100.0 * promo_counts.get(promo_month, 0)
                / size_of[promo_month], 1),
            "retention_pct": {
                f"m{k}": (round(100.0 * activity.get((promo_month, k), 0)
                                 / size_of[promo_month], 2)
                          if index_of[promo_month] + k <= last_idx
                          else None)
                for k in (1, 3, 6)},
        }

        # bulk buyer = largest completed order; cohort mean LTV with
        # the buyer, without the buyer (customer excluded), median
        bulk = q(conn, """
            SELECT customer_id, order_date, order_amount_pkr
            FROM raw_orders WHERE status = 'Completed'
            ORDER BY order_amount_pkr DESC, order_date, order_id
            LIMIT 1""")[0]
        bulk_cohort = one(conn, "SELECT cohort_month FROM v_customer_cohort "
                                "WHERE customer_id = ?", (bulk[0],))
        ltvs = [r[0] for r in q(conn, """
            SELECT (SELECT SUM(order_amount_pkr) FROM v_completed_orders o
                     WHERE o.customer_id = cc.customer_id)
            FROM v_customer_cohort cc WHERE cc.cohort_month = ?
            ORDER BY 1""", (bulk_cohort,))]
        ltvs_ex = [r[0] for r in q(conn, """
            SELECT (SELECT SUM(order_amount_pkr) FROM v_completed_orders o
                     WHERE o.customer_id = cc.customer_id)
            FROM v_customer_cohort cc
            WHERE cc.cohort_month = ? AND cc.customer_id <> ?
            ORDER BY 1""", (bulk_cohort, bulk[0]))]
        bulk_offset = (int(bulk[1][:4]) * 12 + int(bulk[1][5:7])
                       - index_of[bulk_cohort])

        repeat = {r[0]: r for r in lesson_data["07_repeat_purchase_rate"][1]
                  if str(r[0]).startswith("ALL")}
        mature_row = repeat.get("ALL mature cohorts (6+ months observable)")

        def days_to_second(where=""):
            return sorted(r[0] for r in q(conn, f"""
                WITH ranked AS (
                  SELECT o.customer_id, o.order_date,
                         ROW_NUMBER() OVER (PARTITION BY o.customer_id
                                            ORDER BY o.order_date,
                                                     o.order_id) rn,
                         MIN(o.order_date) OVER
                             (PARTITION BY o.customer_id) fd
                  FROM v_completed_orders o
                  JOIN v_customer_cohort cc
                    ON cc.customer_id = o.customer_id {where})
                SELECT CAST(julianday(order_date) - julianday(fd)
                            AS INTEGER)
                FROM ranked WHERE rn = 2"""))
        days = days_to_second()
        mature_days = days_to_second(
            "WHERE (SELECT MAX(month_index) FROM v_completed_orders) "
            "- cc.cohort_index >= 6")
        dormant = q(conn, """
            SELECT SUM(days > 90), SUM(days > 180) FROM (
              SELECT CAST(julianday(?) - julianday(MAX(order_date))
                          AS INTEGER) AS days
              FROM v_completed_orders GROUP BY customer_id)""",
            (as_of,))[0]
        cells_observable = lesson_rows["03_retention_triangle_counts"]
        quality = [dict(zip(lesson_data["09_cohort_quality_comparison"][0], r))
                   for r in lesson_data["09_cohort_quality_comparison"][1]]

        summary = {
            "pack": "Mini #31 — SQL Cohort Retention Pack",
            "store_sample": "Bannu Bazaar Online (fictional, SAMPLE data only)",
            "engine": "pure SQL on SQLite",
            "window": {"first_month": month_label(first_idx),
                       "last_month": month_label(last_idx),
                       "months": span, "cohort_months": len(sizes),
                       "as_of": as_of},
            "definition": ("active = Completed order only; cohort = month "
                           "of first Completed order; Cancelled/Refunded "
                           "excluded; unobservable triangle cells absent "
                           "(right-censoring)"),
            "raw": {"customers": len(customers), "orders": len(orders),
                    "duplicates_absorbed": duplicates,
                    "by_status": by_status},
            "cohort_customers": cohort_customers,
            "never_completed_customers": len(customers) - cohort_customers,
            "had_prior_cancelled_or_refunded_attempt": sum(
                r[4] or 0 for r in lesson_data["01_cohort_assignment"][1]),
            "cohort_sizes": {m: s for m, _, s in sizes},
            "completed_revenue_pkr": by_status["Completed"]["amount_pkr"],
            "pooled_retention": [r for r in (pooled_retention(conn, k)
                                             for k in (1, 2, 3, 6, 12))
                                 if r is not None],
            "repeat_purchase": {
                "all_cohorts_pct": repeat["ALL cohorts"][3],
                "retained_beyond_month0_pct": repeat["ALL cohorts"][5],
                "mature_cohorts_6m_plus_pct":
                    mature_row[3] if mature_row else None,
                "mature_customers": mature_row[1] if mature_row else 0,
                "median_days_to_second_order": median(days),
                "repeaters": len(days),
                "median_days_to_second_order_mature_cohorts":
                    median(mature_days),
                "mature_repeaters": len(mature_days)},
            "promo_cohort": promo,
            "bulk_buyer": {
                "customer_id": bulk[0], "cohort_month": bulk_cohort,
                "largest_order_date": bulk[1],
                "largest_order_offset": bulk_offset,
                "largest_order_pkr": bulk[2],
                "cohort_customers": len(ltvs),
                "cohort_mean_ltv_pkr": round(sum(ltvs) / len(ltvs), 2),
                "cohort_mean_ltv_excl_bulk_customer_pkr":
                    round(sum(ltvs_ex) / len(ltvs_ex), 2) if ltvs_ex else None,
                "cohort_median_ltv_pkr": median(ltvs)},
            "dormant_as_of_window_end": {
                "as_of": as_of,
                "dormant_90d": dormant[0], "dormant_180d": dormant[1],
                "dormant_180d_pct_of_cohort_customers":
                    round(100.0 * dormant[1] / cohort_customers, 2)},
            "triangle": {"observable_cells": cells_observable,
                         "full_grid_cells": len(sizes) * span,
                         "censored_cells": len(sizes) * span
                         - cells_observable},
            "quality_comparison": quality,
            "lesson_rows": lesson_rows,
        }
        (stage / "summary.json").write_text(
            json.dumps(summary, indent=2) + "\n")

        # --- wide retention-% triangle (blank = censored) --------------
        pct = {(r[0], r[2]): r[4]
               for r in lesson_data["04_retention_triangle_pct"][1]}
        write_csv(stage / "retention_triangle_wide_pct.csv",
                  ["cohort_month", "cohort_size"]
                  + [f"m{k}" for k in range(span)],
                  [[m, s] + [pct.get((m, k), "") for k in range(span)]
                   for m, _, s in sizes])

        make_charts(conn, stage, summary, lesson_data)
        make_guide(stage, summary)
        return summary
    finally:
        conn.close()


def era_ranges(summary):
    """Era (label, first cohort index, last cohort index) thirds,
    matching Lesson 9: width = ceil(span / 3) cohort months."""
    sizes = summary["cohort_sizes"]
    idx = {m: int(m[:4]) * 12 + int(m[5:7]) for m in sizes}
    first, last = min(idx.values()), max(idx.values())
    width = (last - first + 3) // 3
    labels = [r["segment"] for r in summary["quality_comparison"]
              if r["dimension"] == "era"]
    ranges = []
    for era_no, label in enumerate(labels):
        lo = first + era_no * width
        hi = min(first + (era_no + 1) * width - 1, last)
        ranges.append((label, lo, hi))
    return ranges


def make_charts(conn, stage, summary, lesson_data):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    sizes = list(summary["cohort_sizes"].items())
    months = [m for m, _ in sizes]
    span = summary["window"]["months"]
    promo_month = summary["promo_cohort"]["cohort_month"]
    pct = {(r[0], r[2]): r[4]
           for r in lesson_data["04_retention_triangle_pct"][1]}

    # 1) retention heatmap; censored cells grey, never zero-coloured
    grid = np.full((len(months), span), np.nan)
    for i, m in enumerate(months):
        for k in range(span):
            if (m, k) in pct:
                grid[i, k] = pct[(m, k)]
    fig, ax = plt.subplots(figsize=(11, 7))
    ax.set_facecolor("#d9d9d9")
    # colour scale capped at 50% so m1+ differences stay visible;
    # offset 0 (100% by definition) saturates, values are annotated
    im = ax.imshow(np.ma.masked_invalid(grid), cmap="YlGnBu",
                   vmin=0, vmax=50, aspect="auto")
    for i in range(len(months)):
        for k in range(span):
            if not np.isnan(grid[i, k]):
                ax.text(k, i, f"{grid[i, k]:.0f}", ha="center",
                        va="center", fontsize=6.5,
                        color="white" if grid[i, k] > 32 else "#123")
    ax.set_xticks(range(span), [f"m{k}" for k in range(span)], fontsize=8)
    ax.set_yticks(range(len(months)),
                  [f"{m} (n={s})" for m, s in sizes], fontsize=8)
    ax.set_xlabel("months since first completed order (offset)")
    ax.set_ylabel("cohort (first completed order month)")
    ax.set_title("Cohort retention % — Bannu Bazaar Online (SAMPLE)\n"
                 "grey = not observable yet (right-censored), not zero; "
                 f"{month_name(promo_month)} = promo cohort")
    fig.colorbar(im, ax=ax,
                 label="retention % of cohort (scale capped at 50%)")
    fig.tight_layout()
    fig.savefig(stage / "chart_retention_heatmap.png", dpi=160)
    plt.close(fig)

    # 2) retention curves: pooled by era + the promo cohort alone
    fig, ax = plt.subplots(figsize=(10, 4.6))
    for label, lo, hi in era_ranges(summary):
        xs, ys = [], []
        for k in range(span):
            active, denom = q(conn, """
                SELECT COALESCE(SUM(a.active_customers), 0),
                       (SELECT SUM(cohort_size) FROM v_cohort_sizes
                         WHERE cohort_index BETWEEN ? AND ?
                           AND cohort_index + ? <=
                               (SELECT MAX(month_index)
                                  FROM v_completed_orders))
                FROM v_cohort_activity a
                WHERE a.month_offset = ?
                  AND a.cohort_index BETWEEN ? AND ?""",
                (lo, hi, k, k, lo, hi))[0]
            if denom:
                xs.append(k)
                ys.append(100.0 * active / denom)
        ax.plot(xs, ys, marker="o", ms=3.5, label=label)
    xs = [k for k in range(span) if (promo_month, k) in pct]
    ax.plot(xs, [pct[(promo_month, k)] for k in xs], "--", marker="s",
            ms=3.5, color="#c0392b",
            label=f"Promo cohort {month_name(promo_month)} alone")
    ax.set_xlabel("months since first completed order (offset)")
    ax.set_ylabel("retention % (observable denominator)")
    ax.set_title("Retention curves by cohort era — SAMPLE data\n"
                 "each point uses only cohorts old enough to reach it")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(stage / "chart_retention_curves.png", dpi=160)
    plt.close(fig)

    # 3) cumulative LTV curves for selected cohorts (bulk jump visible)
    ltv = {}
    for r in lesson_data["06_cumulative_ltv_per_customer"][1]:
        ltv.setdefault(r[0], []).append((r[2], r[5]))
    bulk = summary["bulk_buyer"]
    ranges = era_ranges(summary)
    recent_start = month_label(ranges[-1][1]) if ranges else months[-1]
    selected = []
    for m, role in [(months[0], ""), (bulk["cohort_month"], " (bulk buyer)"),
                    (promo_month, " (promo)"), (recent_start, "")]:
        if m in ltv and m not in [s for s, _ in selected]:
            selected.append((m, role))
    fig, ax = plt.subplots(figsize=(10, 4.6))
    for m, role in selected:
        pts = sorted(ltv[m])
        ax.plot([p[0] for p in pts], [p[1] for p in pts],
                "--" if role == " (promo)" else "-",
                marker="o", ms=3.5, label=m + role)
    bulk_pts = dict(ltv[bulk["cohort_month"]])
    offset = bulk["largest_order_offset"]
    ymax = max(v for pts in ltv.values() for _, v in pts)
    ax.annotate(f"one PKR {bulk['largest_order_pkr']:,} order\n"
                "bends the mean; median barely moves",
                xy=(offset, bulk_pts[offset]),
                xytext=(min(offset + 2.5, max(span - 4, offset + 0.5)),
                        ymax * 0.55),
                fontsize=8, arrowprops={"arrowstyle": "->"})
    ax.set_xlabel("months since first completed order (offset)")
    ax.set_ylabel("cumulative LTV per cohort customer (PKR, mean)")
    ax.set_title("Cumulative LTV curves, selected cohorts — SAMPLE data")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(stage / "chart_ltv_curves.png", dpi=160)
    plt.close(fig)


def make_guide(stage, summary):
    s, b, p = summary, summary["bulk_buyer"], summary["promo_cohort"]
    w = s["window"]
    pool = {r["offset"]: r for r in summary["pooled_retention"]}
    pooled_line = " / ".join(
        f"m{k} {pool[k]['retention_pct']:.2f}%"
        for k in (1, 3, 6, 12) if k in pool)
    rp = s["repeat_purchase"]
    lines = [
        "# Mini #31 guide — cohort retention in pure SQL", "",
        f"SAMPLE data only (fictional Bannu Bazaar Online). "
        f"{w['cohort_months']} cohort months, {w['first_month']} to "
        f"{w['last_month']}, SQLite.", "",
        "## The definition (one, everywhere)", "",
        "- Active in a month = at least one **Completed** order that month.",
        "- Cohort = month of the first **Completed** order. Cancelled and",
        "  Refunded orders never create activity, a cohort, or revenue.",
        "- Offset = calendar months since the cohort month (0 = cohort month).",
        f"- Cells beyond {w['last_month']} are **absent** (right-censored), "
        "never zero.", "",
        "## Run it", "", "```bash",
        "pip install -r requirements.txt",
        "python3 src/generate_data.py   # deterministic SAMPLE CSVs (seed 311)",
        "python3 src/build.py           # lessons, charts, guide, summary",
        "python3 src/checks.py          # independent verification, all pass",
        "```", "",
        "## Headline numbers (SAMPLE)", "",
        "| Measure | Value |", "|---|---|",
        f"| Customers in file | {s['raw']['customers']:,} "
        f"({s['never_completed_customers']} never completed an order, "
        "so no cohort) |",
        f"| Cohort customers | {s['cohort_customers']:,} in "
        f"{w['cohort_months']} cohorts |",
        f"| Orders | {s['raw']['orders']:,} "
        f"({s['raw']['by_status']['Completed']['orders']:,} Completed, "
        f"{s['raw']['by_status']['Cancelled']['orders']} Cancelled, "
        f"{s['raw']['by_status']['Refunded']['orders']} Refunded) |",
        f"| Completed revenue | PKR {s['completed_revenue_pkr']:,} |",
        f"| Pooled retention | {pooled_line} (observable denominators) |",
    ]
    if rp["mature_cohorts_6m_plus_pct"] is not None:
        lines.append(
            f"| Repeat-purchase rate, mature cohorts (reached month 6) | "
            f"{rp['mature_cohorts_6m_plus_pct']:.2f}% "
            f"({rp['mature_customers']:,} customers) |")
    if rp["median_days_to_second_order"] is not None:
        lines.append(
            f"| Median days to second order | "
            f"{rp['median_days_to_second_order']:g} among "
            f"{rp['repeaters']:,} repeaters"
            + (f"; {rp['median_days_to_second_order_mature_cohorts']:g} "
               f"among mature-cohort repeaters (recent cohorts can only "
               f"show fast second orders, so the all-cohort median is "
               f"biased down)" if rp[
                   "median_days_to_second_order_mature_cohorts"] is not None
               else "") + " |")
    lines += [
        f"| Promo cohort {p['cohort_month']} | {p['size']} customers, "
        f"{p['promo_share_pct']:.1f}% Promo Campaign"
        + (f", m1 retention {p['retention_pct']['m1']:.2f}%"
           if p["retention_pct"]["m1"] is not None else "") + " |",
        f"| Bulk buyer | one PKR {b['largest_order_pkr']:,} order in the "
        f"{b['cohort_month']} cohort: mean LTV PKR "
        f"{b['cohort_mean_ltv_pkr']:,.0f} vs PKR "
        f"{b['cohort_mean_ltv_excl_bulk_customer_pkr']:,.0f} without that "
        f"customer; median PKR {b['cohort_median_ltv_pkr']:,.0f} |",
        f"| Dormant 180d+ at {w['as_of']} | "
        f"{s['dormant_as_of_window_end']['dormant_180d']:,} customers "
        f"({s['dormant_as_of_window_end']['dormant_180d_pct_of_cohort_customers']:.2f}%) |",
        f"| Triangle | {s['triangle']['observable_cells']} observable cells, "
        f"{s['triangle']['censored_cells']} censored of "
        f"{s['triangle']['full_grid_cells']} |", "",
        "## How to read the triangle", "",
        "Across a row: one cohort decaying with age. Down a column: cohorts",
        "compared at the same age — the only fair comparison. The grey",
        "lower-right of the heatmap is the future: those cells do not exist",
        "yet, and treating them as zeros is the classic cohort-analysis lie.",
        "Offset 0 is 100% by definition, not by performance. Era and",
        "channel rates in Lesson 9 show the observable denominator for",
        "each offset, because a recent segment's m3/m6 rate rests only",
        "on its oldest cohorts.", "",
        "## The 10 lessons", "",
        "| # | Lesson | Rows |", "|---|---|---|",
    ]
    titles = {
        "01_cohort_assignment": "Cohort assignment (first completed month)",
        "02_cohort_size": "Cohort size + channel mix",
        "03_retention_triangle_counts": "Retention triangle, counts",
        "04_retention_triangle_pct": "Retention triangle, %",
        "05_revenue_per_cohort_month": "Revenue per cohort-month",
        "06_cumulative_ltv_per_customer": "Cumulative LTV per customer",
        "07_repeat_purchase_rate": "Repeat-purchase rate",
        "08_time_to_second_order": "Time to second order",
        "09_cohort_quality_comparison": "Cohort quality: era + channel",
        "10_churn_risk_dormant": "Churn-risk / dormant slice",
    }
    for stem, title in titles.items():
        lines.append(f"| {stem[:2]} | {title} (`lessons/{stem}.sql`) "
                     f"| {s['lesson_rows'][stem]} |")
    lines += ["", "## Honest limits", "",
              "- SAMPLE data with planted traps; patterns show method,",
              "  not a real store's behaviour.",
              "- Retention here is monthly activity, not subscription",
              "  survival: a customer can skip months and return.",
              "- LTV is revenue, not profit: no costs, refunds excluded",
              "  by definition, no discounting.",
              "- Dormant is a recency slice, not a churn prediction model.",
              "- Channel is acquisition channel as recorded; no attribution",
              "  model is claimed.", ""]
    (stage / "cohort_retention_guide.md").write_text("\n".join(lines))

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (Image, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)
    styles = getSampleStyleSheet()
    body, h1, h2 = styles["BodyText"], styles["Title"], styles["Heading2"]
    body.fontSize = 9.5
    doc = SimpleDocTemplate(str(stage / "cohort_retention_guide.pdf"),
                            pagesize=A4, topMargin=15 * mm,
                            bottomMargin=15 * mm)
    story = [Paragraph("Mini #31 — SQL Cohort Retention Pack", h1),
             Paragraph("Bannu Bazaar Online is a fictional store; every "
                       f"number below is SAMPLE data (seed 311), "
                       f"{w['first_month']} to {w['last_month']}, "
                       "pure SQL on SQLite.", body),
             Spacer(1, 4 * mm),
             Paragraph("The definition", h2),
             Paragraph("Active = at least one Completed order in the month. "
                       "Cohort = month of the first Completed order. "
                       "Cancelled and Refunded orders never count. "
                       f"Triangle cells beyond {w['last_month']} are absent "
                       "(right-censored), never zero.", body),
             Spacer(1, 3 * mm), Paragraph("Headline numbers (SAMPLE)", h2)]
    table_data = [["Measure", "Value"]] + [
        [ln.split("|")[1].strip(), ln.split("|")[2].strip()]
        for ln in lines if ln.startswith("| ") and "Measure" not in ln
        and "Lesson" not in ln and ln.count("|") == 3]
    t = Table(table_data, colWidths=[62 * mm, 108 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f4e79")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b0b0b0")),
        ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [t, Spacer(1, 4 * mm),
              Paragraph("Retention heatmap (grey = censored)", h2),
              Image(str(stage / "chart_retention_heatmap.png"),
                    width=170 * mm, height=108 * mm),
              Spacer(1, 3 * mm), Paragraph("Retention curves", h2),
              Image(str(stage / "chart_retention_curves.png"),
                    width=170 * mm, height=78 * mm),
              Spacer(1, 3 * mm), Paragraph("Cumulative LTV curves", h2),
              Image(str(stage / "chart_ltv_curves.png"),
                    width=170 * mm, height=78 * mm),
              Spacer(1, 3 * mm), Paragraph("Honest limits", h2),
              Paragraph("Monthly activity retention, not subscription "
                        "survival. LTV is revenue, not profit. Dormant "
                        "is a recency slice, not a churn model. The "
                        "promo cohort and the one bulk buyer are planted "
                        "traps, reported — not removed to flatter the "
                        "numbers.", body)]
    doc.build(story)


if __name__ == "__main__":
    main()
