# Agent workflow

This stack is intentionally agent-native: the source of truth is a git-versioned
text ledger. Agents can read/write with ordinary file tools; `bean-check`
rejects unbalanced edits.

## Daily pipeline (no LLM)

`scripts/daily_sync.sh`:

1. Pull bank transactions via SimpleFIN (pending `!` + Uncategorized)
2. Import yesterday's Square sales/payouts
3. Apply deterministic `scripts/rules.yaml`
4. `bean-check` — refuse to commit broken books
5. Commit + push

## Categorization pass (human or LLM agent)

```bash
python scripts/categorize.py --rules
python scripts/categorize.py --list          # JSON pending queue
python scripts/categorize.py --apply <id> Expenses:Supplies
bean-check main.beancount
```

Suggested agent policy:

- Auto-apply only high-confidence payee matches (or expand rules.yaml)
- Leave ambiguous vendors flagged `!` for human review in Fava
- Never invent amounts or invent accounts that are not open
- Commit messages like `books: agent categorization`

## Hermes / cron tip

Schedule daily_sync on the host; schedule a separate agent job that only runs
when `--list` is non-empty. If nothing is pending, the agent can stay silent.

## Safety

- Secrets live in `.secrets/` (gitignored)
- Real books should live in a **private** repo; this public template only ships
  a fictional Demo Cafe ledger
- Always run `bean-check` before push
