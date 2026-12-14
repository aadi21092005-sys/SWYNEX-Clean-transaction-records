#!/usr/bin/env python3
"""Runs the validation cases and writes validation.csv (template columns).

Expected values for the real file are computed here with the plain `csv`
module (independent of clean.py's pandas logic). Synthetic fixtures are
created in tests/fixtures/ and are clearly labelled synthetic.

Run from the project root:  python tests/run_validation.py
"""
import csv
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "retail-sales-raw.csv"
FIX = ROOT / "tests" / "fixtures"
RES = ROOT / "tests" / "results"
HEADER = "order_id,date,region,category,quantity,unit_price,unit_cost,returned"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

FIX.mkdir(parents=True, exist_ok=True)
RES.mkdir(parents=True, exist_ok=True)


def run(inp, outdir):
    p = subprocess.run([sys.executable, str(ROOT / "clean.py"),
                        "--input", str(inp), "--outdir", str(outdir)],
                       capture_output=True, text=True, cwd=ROOT)
    out = (p.stdout + p.stderr).strip().replace("\n", " | ").replace(str(ROOT) + "/", "")
    return p.returncode, out


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def valid_date(s):
    import datetime
    if not DATE_RE.match(s):
        return False
    try:
        datetime.date.fromisoformat(s)
        return True
    except ValueError:
        return False


results = []
def record(tid, case, expected, observed, ok, evidence):
    results.append(dict(test_id=tid, test_case=case, expected=expected,
                        observed=observed, pass_fail="PASS" if ok else "FAIL",
                        evidence=evidence))


# ---------------------------------------------------------------- T01 normal
out = RES / "T01_normal"
code, msg = run(RAW, out)
with open(RAW, newline="") as f:
    rows = list(csv.reader(f))[1:]
seen, uniq, dups = set(), [], 0
for r in rows:
    if tuple(r) in seen:
        dups += 1
    else:
        seen.add(tuple(r)); uniq.append(r)
quar = [r for r in uniq if not valid_date(r[1].strip()) or r[5].strip() == ""]
exp_acc = len(uniq) - len(quar)
exp_rev = sum(int(r[4]) * float(r[5]) for r in uniq
              if valid_date(r[1].strip()) and r[5].strip() != "" and r[7] == "0")
clean = read(out / "clean_transactions.csv")
q = read(out / "quarantine.csv")
d = read(out / "duplicates_removed.csv")
exp = (f"{len(rows)} raw = {exp_acc} accepted + {dups} duplicates + {len(quar)} quarantined "
       f"(independent csv-module count)")
obs = f"{len(rows)} raw = {len(clean)} accepted + {len(d)} duplicates + {len(q)} quarantined; exit code {code}"
record("T01", "Normal input (retail-sales-raw.csv, 525 rows)", exp, obs,
       code == 0 and (len(clean), len(d), len(q)) == (exp_acc, dups, len(quar)),
       "tests/results/T01_normal/quality_log.csv (reconciliation row)")

# ----------------------------------------------------------- T02 missing input
code, msg = run(FIX / "does_not_exist.csv", RES / "T02a_missing")
record("T02", "Missing input file (path does not exist)",
       "Exit code 1 with a clear 'input file not found' message; no crash/traceback",
       f"exit code {code}; {msg}",
       code == 1 and "not found" in msg and "Traceback" not in msg,
       "console output captured above")

(FIX / "T02b_zero_byte.csv").write_text("")
code, msg = run(FIX / "T02b_zero_byte.csv", RES / "T02b_zero")
record("T02b", "Empty input file (0 bytes)",
       "Exit code 1 with a clear 'input file is empty' message; no traceback",
       f"exit code {code}; {msg}",
       code == 1 and "empty" in msg and "Traceback" not in msg,
       "tests/fixtures/T02b_zero_byte.csv")

(FIX / "T02c_header_only.csv").write_text(HEADER + "\n")
code, msg = run(FIX / "T02c_header_only.csv", RES / "T02c_header_only")
c = read(RES / "T02c_header_only" / "clean_transactions.csv") if code == 0 else None
record("T02c", "Header-only input (0 data rows)",
       "Exit code 0; all three output files written with headers and 0 rows; reconciliation 0 = 0+0+0",
       f"exit code {code}; {msg}; clean rows={None if c is None else len(c)}",
       code == 0 and c == [] and "reconciled=True" in msg,
       "tests/results/T02c_header_only/")

# ------------------------------------------------ T03 constraint violations
(FIX / "T03_constraints_SYNTHETIC.csv").write_text("\n".join([
    HEADER,
    "SYN-001,2026-02-30,East,Home,2,100,60,0",      # impossible calendar date
    "SYN-002,2026-1-5,East,Home,2,100,60,0",        # not strict ISO (no zero padding)
    "SYN-003,2026-03-01,East,Home,-3,100,60,0",     # negative quantity
    "SYN-004,2026-03-01,East,Home,2,0,60,0",        # zero price
    "SYN-005,2026-03-01,East,Home,2,,60,0",         # missing price
    "SYN-006,2026-03-01,East,Home,2,100,60,2",      # returned flag not 0/1
    "SYN-007,2026-03-01,East,Home,2,abc,60,0",      # non-numeric price
    "SYN-008,2026-03-01,East,Home,2,100,60,0",      # the one valid row
]) + "\n")
out = RES / "T03_constraints"
code, msg = run(FIX / "T03_constraints_SYNTHETIC.csv", out)
q = {r["order_id"]: r["quarantine_reason"] for r in read(out / "quarantine.csv")}
c = read(out / "clean_transactions.csv")
expected_q = {"SYN-001": "invalid_date", "SYN-002": "invalid_date",
              "SYN-003": "invalid_quantity", "SYN-004": "invalid_unit_price",
              "SYN-005": "missing_unit_price", "SYN-006": "invalid_returned_flag",
              "SYN-007": "invalid_unit_price"}
