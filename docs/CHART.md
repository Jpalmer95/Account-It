# Chart of Accounts guide

This repo ships a small-business starter chart in `accounts.beancount`.
It is intentionally hierarchical so Fava and BQL give free subtotals
(e.g. all Utilities, all Technology, all Fees).

## Design principles

1. **COGS vs opex** — ingredients/packaging under `Expenses:COGS:*` so gross
   margin is easy to report.
2. **Payment processing separate from bank fees** — Square/Stripe are not
   "bank charges."
3. **Occupancy under Facilities** — rent, repairs, decor together.
4. **Sales tax is a liability, never income** — you collect it for the state.
5. **Tips payable** — tips collected via POS are owed to staff, not revenue.
6. **Uncategorized is temporary** — importer writes `Expenses:Uncategorized`
   with flag `!`; rules/agent/human clear it.

## Customizing

- Rename bank/card leaf accounts to match your institutions.
- Split `Income:Sales` into `Income:Sales:InStore` / `Online` if useful.
- Add state-specific sales tax accounts if multi-jurisdiction.
- Never duplicate an `open` directive for the same account.

## Wave migration

If you are migrating from Wave:

1. Export Settings → Data Export → CSV (`accounting.csv`).
2. Copy `examples/account_map.example.yaml` → private `account_map.yaml`.
3. Map every Wave account name exactly.
4. Run `python importers/wave_convert.py accounting.csv --map account_map.yaml --out ledger/`.
5. Merge `accounts_generated.beancount` into `accounts.beancount`.
6. `bean-check main.beancount` and reconcile opening balances to your last
   Wave balance sheet.

Keep real Wave CSVs and private ledgers **out of public repos**.
