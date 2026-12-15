"""Build pipeline for Mini #31 — SQL Cohort Retention Pack.

Loads the SAMPLE CSVs into SQLite (data/demo.db, gitignored),
runs the 10 numbered lessons in lessons/ to outputs/lesson_*.csv,
then writes outputs/summary.json, the wide retention triangle,
3 charts, and the cohort-retention guide (.md + .pdf).

Retention definition (stated in data/schema.sql, used everywhere):
active = COMPLETED order only; cohort = first completed month;
cancelled/refunded never count; unobservable (right-censored)
triangle cells are absent, never zero.

Run: python3 src/build.py
"""

import csv
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW, OUT, LESSONS = ROOT / "data" / "raw", ROOT / "outputs", ROOT / "lessons"
DB = ROOT / "data" / "demo.db"
WINDOW_END = "2025-12-31"


def load_csv(conn, table, path, columns):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or set(rows[0]) != set(columns):
        raise SystemExit(f"{path.name}: expected columns {columns}, "
                         f"got {sorted(rows[0]) if rows else 'empty'}")
    conn.executemany(
        f"INSERT INTO {table} VALUES ({','.join('?' * len(columns))})",
        [[r[c] for c in columns] for r in rows])
    return len(rows)


def q(conn, sql, args=()):
    return conn.execute(sql, args).fetchall()


def one(conn, sql, args=()):
    return conn.execute(sql, args).fetchone()[0]


