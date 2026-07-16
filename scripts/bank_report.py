#!/usr/bin/env python3
"""Generate bank-ready financial statements (P&L + Balance Sheet) as HTML.

Usage:
    python scripts/bank_report.py [--year 2025] [--asof 2025-01-31] \
        [--title "Demo Cafe"] [--location "Your City, ST"] [--out reports/]

Produces a single self-contained HTML file suitable for printing to PDF
(Ctrl+P in any browser). Numbers use conventional accounting sign
convention (income positive, expenses positive, profit = income - expenses).
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "main.beancount"


def default_title() -> str:
    text = MAIN.read_text(encoding="utf-8", errors="ignore")
    m = re.search(r'option\s+"title"\s+"([^"]+)"', text)
    return m.group(1) if m else "Business"


def q(query: str) -> list[tuple[str, Decimal]]:
    out = subprocess.run(
        ["bean-query", "-q", "-f", "csv", str(MAIN), query],
        capture_output=True, text=True, check=True).stdout
    rows = []
    for line in out.splitlines()[1:]:
        if not line.strip():
            continue
        parts = line.rsplit(",", 1)
        amt = parts[1].replace("USD", "").strip()
        rows.append((parts[0].strip().strip('"'), Decimal(amt) if amt else Decimal(0)))
    return rows


def fmt(n: Decimal) -> str:
    neg = n < 0
    s = f"{abs(n):,.2f}"
    return f"({s})" if neg else s


def section_rows(rows, flip=False):
    """Group accounts into a tree-ish display; returns (html, total)."""
    total = Decimal(0)
    html = []
    groups: dict[str, list] = defaultdict(list)
    for acct, amt in rows:
        if amt == 0:
            continue
        val = -amt if flip else amt
        total += val
        parts = acct.split(":")
        group = parts[1] if len(parts) > 2 else parts[-1]
        leaf = ":".join(parts[2:]) or parts[-1]
        groups[group].append((leaf, val))
    for group in sorted(groups):
        items = groups[group]
        gtotal = sum(v for _, v in items)
        if len(items) == 1 and items[0][0] == group:
            html.append(f"<tr><td>{group}</td><td class='num'>{fmt(gtotal)}</td></tr>")
        else:
            html.append(f"<tr class='grp'><td>{group}</td><td class='num'>{fmt(gtotal)}</td></tr>")
            for leaf, val in sorted(items):
                html.append(f"<tr class='sub'><td>{leaf}</td><td class='num'>{fmt(val)}</td></tr>")
    return "\n".join(html), total


def main() -> None:
    ap = argparse.ArgumentParser()
    today = dt.date.today()
    ap.add_argument("--year", type=int, default=today.year)
    ap.add_argument("--asof", default=today.isoformat())
    ap.add_argument("--title", default=None, help="Business name on the report")
    ap.add_argument("--location", default="", help="Optional city/state line")
    ap.add_argument("--out", default=str(ROOT / "reports"))
    args = ap.parse_args()

    y, asof = args.year, args.asof
    title = args.title or default_title()
    loc = args.location.strip()
    meta_bits = [b for b in [loc, "Financial Statements (Cash Basis)", f"Generated {today}"] if b]
    meta = " &middot; ".join(meta_bits)

    income = q(f"SELECT account, sum(position) WHERE date >= {y}-01-01 AND date <= {asof} AND account ~ '^Income' GROUP BY account ORDER BY account")
    expenses = q(f"SELECT account, sum(position) WHERE date >= {y}-01-01 AND date <= {asof} AND account ~ '^Expenses' GROUP BY account ORDER BY account")
    assets = q(f"SELECT account, sum(position) WHERE date <= {asof} AND account ~ '^Assets' GROUP BY account ORDER BY account")
    liab = q(f"SELECT account, sum(position) WHERE date <= {asof} AND account ~ '^Liabilities' GROUP BY account ORDER BY account")
    equity = q(f"SELECT account, sum(position) WHERE date <= {asof} AND account ~ '^Equity' GROUP BY account ORDER BY account")
    re_rows = q(f"SELECT 'RE', sum(position) WHERE date <= {asof} AND account ~ '^(Income|Expenses)'")
    retained = -(re_rows[0][1] if re_rows else Decimal(0))

    inc_html, inc_total = section_rows(income, flip=True)
    exp_html, exp_total = section_rows(expenses)
    net = inc_total - exp_total

    asset_html, asset_total = section_rows(assets)
    liab_html, liab_total = section_rows(liab, flip=True)
    eq_html, eq_contrib = section_rows(equity, flip=True)
    eq_total = eq_contrib + retained
    total_le = liab_total + eq_total

    css = """body{font-family:Georgia,serif;max-width:760px;margin:40px auto;color:#222}
h1{font-size:22px;margin:0}h2{font-size:16px;border-bottom:2px solid #222;padding-bottom:4px;margin-top:36px}
.meta{color:#555;margin-bottom:8px}table{width:100%;border-collapse:collapse;margin-top:8px}
td{padding:3px 6px;font-size:14px}.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
tr.grp td{font-weight:bold;padding-top:8px}tr.sub td:first-child{padding-left:26px;color:#444}
tr.total td{border-top:1px solid #222;font-weight:bold;padding-top:6px}
tr.gtotal td{border-top:3px double #222;font-weight:bold;font-size:15px;padding-top:6px}
footer{margin-top:40px;font-size:11px;color:#777}"""

    safe_slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "financials"
    html = f"""<!doctype html><html><head><meta charset="utf-8">
<title>{title} — Financial Statements {asof}</title><style>{css}</style></head><body>
<h1>{title}</h1>
<div class="meta">{meta}</div>

<h2>Profit &amp; Loss Statement — January 1, {y} through {asof}</h2>
<table>
<tr class="grp"><td>Income</td><td></td></tr>
{inc_html}
<tr class="total"><td>Total Income</td><td class="num">{fmt(inc_total)}</td></tr>
<tr class="grp"><td>Expenses</td><td></td></tr>
{exp_html}
<tr class="total"><td>Total Expenses</td><td class="num">{fmt(exp_total)}</td></tr>
<tr class="gtotal"><td>Net Profit</td><td class="num">{fmt(net)}</td></tr>
</table>

<h2>Balance Sheet — As of {asof}</h2>
<table>
<tr class="grp"><td>Assets</td><td></td></tr>
{asset_html}
<tr class="total"><td>Total Assets</td><td class="num">{fmt(asset_total)}</td></tr>
<tr class="grp"><td>Liabilities</td><td></td></tr>
{liab_html}
<tr class="total"><td>Total Liabilities</td><td class="num">{fmt(liab_total)}</td></tr>
<tr class="grp"><td>Equity</td><td></td></tr>
{eq_html}
<tr class="sub"><td>Retained Earnings (cumulative)</td><td class="num">{fmt(retained)}</td></tr>
<tr class="total"><td>Total Equity</td><td class="num">{fmt(eq_total)}</td></tr>
<tr class="gtotal"><td>Total Liabilities &amp; Equity</td><td class="num">{fmt(total_le)}</td></tr>
</table>

<footer>Prepared from double-entry records maintained in Beancount (git-audited ledger).
Cash basis. Negative figures shown in parentheses. As of {asof}.</footer>
</body></html>"""

    out_dir = Path(args.out)
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"{safe_slug}-financials-{asof}.html"
    out.write_text(html)
    print(f"wrote {out}")
    print(f"  Net profit YTD: {fmt(net)}  |  Assets: {fmt(asset_total)}  |  L+E: {fmt(total_le)}")
    if asset_total != total_le:
        print(f"  WARNING: balance sheet off by {fmt(asset_total - total_le)}")


if __name__ == "__main__":
    main()
