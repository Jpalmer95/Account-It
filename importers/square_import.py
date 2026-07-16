#!/usr/bin/env python3
"""Import Square daily sales into the beancount ledger.

Pulls Payments + Payouts from the Square API for a date range and emits
balanced beancount transactions:

  - Daily sales summary:  Square:Clearing <- Income:Sales + SalesTax liability
  - Square fees:          Expenses:Fees:PaymentProcessing
  - Payouts:              Assets:Bank:SquareChecking <- Assets:Square:Clearing

Requires SQUARE_ACCESS_TOKEN in env (or --token). Read-only API use.

Usage:
    python importers/square_import.py --since 2025-01-01 --until 2025-01-31 \
        >> ledger/2025.beancount
    bean-check main.beancount

Tax rate defaults to 0 (no tax split). Pass --tax-rate 0.0825 for an 8.25%
inclusive sales-tax jurisdiction, or set SQUARE_TAX_RATE in the environment.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from collections import defaultdict
from datetime import date
from decimal import Decimal

API = "https://connect.squareup.com/v2"


def sq(path: str, token: str, method: str = "GET", body: dict | None = None) -> dict:
    req = urllib.request.Request(
        f"{API}{path}",
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Square-Version": "2026-05-21",
        },
        data=json.dumps(body).encode() if body else None,
    )
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)


def cents(money: dict | None) -> Decimal:
    return Decimal(money.get("amount", 0)) / 100 if money else Decimal(0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", required=True)
    ap.add_argument("--until", default=date.today().isoformat())
    ap.add_argument("--token", default=os.environ.get("SQUARE_ACCESS_TOKEN"))
    ap.add_argument(
        "--tax-rate",
        type=Decimal,
        default=Decimal(os.environ.get("SQUARE_TAX_RATE", "0")),
        help="Inclusive sales-tax rate as a decimal (e.g. 0.0825). Default 0.",
    )
    ap.add_argument(
        "--bank-account",
        default="Assets:Bank:SquareChecking",
        help="Beancount account for Square payouts",
    )
    ap.add_argument(
        "--tax-account",
        default="Liabilities:SalesTax:State",
        help="Beancount account for collected sales tax",
    )
    ap.add_argument(
        "--tz-offset",
        default="-05:00",
        help="Local offset used for Square begin/end time (default US Central -05:00)",
    )
    args = ap.parse_args()
    if not args.token:
        sys.exit("Set SQUARE_ACCESS_TOKEN or pass --token")

    tax_rate = args.tax_rate
    tax_divisor = Decimal(1) + tax_rate if tax_rate else Decimal(1)

    begin = f"{args.since}T00:00:00{args.tz_offset}"
    end = f"{args.until}T23:59:59{args.tz_offset}"

    # ---- Payments (sales + fees), aggregated per day -------------------
    daily = defaultdict(lambda: {"gross": Decimal(0), "tax": Decimal(0),
                                 "tip": Decimal(0), "fee": Decimal(0)})
    cursor = None
    while True:
        qs = f"?begin_time={begin}&end_time={end}&limit=100"
        if cursor:
            qs += f"&cursor={cursor}"
        data = sq(f"/payments{qs}", args.token)
        for p in data.get("payments", []):
            if p.get("status") not in ("COMPLETED", "APPROVED"):
                continue
            day = p["created_at"][:10]
            d = daily[day]
            gross = cents(p.get("amount_money"))
            tip = cents(p.get("tip_money"))
            d["gross"] += gross
            d["tip"] += tip
            # Optional: back inclusive sales tax out of taxable amount
            # (gross minus tip). Matches many US state filing worksheets.
            if tax_rate:
                taxable = gross - tip
                d["tax"] += (taxable - taxable / tax_divisor).quantize(Decimal("0.01"))
            for fee in p.get("processing_fee", []) or []:
                d["fee"] += cents(fee.get("amount_money"))
        cursor = data.get("cursor")
        if not cursor:
            break

    for day in sorted(daily):
        d = daily[day]
        if d["gross"] == 0 and d["fee"] == 0:
            continue
        net_sales = d["gross"] - d["tip"] - d["tax"]
        print(f'{day} * "Square" "Daily sales summary"')
        print("  ; source: square-api")
        print(f"  Assets:Square:Clearing                  {d['gross'] - d['fee']:>12.2f} USD")
        print(f"  Expenses:Fees:PaymentProcessing         {d['fee']:>12.2f} USD")
        if d["tip"]:
            print(f"  Liabilities:TipsPayable                 {-d['tip']:>12.2f} USD  ; tips owed to staff")
        if d["tax"]:
            print(f"  {args.tax_account:<40} {-d['tax']:>12.2f} USD  ; collected sales tax")
        print(f"  Income:Sales                            {-net_sales:>12.2f} USD")
        print()

    # ---- Payouts (clearing -> bank) ------------------------------------
    data = sq(f"/payouts?begin_time={begin}&end_time={end}&status=PAID&limit=100", args.token)
    for po in data.get("payouts", []):
        day = po["created_at"][:10]
        amt = cents(po.get("amount_money"))
        if amt == 0:
            continue
        print(f'{day} * "Square" "Payout to bank"')
        print(f"  {args.bank_account:<40} {amt:>12.2f} USD")
        print(f"  Assets:Square:Clearing                  {-amt:>12.2f} USD")
        print()


if __name__ == "__main__":
    main()
