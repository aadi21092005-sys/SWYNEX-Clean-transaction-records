# Clean Transaction Records: Task 01 (Data Analyst Internship)

Simulated retail profitability project. All data is fictional practice data.
**Goal:** inspect duplicate order IDs, invalid dates and missing prices, and produce a clean CSV and a quality log.

## Result at a glance

| | Rows |
|---|---|
| Raw input (`data/retail-sales-raw.csv`) | **525** |
| Exact duplicates removed (first copy kept) | 25 |
| Quarantined (10 invalid date, 8 missing unit_price) | 17 |
| **Accepted → `output/clean_transactions.csv`** | **483** |

Check: 525 = 483 + 25 + 17. ✔ (Of the 483 accepted rows, 39 are returns and 444 have a `line_total`, totalling 699,180.00.)

## Files

```
data/retail-sales-raw.csv        original input - never modified (SHA-256 checked)
clean.py                         the cleaning script (Python 3 + pandas)
output/clean_transactions.csv    accepted rows + line_total
output/quarantine.csv            rejected rows with raw_row number and reason
output/duplicates_removed.csv    exact duplicates with the row they duplicate
output/quality_log.csv           counts per step, reconciliation, integrity check
validation.csv                   8 test cases: expected, observed, pass/fail, evidence
tests/run_validation.py          builds synthetic fixtures, runs tests, writes validation.csv
tests/fixtures/                  synthetic test inputs (labelled SYNTHETIC)
tests/results/                   outputs produced by each test run (evidence)
```

## How to reproduce

```bash
pip install pandas
python clean.py                      # defaults: --input data/retail-sales-raw.csv --outdir output
python tests/run_validation.py       # re-creates fixtures, runs all tests, rewrites validation.csv
```

Tested with Python 3 and pandas. No network, credentials or personal data are used.

## Workflow (original → output)

1. **Read** the raw CSV as text (nothing converted or lost). Stop with a clear error if the file is missing, empty (0 bytes) or lacks required columns.
2. **Exact duplicates:** a row is removed only if all 8 fields are identical to an earlier row; the first copy is kept. Rows that merely share an order_id or amounts are *not* removed (they are counted in `order_id_conflicts_kept`).
3. **Standardise labels:** trim whitespace and apply Title Case to `category` (e.g. `"home "` → `Home`).
4. **Strict validation → quarantine** (rows are never silently dropped):

   | Reason | Rule |
   |---|---|
   | `invalid_date` | must be `YYYY-MM-DD` and a real calendar date |
   | `missing_unit_price` | blank unit_price |
   | `invalid_unit_price` | non-numeric or ≤ 0 |
   | `invalid_quantity` | non-numeric, ≤ 0 or not a whole number |
   | `invalid_unit_cost` | non-numeric or negative |
   | `invalid_returned_flag` | not 0 or 1 |
   | `missing_order_id` | blank |

5. **Calculate** `line_total = quantity × unit_price` for accepted, non-returned rows.
6. **Reconcile:** raw = accepted + duplicates + quarantined. The script exits with an error if this fails.

## Findings in the raw data

| Issue | In raw file | After de-duplication |
|---|---|---|
| Exact duplicate rows | 25 (all 25 repeated order_ids are exact copies) | n/a |
| Invalid dates (`invalid-date`) | 12 | 10 quarantined (2 were duplicates) |
| Blank unit_price | 10 | 8 quarantined (2 were duplicates) |
| Category labels with stray spaces/lowercase | 9 | 8 corrected (1 was a duplicate) |

Raw counts and quarantine counts differ because duplicates are removed first; the quality log is organised by step to make this traceable.

## Validation summary (see `validation.csv`)

| ID | Case | Result |
|---|---|---|
| T01 | Normal input: counts match an independent `csv`-module count | PASS |
| T02 / T02b / T02c | Missing file / 0-byte file / header-only file | PASS |
| T03 | Constraint violations (synthetic): bad dates, negative qty, zero/blank/text price, returned=2 | PASS |
| T04 | Exact duplicate vs same order_id with different content (synthetic) | PASS |
| T05 | Raw file unchanged (SHA-256 before = after) | PASS |
| T06 | line_total spot checks, independent revenue total, category labels | PASS |

## Assumptions

- Dates must be strict ISO `YYYY-MM-DD`. Ambiguous or non-padded formats are quarantined rather than guessed.
- A row is a duplicate only if **all** fields match exactly (checked on the raw text, before trimming).
- Returned rows (`returned = 1`) are valid transactions, so they stay in the clean CSV, but `line_total` is left blank because they earn no revenue. Change this in `clean.py` if your reviewer expects them excluded.
- Category casing is standardised to Title Case. This goes slightly beyond "trim" in the guide, and is logged in `category_labels_normalised`.
- Missing prices are **not** imputed. Rows are quarantined so they can be fixed at the source.
- No currency is given in the data dictionary, so `line_total` is a unitless amount.

## Limitations

- Quarantined rows are excluded from the clean CSV, so totals understate sales until they are corrected.
- `unit_cost` and `returned` are only checked for format and range, not business plausibility (for example cost above price).
- The raw file has no field that identifies a duplicate beyond the full-row match, so near-duplicates (same order, slightly different values) are flagged, not merged.
- T02–T04 use small synthetic fixtures, labelled `SYNTHETIC`. They test the rules, not the real data.
