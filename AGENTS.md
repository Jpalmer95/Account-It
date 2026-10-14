# AGENTS.md — Account-It

**A self-hosted alternative to paid bookkeeping SaaS** (Wave Pro, QuickBooks). Plain-text,
double-entry, agent-friendly. Apache-2.0. Public repo.

This is the **template/generalised version**; Kynda's real ledger lives in `kynda-books`.

## Setup
```bash
python3 -m venv .venv && source .venv/bin/activate
```

## Commands
```bash
python scripts/categorize.py --list                    # pending entries needing a category
python scripts/bank_report.py --year 2025 --asof 2025-01-31
python importers/wave_convert.py /path/to/accounting.csv
python importers/simplefin_import.py --claim '<SETUP_TOKEN>'
python importers/square_import.py --since 2025-01-01 --tax-rate 0.0825
```

## PRIVACY — the hard rule
This repo is public. **Never commit:**

- Real ledger history, Wave/CSV exports
- `.secrets/` (SimpleFIN access URL, Square tokens, Fava passwords)
- `importers/.simplefin_seen.json`
- Bank account numbers, owner names, customer/vendor PII

The repo deliberately ships **only fictional "Demo Cafe" amounts**. If you are asked to
demonstrate with real data, use a scratch copy outside the repo. A published ledger cannot be
un-published.

## Notes
- Square import takes a `--tax-rate` because Square reports pre-tax; pass the local rate
  explicitly rather than guessing.
- Reports render through **Fava** (beancount's web UI).