def write_csv(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def pooled_retention(conn, offset):
    """Active at offset / customers in cohorts old enough to reach it."""
    row = q(conn, """
        SELECT COALESCE(SUM(a.active_customers), 0),
               (SELECT SUM(cohort_size) FROM v_cohort_sizes
                 WHERE cohort_index + ? <=
                       (SELECT MAX(month_index) FROM v_completed_orders))
        FROM v_cohort_activity a WHERE a.month_offset = ?""",
        (offset, offset))[0]
    active, denom = row
    return {"offset": offset, "active_customers": active,
            "observable_customers": denom,
            "retention_pct": round(100.0 * active / denom, 2)}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = DB.with_suffix(".tmp.db")
    tmp.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp)
    conn.executescript((ROOT / "data" / "schema.sql").read_text())
    n_cust = load_csv(conn, "raw_customers", RAW / "customers_SAMPLE.csv",
                      ["customer_id", "customer_name", "city", "segment",
                       "acquisition_channel", "signup_date"])
    n_orders = load_csv(conn, "raw_orders", RAW / "orders_SAMPLE.csv",
                        ["order_id", "customer_id", "order_date", "status",
                         "order_amount_pkr"])
    conn.commit()

    # --- run the 10 lessons -------------------------------------------
    lesson_rows, lesson_data = {}, {}
    for sql_path in sorted(LESSONS.glob("*.sql")):
        cur = conn.execute(sql_path.read_text())
        header = [d[0] for d in cur.description]
        rows = cur.fetchall()
        stem = sql_path.stem
        write_csv(OUT / f"lesson_{stem}.csv", header, rows)
        lesson_rows[stem] = len(rows)
        lesson_data[stem] = (header, rows)
        print(f"lesson {stem}: {len(rows)} rows")

    # --- headline numbers ---------------------------------------------
    by_status = {s: {"orders": n, "amount_pkr": amt} for s, n, amt in q(
        conn, "SELECT status, COUNT(*), SUM(order_amount_pkr) "
              "FROM raw_orders GROUP BY status")}
    cohort_customers = one(conn, "SELECT COUNT(*) FROM v_customer_cohort")
    sizes = q(conn, "SELECT cohort_month, cohort_size FROM v_cohort_sizes "
                    "ORDER BY cohort_month")
    promo = dict(q(conn, """
        SELECT 'size', cohort_size FROM v_cohort_sizes
         WHERE cohort_month = '2025-03'
        UNION ALL SELECT 'promo_customers', COUNT(*)
          FROM v_customer_cohort
         WHERE cohort_month = '2025-03'
           AND acquisition_channel = 'Promo Campaign'"""))
    promo_ret = {f"m{k}": one(conn, """
        SELECT ROUND(100.0 * active_customers /
                     (SELECT cohort_size FROM v_cohort_sizes
                       WHERE cohort_month = '2025-03'), 2)
        FROM v_cohort_activity
        WHERE cohort_month = '2025-03' AND month_offset = ?""", (k,))
        for k in (1, 3, 6)}
    bulk = q(conn, """
        SELECT customer_id, order_date, order_amount_pkr FROM raw_orders
        WHERE status = 'Completed' ORDER BY order_amount_pkr DESC LIMIT 1""")[0]
    bulk_cohort = one(conn, "SELECT cohort_month FROM v_customer_cohort "
                            "WHERE customer_id = ?", (bulk[0],))
    # Sep-2024 cohort LTV: mean with / without bulk buyer, and median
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
    def median(xs):
        n = len(xs)
        return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2
    repeat = {r[0]: r for r in lesson_data["07_repeat_purchase_rate"][1]
              if str(r[0]).startswith("ALL")}
    days = sorted(r[0] for r in q(conn, """
        WITH ranked AS (
          SELECT order_date,
                 ROW_NUMBER() OVER (PARTITION BY customer_id
                                    ORDER BY order_date, order_id) rn,
                 MIN(order_date) OVER (PARTITION BY customer_id) fd
          FROM v_completed_orders)
        SELECT CAST(julianday(order_date) - julianday(fd) AS INTEGER)
        FROM ranked WHERE rn = 2"""))
    dormant = q(conn, """
        SELECT SUM(days > 90), SUM(days > 180) FROM (
          SELECT CAST(julianday(?) - julianday(MAX(order_date))
                      AS INTEGER) AS days
          FROM v_completed_orders GROUP BY customer_id)""",
        (WINDOW_END,))[0]
    cells_observable = lesson_rows["03_retention_triangle_counts"]
    quality = [dict(zip(lesson_data["09_cohort_quality_comparison"][0], r))
               for r in lesson_data["09_cohort_quality_comparison"][1]]

    summary = {
        "pack": "Mini #31 — SQL Cohort Retention Pack",
        "store_sample": "Bannu Bazaar Online (fictional, SAMPLE data only)",
        "engine": "pure SQL on SQLite",
        "window": {"first_month": sizes[0][0], "last_month": sizes[-1][0],
                   "months": len(sizes), "as_of": WINDOW_END},
        "definition": ("active = Completed order only; cohort = month of "
                       "first Completed order; Cancelled/Refunded excluded; "
                       "unobservable triangle cells absent (right-censoring)"),
        "raw": {"customers": n_cust, "orders": n_orders,
                "by_status": by_status},
        "cohort_customers": cohort_customers,
        "never_completed_customers": n_cust - cohort_customers,
        "had_prior_cancelled_or_refunded_attempt": sum(
            r[4] or 0 for r in lesson_data["01_cohort_assignment"][1]),
        "cohort_sizes": {m: s for m, s in sizes},
        "completed_revenue_pkr": by_status["Completed"]["amount_pkr"],
        "pooled_retention": [pooled_retention(conn, k)
                             for k in (1, 2, 3, 6, 12)],
        "repeat_purchase": {
            "all_cohorts_pct": repeat["ALL cohorts"][3],
            "mature_cohorts_6m_plus_pct":
                repeat["ALL mature cohorts (6+ months observable)"][3],
            "mature_customers":
                repeat["ALL mature cohorts (6+ months observable)"][1],
            "median_days_to_second_order": median(days),
            "repeaters": len(days)},
        "promo_cohort_2025_03": {
            "size": promo["size"],
            "promo_campaign_customers": promo["promo_customers"],
            "promo_share_pct": round(
                100.0 * promo["promo_customers"] / promo["size"], 1),
            "retention_pct": promo_ret},
        "bulk_buyer": {
            "customer_id": bulk[0], "cohort_month": bulk_cohort,
            "largest_order_date": bulk[1], "largest_order_pkr": bulk[2],
            "cohort_mean_ltv_pkr": round(sum(ltvs) / len(ltvs), 2),
            "cohort_mean_ltv_excl_bulk_pkr":
                round(sum(ltvs_ex) / len(ltvs_ex), 2),
            "cohort_median_ltv_pkr": median(ltvs)},
        "dormant_as_of_window_end": {
            "dormant_90d": dormant[0], "dormant_180d": dormant[1],
            "dormant_180d_pct_of_cohort_customers":
                round(100.0 * dormant[1] / cohort_customers, 2)},
        "triangle": {"observable_cells": cells_observable,
                     "full_grid_cells": len(sizes) * len(sizes),
                     "censored_cells": len(sizes) ** 2 - cells_observable},
        "quality_comparison": quality,
        "lesson_rows": lesson_rows,
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    # --- wide retention-% triangle (blank = censored) ------------------
    pct = {(r[0], r[2]): r[4]
           for r in lesson_data["04_retention_triangle_pct"][1]}
    write_csv(OUT / "retention_triangle_wide_pct.csv",
              ["cohort_month", "cohort_size"]
              + [f"m{k}" for k in range(len(sizes))],
              [[m, s] + [pct.get((m, k), "") for k in range(len(sizes))]
               for m, s in sizes])

    make_charts(conn, summary, lesson_data)
    make_guide(summary, lesson_data)
    conn.close()
    tmp.replace(DB)
    print(f"customers={n_cust} orders={n_orders} "
          f"cohort_customers={cohort_customers} "
          f"revenue=PKR {summary['completed_revenue_pkr']:,}")
    print("build OK -> outputs/ (demo.db rebuilt, gitignored)")


def make_charts(conn, summary, lesson_data):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    sizes = list(summary["cohort_sizes"].items())
    months = [m for m, _ in sizes]
    n = len(months)
    pct = {(r[0], r[2]): r[4]
           for r in lesson_data["04_retention_triangle_pct"][1]}

    # 1) retention heatmap; censored cells grey, never zero-coloured
    grid = np.full((n, n), np.nan)
    for i, m in enumerate(months):
        for k in range(n):
            if (m, k) in pct:
                grid[i, k] = pct[(m, k)]
    fig, ax = plt.subplots(figsize=(11, 7))
    ax.set_facecolor("#d9d9d9")
    # colour scale capped at 50% so m1+ differences stay visible;
    # offset 0 (100% by definition) saturates, values are annotated
    im = ax.imshow(np.ma.masked_invalid(grid), cmap="YlGnBu",
                   vmin=0, vmax=50, aspect="auto")
    for i in range(n):
        for k in range(n):
            if not np.isnan(grid[i, k]):
                ax.text(k, i, f"{grid[i, k]:.0f}", ha="center",
                        va="center", fontsize=6.5,
                        color="white" if grid[i, k] > 32 else "#123")
    ax.set_xticks(range(n), [f"m{k}" for k in range(n)], fontsize=8)
    ax.set_yticks(range(n),
                  [f"{m} (n={s})" for m, s in sizes], fontsize=8)
    ax.set_xlabel("months since first completed order (offset)")
    ax.set_ylabel("cohort (first completed order month)")
    ax.set_title("Cohort retention % — Bannu Bazaar Online (SAMPLE)\n"
                 "grey = not observable yet (right-censored), not zero; "
                 "Mar 2025 = promo cohort")
    fig.colorbar(im, ax=ax,
                 label="retention % of cohort (scale capped at 50%)")
    fig.tight_layout()
    fig.savefig(OUT / "chart_retention_heatmap.png", dpi=160)
    plt.close(fig)

    # 2) retention curves: pooled by era + the promo cohort alone
    eras = {"Early (Jul-Dec 2024)": ("2024-07", "2024-12"),
            "Middle (Jan-Jun 2025)": ("2025-01", "2025-06"),
            "Recent (Jul-Dec 2025)": ("2025-07", "2025-12")}
    fig, ax = plt.subplots(figsize=(10, 4.6))
    for label, (lo, hi) in eras.items():
        xs, ys = [], []
        for k in range(n):
            active, denom = q(conn, """
                SELECT COALESCE(SUM(a.active_customers), 0),
                       (SELECT SUM(cohort_size) FROM v_cohort_sizes
                         WHERE cohort_month BETWEEN ? AND ?
                           AND cohort_index + ? <=
                               (SELECT MAX(month_index)
                                  FROM v_completed_orders))
                FROM v_cohort_activity a
                WHERE a.month_offset = ?
                  AND a.cohort_month BETWEEN ? AND ?""",
                (lo, hi, k, k, lo, hi))[0]
            if denom:
                xs.append(k); ys.append(100.0 * active / denom)
        ax.plot(xs, ys, marker="o", ms=3.5, label=label)
    xs = [k for k in range(n) if ("2025-03", k) in pct]
    ax.plot(xs, [pct[("2025-03", k)] for k in xs], "--", marker="s",
            ms=3.5, color="#c0392b", label="Promo cohort Mar 2025 alone")
    ax.set_xlabel("months since first completed order (offset)")
    ax.set_ylabel("retention % (observable denominator)")
    ax.set_title("Retention curves by cohort era — SAMPLE data\n"
                 "each point uses only cohorts old enough to reach it")
    ax.grid(alpha=0.3); ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "chart_retention_curves.png", dpi=160)
    plt.close(fig)

    # 3) cumulative LTV curves for selected cohorts (bulk jump visible)
    ltv = {}
    for r in lesson_data["06_cumulative_ltv_per_customer"][1]:
        ltv.setdefault(r[0], []).append((r[2], r[5]))
    fig, ax = plt.subplots(figsize=(10, 4.6))
    for m, style in [("2024-07", "-"), ("2024-09", "-"),
                     ("2025-03", "--"), ("2025-07", "-")]:
        pts = sorted(ltv[m])
        label = m + (" (bulk buyer)" if m == "2024-09" else
                     " (promo)" if m == "2025-03" else "")
        ax.plot([p[0] for p in pts], [p[1] for p in pts], style,
                marker="o", ms=3.5, label=label)
    bulk = summary["bulk_buyer"]
    ax.annotate(f"one PKR {bulk['largest_order_pkr']:,} order\n"
                "bends the mean; median barely moves",
                xy=(2, dict(ltv["2024-09"])[2]), xytext=(4.5, 26000),
                fontsize=8, arrowprops={"arrowstyle": "->"})
    ax.set_xlabel("months since first completed order (offset)")
    ax.set_ylabel("cumulative LTV per cohort customer (PKR, mean)")
    ax.set_title("Cumulative LTV curves, selected cohorts — SAMPLE data")
    ax.grid(alpha=0.3); ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "chart_ltv_curves.png", dpi=160)
    plt.close(fig)


