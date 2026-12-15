"""Input validation for Mini #31 — SQL Cohort Retention Pack.

The retention definition only counts Completed orders, so anything
that is not cleanly Completed / Cancelled / Refunded must stop the
build loudly instead of silently vanishing from revenue, cohorts
and retention. This module validates both SAMPLE CSVs BEFORE
anything is written: exact columns (any order), row width, strict
ISO dates, positive integer PKR amounts, governed statuses,
unique ids (identical re-landed rows are absorbed and counted,
conflicting duplicates fail), no orphan orders, signup on or
before the customer's first order, and at least one Completed
order (otherwise there are no cohorts to analyse).

Every failure is a ValueError with a one-line "file line N: reason"
message; build.py turns it into a clean FAIL and leaves the
previous demo.db and outputs untouched.
"""

import csv
import re
from datetime import date
from pathlib import Path

CUSTOMER_COLUMNS = ["customer_id", "customer_name", "city", "segment",
                    "acquisition_channel", "signup_date"]
ORDER_COLUMNS = ["order_id", "customer_id", "order_date", "status",
                 "order_amount_pkr"]
STATUSES = ("Completed", "Cancelled", "Refunded")
_AMOUNT = re.compile(r"^[0-9]+$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _read(path, columns):
    path = Path(path)
    if not path.exists():
        raise ValueError(f"{path.name}: file not found")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{path.name}: not valid UTF-8 text") from None
    lines = text.splitlines()
    if not lines or not lines[0].strip():
        raise ValueError(f"{path.name}: empty file, expected a header row")
    reader = csv.DictReader(lines)
    header = [h.strip() for h in (reader.fieldnames or [])]
    if sorted(header) != sorted(columns) or len(header) != len(columns):
        raise ValueError(
            f"{path.name}: expected columns {columns}, got {header}")
    rows = []
    for lineno, raw in enumerate(reader, start=2):
        if None in raw or any(v is None for v in raw.values()):
            raise ValueError(
                f"{path.name} line {lineno}: row does not have "
                f"{len(columns)} fields")
        row = {k.strip(): v.strip() for k, v in raw.items()}
        if not any(row.values()):
            raise ValueError(f"{path.name} line {lineno}: blank row")
        row["_line"] = lineno
        rows.append(row)
    if not rows:
        raise ValueError(f"{path.name}: header only, no data rows")
    return rows


def _date(path, row, field):
    value = row[field]
    if not _DATE.match(value):
        raise ValueError(
            f"{path.name} line {row['_line']}: {field} {value!r} "
            "is not an ISO date (YYYY-MM-DD)")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(
            f"{path.name} line {row['_line']}: {field} {value!r} "
            "is not a real calendar date") from None


def _dedupe(path, rows, key):
    """Absorb identical re-landed rows; conflicting duplicates fail."""
    seen, kept, absorbed = {}, [], 0
    for row in rows:
        ident = row[key]
        body = {k: v for k, v in row.items() if k != "_line"}
        if ident in seen:
            first_line, first_body = seen[ident]
            if body == first_body:
                absorbed += 1
                continue
            raise ValueError(
                f"{path.name} line {row['_line']}: duplicate {key} "
                f"{ident!r} conflicts with line {first_line}")
        seen[ident] = (row["_line"], body)
        kept.append(row)
    return kept, absorbed


def load_inputs(customers_path, orders_path):
    """Return (customers, orders, duplicates_absorbed) or raise."""
    customers_path, orders_path = Path(customers_path), Path(orders_path)
    customers = _read(customers_path, CUSTOMER_COLUMNS)
    for row in customers:
        for field in CUSTOMER_COLUMNS:
            if not row[field]:
                raise ValueError(
                    f"{customers_path.name} line {row['_line']}: "
                    f"{field} is empty")
        row["_signup"] = _date(customers_path, row, "signup_date")
    customers, dup_customers = _dedupe(
        customers_path, customers, "customer_id")
    by_id = {c["customer_id"]: c for c in customers}

    orders = _read(orders_path, ORDER_COLUMNS)
    for row in orders:
        for field in ORDER_COLUMNS:
            if not row[field]:
                raise ValueError(
                    f"{orders_path.name} line {row['_line']}: "
                    f"{field} is empty")
        if row["status"] not in STATUSES:
            raise ValueError(
                f"{orders_path.name} line {row['_line']}: status "
                f"{row['status']!r} is not one of {list(STATUSES)}; "
                "unknown statuses must not silently drop revenue")
        row["_date"] = _date(orders_path, row, "order_date")
        if not _AMOUNT.match(row["order_amount_pkr"]) \
                or int(row["order_amount_pkr"]) <= 0:
            raise ValueError(
                f"{orders_path.name} line {row['_line']}: "
                f"order_amount_pkr {row['order_amount_pkr']!r} is not "
                "a positive whole-PKR amount")
        row["_amount"] = int(row["order_amount_pkr"])
        if row["customer_id"] not in by_id:
            raise ValueError(
                f"{orders_path.name} line {row['_line']}: customer_id "
                f"{row['customer_id']!r} has no customer row (orphan "
                "order would count in revenue but in no cohort)")
    orders, dup_orders = _dedupe(orders_path, orders, "order_id")

    if not any(o["status"] == "Completed" for o in orders):
        raise ValueError(
            f"{orders_path.name}: no Completed orders, so no cohorts "
            "exist to analyse")
    earliest = {}
    for o in orders:
        cid = o["customer_id"]
        if cid not in earliest or o["_date"] < earliest[cid]:
            earliest[cid] = o["_date"]
    for c in customers:
        first = earliest.get(c["customer_id"])
        if first is not None and c["_signup"] > first:
            raise ValueError(
                f"{customers_path.name} line {c['_line']}: signup_date "
                f"{c['signup_date']} is after the customer's first "
                f"order {first.isoformat()}")
    return customers, orders, {"customers": dup_customers,
                               "orders": dup_orders}
