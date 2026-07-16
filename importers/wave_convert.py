#!/usr/bin/env python3
"""Convert a Wave Accounting export (accounting.csv) to beancount.

Wave export notes (verified against real small-business exports):
  - Lines group by 'Transaction ID' -> one transaction each
  - 'Debit Amount (Two Column Approach)' / 'Credit Amount ...' balance
    EXACTLY per transaction (the 'Amount (One column)' field does NOT —
    its sign convention varies by account group; do not use it).
  - 'Account Group' gives the root: Asset/Liability/Equity/Income/Expense
  - Signs: beancount amount = debit - credit for ALL account groups.

Usage:
    python importers/wave_convert.py /path/to/accounting.csv \
        --map examples/account_map.example.yaml --out ledger/

Writes ledger/<year>.beancount (OVERWRITES — initial migration only) and
prints the open directives + include lines you need.

Keep your real Wave CSV private. Only put sample/demo data in this repo.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None

GROUP_ROOT = {
    "Asset": "Assets",
    "Liability": "Liabilities",
    "Equity": "Equity",
    "Income": "Income",
    "Expense": "Expenses",
}


def load_map(path: str | None) -> dict[str, str]:
    if not path or not Path(path).exists():
        return {}
    if yaml is None:
        sys.exit("pyyaml not installed: pip install pyyaml")
    data = yaml.safe_load(Path(path).read_text()) or {}
    return {str(k).strip(): str(v).strip() for k, v in (data.get("accounts") or {}).items()}


def bean_name(wave_name: str, group: str, mapping: dict[str, str]) -> str:
    if wave_name in mapping:
        return mapping[wave_name]
    root = GROUP_ROOT.get(group, "Expenses")
    # Normalize unicode dashes etc., strip illegal chars, CamelCase-ish parts
    s = unicodedata.normalize("NFKD", wave_name)
    s = s.replace("–", "-").replace("—", "-").replace("/", " ")
    s = re.sub(r"[^A-Za-z0-9 \-]", "", s)
    parts = [p for p in re.split(r"\s*-\s*", s) if p.strip()]
    def camel(p: str) -> str:
        words = [w for w in p.split() if w]
        return "".join(w[0].upper() + w[1:] for w in words)
    leaf = ":".join(camel(p) for p in parts) or "Unknown"
    # beancount requires each component to start uppercase letter/number
    return f"{root}:{leaf}"


def dec(raw: str | None) -> Decimal | None:
    raw = (raw or "").replace(",", "").replace("$", "").strip()
    if not raw:
        return None
    try:
        return Decimal(raw)
    except InvalidOperation:
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv_path")
    ap.add_argument("--map", dest="map_path", default=None)
    ap.add_argument("--out", dest="out_dir", default="ledger")
    args = ap.parse_args()

    mapping = load_map(args.map_path)
    rows = list(csv.DictReader(open(args.csv_path, newline="", encoding="utf-8-sig")))
    if not rows:
        sys.exit("No rows found")

    debit_col = next((c for c in rows[0] if c.startswith("Debit Amount")), None)
    credit_col = next((c for c in rows[0] if c.startswith("Credit Amount")), None)
    if not debit_col or not credit_col:
        sys.exit(f"Debit/Credit columns not found. Columns: {list(rows[0])}")

    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups[row["Transaction ID"]].append(row)

    accounts_seen: dict[str, str] = {}  # bean account -> earliest date
    by_year: dict[int, list] = defaultdict(list)
    skipped, unbalanced = 0, 0

    for txn_id, lines in groups.items():
        try:
            date = datetime.strptime(lines[0]["Transaction Date"].strip(), "%Y-%m-%d")
        except ValueError:
            skipped += 1
            continue
        desc = (lines[0].get("Transaction Description") or "").strip().replace('"', "'")
        payee = (lines[0].get("Vendor") or lines[0].get("Customer") or "").strip().replace('"', "'")
        memo = (lines[0].get("Notes / Memo") or "").strip().replace('"', "'")

        postings, total = [], Decimal(0)
        for line in lines:
            debit, credit = dec(line.get(debit_col)), dec(line.get(credit_col))
            amount = (debit or Decimal(0)) - (credit or Decimal(0))
            account = bean_name((line.get("Account Name") or "").strip(),
                                (line.get("Account Group") or "").strip(), mapping)
            d8 = date.strftime("%Y-%m-%d")
            if account not in accounts_seen or d8 < accounts_seen[account]:
                accounts_seen[account] = d8
            note = (line.get("Transaction Line Description") or "").strip().replace('"', "'")
            comment = f"  ; {note}" if note and note != desc else ""
            postings.append(f"  {account:<48} {amount:>12.2f} USD{comment}")
            total += amount

        if not postings:
            skipped += 1
            continue
        if total != 0:
            unbalanced += 1
            postings.append(f"  Equity:Opening-Balances                          {-total:>12.2f} USD  ; AUTO-BALANCE (was off by {total})")

        header = f'{date:%Y-%m-%d} * "{payee}" "{desc}"' if payee else f'{date:%Y-%m-%d} * "{desc}"'
        meta = [f"  ; wave-id: {txn_id}"]
        if memo:
            meta.append(f"  ; memo: {memo}")
        by_year[date.year].append((date, "\n".join([header, *meta, *postings, ""])))

    out_dir = Path(args.out_dir)
    out_dir.mkdir(exist_ok=True)
    total_txns = 0
    for year, entries in sorted(by_year.items()):
        entries.sort(key=lambda t: t[0])
        path = out_dir / f"{year}.beancount"
        path.write_text(
            f";; Wave migration — {year} ({len(entries)} transactions)\n\n"
            + "\n".join(e for _, e in entries))
        print(f"wrote {path} ({len(entries)} txns)", file=sys.stderr)
        total_txns += len(entries)

    # Emit open directives for a generated accounts file
    opens = "\n".join(
        f"{d} open {a:<48} USD"
        for a, d in sorted(accounts_seen.items(), key=lambda kv: (kv[1], kv[0])))
    (out_dir.parent / "accounts_generated.beancount").write_text(
        ";; Auto-generated from Wave export — review and merge into accounts.beancount\n"
        + opens + "\n")
    print(f"wrote accounts_generated.beancount ({len(accounts_seen)} accounts)", file=sys.stderr)

    print(f"done: {total_txns} txns | skipped {skipped} | force-balanced {unbalanced}", file=sys.stderr)
    print("includes needed in main.beancount:", file=sys.stderr)
    for year in sorted(by_year):
        print(f'  include "ledger/{year}.beancount"', file=sys.stderr)


if __name__ == "__main__":
    main()