def make_guide(summary, lesson_data):
    s, b, p = summary, summary["bulk_buyer"], summary["promo_cohort_2025_03"]
    pool = {r["offset"]: r for r in summary["pooled_retention"]}
    lines = [
        "# Mini #31 guide — cohort retention in pure SQL", "",
        "SAMPLE data only (fictional Bannu Bazaar Online). "
        "18 cohort months, Jul 2024 – Dec 2025, SQLite.", "",
        "## The definition (one, everywhere)", "",
        "- Active in a month = at least one **Completed** order that month.",
        "- Cohort = month of the first **Completed** order. Cancelled and",
        "  Refunded orders never create activity, a cohort, or revenue.",
        "- Offset = calendar months since the cohort month (0 = cohort month).",
        "- Cells beyond Dec 2025 are **absent** (right-censored), never zero.", "",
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
        f"| Cohort customers | {s['cohort_customers']:,} in 18 cohorts |",
        f"| Orders | {s['raw']['orders']:,} "
        f"({s['raw']['by_status']['Completed']['orders']:,} Completed, "
        f"{s['raw']['by_status']['Cancelled']['orders']} Cancelled, "
        f"{s['raw']['by_status']['Refunded']['orders']} Refunded) |",
        f"| Completed revenue | PKR {s['completed_revenue_pkr']:,} |",
        f"| Pooled retention m1 / m3 / m6 / m12 | "
        f"{pool[1]['retention_pct']}% / {pool[3]['retention_pct']}% / "
        f"{pool[6]['retention_pct']}% / {pool[12]['retention_pct']}% "
        "(observable denominators) |",
        f"| Repeat-purchase rate, mature cohorts (6+ months) | "
        f"{s['repeat_purchase']['mature_cohorts_6m_plus_pct']}% |",
        f"| Median days to second order | "
        f"{s['repeat_purchase']['median_days_to_second_order']} |",
        f"| Promo cohort Mar 2025 | {p['size']} customers, "
        f"{p['promo_share_pct']}% Promo Campaign, m1 retention "
        f"{p['retention_pct']['m1']}% |",
        f"| Bulk buyer | one PKR {b['largest_order_pkr']:,} order in the "
        f"{b['cohort_month']} cohort: mean LTV PKR "
        f"{b['cohort_mean_ltv_pkr']:,.0f} vs PKR "
        f"{b['cohort_mean_ltv_excl_bulk_pkr']:,.0f} without it; "
        f"median PKR {b['cohort_median_ltv_pkr']:,.0f} |",
        f"| Dormant 180d+ at {s['window']['as_of']} | "
        f"{s['dormant_as_of_window_end']['dormant_180d']:,} customers "
        f"({s['dormant_as_of_window_end']['dormant_180d_pct_of_cohort_customers']}%) |",
        f"| Triangle | {s['triangle']['observable_cells']} observable cells, "
        f"{s['triangle']['censored_cells']} censored of "
        f"{s['triangle']['full_grid_cells']} |", "",
        "## How to read the triangle", "",
        "Across a row: one cohort decaying with age. Down a column: cohorts",
        "compared at the same age — the only fair comparison. The grey",
        "lower-right of the heatmap is the future: those cells do not exist",
        "yet, and treating them as zeros is the classic cohort-analysis lie.",
        "Offset 0 is 100% by definition, not by performance.", "",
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
    (OUT / "cohort_retention_guide.md").write_text("\n".join(lines))

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (Image, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)
    styles = getSampleStyleSheet()
    body, h1, h2 = styles["BodyText"], styles["Title"], styles["Heading2"]
    body.fontSize = 9.5
    doc = SimpleDocTemplate(str(OUT / "cohort_retention_guide.pdf"),
                            pagesize=A4, topMargin=15 * mm,
                            bottomMargin=15 * mm)
    story = [Paragraph("Mini #31 — SQL Cohort Retention Pack", h1),
             Paragraph("Bannu Bazaar Online is a fictional store; every "
                       "number below is SAMPLE data (seed 311), "
                       "Jul 2024 – Dec 2025, pure SQL on SQLite.", body),
             Spacer(1, 4 * mm),
             Paragraph("The definition", h2),
             Paragraph("Active = at least one Completed order in the month. "
                       "Cohort = month of the first Completed order. "
                       "Cancelled and Refunded orders never count. "
                       "Triangle cells beyond Dec 2025 are absent "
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
              Image(str(OUT / "chart_retention_heatmap.png"),
                    width=170 * mm, height=108 * mm),
              Spacer(1, 3 * mm), Paragraph("Retention curves", h2),
              Image(str(OUT / "chart_retention_curves.png"),
                    width=170 * mm, height=78 * mm),
              Spacer(1, 3 * mm), Paragraph("Cumulative LTV curves", h2),
              Image(str(OUT / "chart_ltv_curves.png"),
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
