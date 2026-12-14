#!/usr/bin/env python3
"""Clean transaction records (Task 01 - simulated retail profitability project).

Usage:
    python clean.py [--input data/retail-sales-raw.csv] [--outdir output]

Reads the raw CSV (never modified), and writes to --outdir:
    clean_transactions.csv   accepted rows (+ line_total)
    quarantine.csv           rows rejected for a documented reason
    duplicates_removed.csv   exact duplicate rows (first copy is kept)
    quality_log.csv          counts, reconciliation and change log

Exit codes: 0 ok | 1 input problem (missing/empty/bad header) | 3 reconciliation failed
"""
import argparse
import hashlib
import re
import sys
from pathlib import Path

import pandas as pd

REQUIRED = ["order_id", "date", "region", "category",
            "quantity", "unit_price", "unit_cost", "returned"]
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fail(msg: str, code: int = 1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def process(input_path: Path, outdir: Path) -> dict:
    # ---- 0. Input checks -------------------------------------------------
    if not input_path.exists():
        fail(f"input file not found: {input_path}")
    if input_path.stat().st_size == 0:
        fail(f"input file is empty (0 bytes): {input_path}")
    try:
        # dtype=str + keep_default_na=False: nothing is converted or lost on read
        raw = pd.read_csv(input_path, dtype=str, keep_default_na=False)
    except Exception as exc:  # malformed CSV
        fail(f"could not read CSV ({exc})")
    missing_cols = [c for c in REQUIRED if c not in raw.columns]
    if missing_cols:
        fail(f"missing required columns: {missing_cols}")

    raw_hash_before = sha256(input_path)
    outdir.mkdir(parents=True, exist_ok=True)
    n_raw = len(raw)
    raw["raw_row"] = raw.index + 2  # line number in the file (header = line 1)

    # ---- 1. Exact duplicates (all 8 fields identical), keep first --------
    dup_mask = raw.duplicated(subset=REQUIRED, keep="first")
    first_row_of = (raw[~dup_mask]
                    .drop_duplicates(subset=REQUIRED)
                    .set_index(REQUIRED)["raw_row"])
    duplicates = raw[dup_mask].copy()
    duplicates["duplicate_of_row"] = [
        first_row_of[tuple(r)] for r in duplicates[REQUIRED].itertuples(index=False)
    ]
    df = raw[~dup_mask].copy()

    # Same order_id but different content = distinct transaction: kept, but flagged
    id_conflicts = int(df.duplicated("order_id", keep=False).sum())

    # ---- 2. Trim / normalise labels (raw file untouched) -----------------
    for col in ["order_id", "region", "category", "date",
                "quantity", "unit_price", "unit_cost", "returned"]:
        df[col] = df[col].str.strip()
    cat_before = df["category"].copy()
    df["category"] = df["category"].str.title()
    # count rows whose category differs from the raw text (whitespace and/or case)
    raw_cat = raw.loc[df.index, "category"]
    labels_fixed = int((raw_cat != df["category"]).sum())

    # ---- 3. Strict parsing + constraint checks ----------------------------
    date_ok = df["date"].map(lambda s: bool(DATE_RE.match(s)))
    parsed = pd.to_datetime(df["date"].where(date_ok), format="%Y-%m-%d", errors="coerce")
    price_blank = df["unit_price"] == ""
    price = pd.to_numeric(df["unit_price"].replace("", pd.NA), errors="coerce")
    qty = pd.to_numeric(df["quantity"], errors="coerce")
    cost = pd.to_numeric(df["unit_cost"], errors="coerce")

    reasons = pd.Series("", index=df.index)
    def add(mask, label):
        reasons.loc[mask] = reasons.loc[mask] + label + ";"

    add(parsed.isna(), "invalid_date")
    add(price_blank, "missing_unit_price")
    add(~price_blank & (price.isna() | (price <= 0)), "invalid_unit_price")
    add(qty.isna() | (qty <= 0) | (qty % 1 != 0), "invalid_quantity")
    add(cost.isna() | (cost < 0), "invalid_unit_cost")
    add(~df["returned"].isin(["0", "1"]), "invalid_returned_flag")
    add(df["order_id"] == "", "missing_order_id")

    bad = reasons != ""
    quarantine = df[bad].copy()
    quarantine["quarantine_reason"] = reasons[bad].str.rstrip(";")
    clean = df[~bad].copy()

    # ---- 4. Typed values + line_total (valid, non-returned rows) ---------
    clean["date"] = parsed[~bad].dt.strftime("%Y-%m-%d")
    clean["quantity"] = qty[~bad].astype(int)
    clean["unit_price"] = price[~bad].astype(float)
    clean["unit_cost"] = cost[~bad].astype(float)
    clean["returned"] = clean["returned"].astype(int)
    clean["line_total"] = (clean["quantity"] * clean["unit_price"]).round(2)
    clean.loc[clean["returned"] == 1, "line_total"] = pd.NA  # returned: no revenue

    # ---- 5. Reconcile -----------------------------------------------------
    n_dup, n_q, n_clean = len(duplicates), len(quarantine), len(clean)
    reconciled = n_raw == n_clean + n_q + n_dup

    # ---- 6. Write outputs -------------------------------------------------
    out_cols = REQUIRED + ["line_total"]
    clean[out_cols].to_csv(outdir / "clean_transactions.csv", index=False)
    quarantine[["raw_row"] + REQUIRED + ["quarantine_reason"]].to_csv(
        outdir / "quarantine.csv", index=False)
    duplicates[["raw_row", "duplicate_of_row"] + REQUIRED].to_csv(
        outdir / "duplicates_removed.csv", index=False)

    reason_counts = {}
    for r in quarantine["quarantine_reason"]:
        for part in r.split(";"):
            reason_counts[part] = reason_counts.get(part, 0) + 1

    returned_n = int((clean["returned"] == 1).sum()) if n_clean else 0
    rev = float(clean["line_total"].sum()) if n_clean else 0.0
    log_rows = [
        ("input", "input_file", str(input_path), "Read as text; never modified"),
        ("input", "raw_rows", n_raw, "Rows in raw file excluding header"),
        ("step1_duplicates", "exact_duplicate_rows_removed", n_dup,
         "All 8 fields identical; first copy kept; see duplicates_removed.csv"),
        ("step1_duplicates", "order_id_conflicts_kept", id_conflicts,
         "Rows sharing an order_id with different content; kept as distinct transactions"),
        ("step2_labels", "category_labels_normalised", labels_fixed,
         "Trailing spaces trimmed and casing standardised (Title Case)"),
        ("step3_quarantine", "quarantined_rows_total", n_q,
         "Rows failing a documented constraint; see quarantine.csv"),
    ]
    for k in ["invalid_date", "missing_unit_price", "invalid_unit_price",
              "invalid_quantity", "invalid_unit_cost", "invalid_returned_flag",
              "missing_order_id"]:
        log_rows.append(("step3_quarantine", f"reason_{k}", reason_counts.get(k, 0),
                         "A row with several problems is counted under each reason"))
    log_rows += [
        ("step4_output", "accepted_rows", n_clean, "Rows in clean_transactions.csv"),
        ("step4_output", "accepted_returned_rows", returned_n,
         "Kept in clean CSV; line_total left blank (no revenue)"),
        ("step4_output", "accepted_non_returned_rows", n_clean - returned_n,
         "line_total = quantity x unit_price"),
        ("step4_output", "total_line_value_non_returned", round(rev, 2),
         "Sum of line_total"),
        ("reconciliation", "raw_equals_accepted_plus_duplicates_plus_quarantined",
         reconciled, f"{n_raw} = {n_clean} + {n_dup} + {n_q}"),
    ]
    log = pd.DataFrame(log_rows, columns=["stage", "metric", "value", "note"])

    raw_hash_after = sha256(input_path)
    unchanged = raw_hash_before == raw_hash_after
    log.loc[len(log)] = ("integrity", "raw_file_unchanged", unchanged,
                         f"sha256 {raw_hash_after[:16]}... identical before and after run")
    log.to_csv(outdir / "quality_log.csv", index=False)

    if not reconciled:
        fail("row counts do not reconcile", 3)

    return dict(n_raw=n_raw, n_dup=n_dup, n_q=n_q, n_clean=n_clean,
                reasons=reason_counts, labels_fixed=labels_fixed,
                id_conflicts=id_conflicts, returned=returned_n,
                revenue=round(rev, 2), unchanged=unchanged,
                reconciled=reconciled)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default="data/retail-sales-raw.csv")
    ap.add_argument("--outdir", default="output")
    a = ap.parse_args()
    s = process(Path(a.input), Path(a.outdir))
    print(f"raw={s['n_raw']} accepted={s['n_clean']} duplicates={s['n_dup']} "
          f"quarantined={s['n_q']} reconciled={s['reconciled']}")
    for k, v in sorted(s["reasons"].items()):
        print(f"  quarantine reason {k}: {v}")


if __name__ == "__main__":
    main()
