#!/usr/bin/env bash
# Daily books sync — code-only (no LLM).
# Pulls bank txns (SimpleFIN) + yesterday's Square sales, applies deterministic
# categorization rules, validates, commits, pushes. Fava picks up changes
# automatically (it watches the ledger file mtime).
# Anything rules can't categorize stays flagged '!' for agent/human review.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck disable=SC1091
source .venv/bin/activate

YEAR=$(date +%Y)
SINCE=$(date -d '7 days ago' +%F 2>/dev/null || date -v-7d +%F)
YESTERDAY=$(date -d 'yesterday' +%F 2>/dev/null || date -v-1d +%F)
LEDGER="ledger/${YEAR}.beancount"

# Ensure year file exists
mkdir -p ledger
touch "$LEDGER"

git pull --rebase --quiet || true

# --- Banks via SimpleFIN (idempotent via .simplefin_seen.json) ---
if [ -f .secrets/simplefin_access_url ]; then
  python importers/simplefin_import.py --since "$SINCE" --out "$LEDGER" || true
fi

# --- Square: import yesterday once (grep guard against duplicates) ---
if [ -f .secrets/env ] && ! grep -q "^${YESTERDAY} \* \"Square\" \"Daily sales summary\"" "$LEDGER" 2>/dev/null; then
  set -a; # shellcheck disable=SC1091
  source .secrets/env; set +a
  python importers/square_import.py --since "$YESTERDAY" --until "$YESTERDAY" >> "$LEDGER" || true
fi

# --- Deterministic categorization ---
python scripts/categorize.py --rules || true

# --- Validate or bail (never commit broken books) ---
bean-check main.beancount

if ! git diff --quiet || [ -n "$(git status --porcelain)" ]; then
  git add -A
  git commit -qm "books: daily sync $(date +%F)"
  git push -q || true
fi

# Report pending entries (review queue) to the cron log
python scripts/categorize.py --list