record("T03", "Constraint violations (synthetic: bad dates, negative qty, zero/blank/text price, returned=2)",
       "7 bad rows quarantined, each with the matching reason; only SYN-008 accepted with line_total 200.0",
       f"quarantined={q}; accepted={[(r['order_id'], r['line_total']) for r in c]}",
       q == expected_q and [(r["order_id"], r["line_total"]) for r in c] == [("SYN-008", "200.0")],
       "tests/fixtures/T03_constraints_SYNTHETIC.csv; tests/results/T03_constraints/quarantine.csv")

# ---------------------------- T04 duplicate vs same-order_id-different-content
(FIX / "T04_duplicates_SYNTHETIC.csv").write_text("\n".join([
    HEADER,
    "SYN-101,2026-03-01,West,Office,1,80,50,0",
    "SYN-101,2026-03-01,West,Office,1,80,50,0",     # exact duplicate -> removed
    "SYN-102,2026-03-02,West,Office,1,80,50,0",
    "SYN-102,2026-03-09,West,Office,1,80,50,0",     # same id, different date -> kept
    "SYN-103,2026-03-03,West,Office,1,80,50,0",     # same amounts as others, distinct -> kept
]) + "\n")
out = RES / "T04_duplicates"
code, msg = run(FIX / "T04_duplicates_SYNTHETIC.csv", out)
c = read(out / "clean_transactions.csv"); d = read(out / "duplicates_removed.csv")
log = {r["metric"]: r["value"] for r in read(out / "quality_log.csv")}
record("T04", "Exact duplicate vs same order_id with different content vs same amounts (synthetic)",
       "1 exact duplicate removed (first copy kept); 4 rows accepted incl. both SYN-102 rows; order_id_conflicts_kept=2",
       f"duplicates removed={len(d)} (row {d[0]['raw_row']} of {d[0]['duplicate_of_row']}); accepted={len(c)}; "
       f"order_id_conflicts_kept={log['order_id_conflicts_kept']}",
       len(d) == 1 and d[0]["raw_row"] == "3" and d[0]["duplicate_of_row"] == "2"
       and len(c) == 4 and log["order_id_conflicts_kept"] == "2",
       "tests/fixtures/T04_duplicates_SYNTHETIC.csv; tests/results/T04_duplicates/")

# -------------------------------------------------- T05 raw file unchanged
h0 = hashlib.sha256(RAW.read_bytes()).hexdigest()
run(RAW, RES / "T05_integrity")
h1 = hashlib.sha256(RAW.read_bytes()).hexdigest()
record("T05", "Raw input left unchanged",
       "SHA-256 of data/retail-sales-raw.csv identical before and after running clean.py",
       f"before={h0[:16]}... after={h1[:16]}...",
       h0 == h1, "quality_log.csv row 'raw_file_unchanged'")

# --------------------------------------- T06 calculation + label normalisation
out = RES / "T01_normal"
clean = read(out / "clean_transactions.csv")
by_id = {r["order_id"]: r for r in clean}
got_rev = round(sum(float(r["line_total"]) for r in clean if r["line_total"] != ""), 2)
ret_blank = all(r["line_total"] == "" for r in clean if r["returned"] == "1")
cats = sorted({r["category"] for r in clean})
record("T06", "line_total = quantity x unit_price (non-returned); returned rows blank; categories standardised",
       f"ORD-0015 line_total 480.0 (6 x 80); ORD-0073 (returned) blank; total {round(exp_rev, 2)} (independent); "
       "categories = Accessories, Electronics, Home, Office",
       f"ORD-0015={by_id['ORD-0015']['line_total']}; ORD-0073 blank={by_id['ORD-0073']['line_total'] == ''}; "
       f"returned all blank={ret_blank}; total={got_rev}; categories={cats}",
       by_id["ORD-0015"]["line_total"] == "480.0" and ret_blank
       and got_rev == round(exp_rev, 2)
       and cats == ["Accessories", "Electronics", "Home", "Office"],
       "output/clean_transactions.csv; quality_log.csv")

# ------------------------------------------------------------------ write
fields = ["test_id", "test_case", "expected", "observed", "pass_fail", "evidence"]
with open(ROOT / "validation.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=fields)
    w.writeheader(); w.writerows(results)

for r in results:
    print(f"{r['test_id']:5} {r['pass_fail']}  {r['test_case']}")
sys.exit(0 if all(r["pass_fail"] == "PASS" for r in results) else 1)
