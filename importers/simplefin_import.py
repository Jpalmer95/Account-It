#!/usr/bin/env python3
"""Import bank/credit-card transactions via SimpleFIN Bridge.

One-time setup:
  1. Subscribe at https://bridge.simplefin.org ($1.50/mo or $15/yr, covers
     up to 25 institutions). Connect your bank + credit cards there.
  2. Create a new app connection -> you get a SETUP TOKEN (one-time use).
  3. Claim it:   python importers/simplefin_import.py --claim '<SETUP_TOKEN>'
     This stores the permanent access URL in .secrets/simplefin_access_url
     (chmod 600, gitignored).

Regular use (idempotent — tracks seen transaction IDs):
  python importers/simplefin_import.py --since 2025-01-01 \
      --map importers/simplefin_accounts.yaml --out ledger/2025.beancount
  bean-check main.beancount

New transactions are appended with flag '!' (pending) and account
Expenses:Uncategorized so the agent/human categorization pass can find them:
  bean-query main.beancount "SELECT date,narration WHERE flag='!'"
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRETS = ROOT / ".secrets"
ACCESS_FILE = SECRETS / "simplefin_access_url"
SEEN_FILE = ROOT / "importers" / ".simplefin_seen.json"

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None


def claim(setup_token: str) -> None:
    claim_url = base64.b64decode(setup_token).decode()
    req = urllib.request.Request(claim_url, method="POST", data=b"")
    with urllib.request.urlopen(req) as resp:
        access_url = resp.read().decode().strip()
    SECRETS.mkdir(exist_ok=True)
    ACCESS_FILE.write_text(access_url)
    ACCESS_FILE.chmod(0o600)
    print(f"Access URL stored in {ACCESS_FILE} (keep out of git!)")


def fetch(access_url: str, since: str) -> dict:
    """SimpleFIN access URLs embed credentials (https://user:pass@host/...).
    urllib rejects userinfo in URLs, so split it into a Basic auth header."""
    start = int(datetime.fromisoformat(since).replace(tzinfo=timezone.utc).timestamp())
    parts = urllib.parse.urlsplit(access_url)
    auth_header = None
    if parts.username:
        creds = f"{parts.username}:{parts.password or ''}"
        auth_header = "Basic " + base64.b64encode(creds.encode()).decode()
        netloc = parts.hostname + (f":{parts.port}" if parts.port else "")
        parts = parts._replace(netloc=netloc)
    url = urllib.parse.urlunsplit(parts) + f"/accounts?start-date={start}"
    req = urllib.request.Request(url, headers={"User-Agent": "account-it/1.0"})
    if auth_header:
        req.add_header("Authorization", auth_header)
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--claim", help="One-time setup token from SimpleFIN Bridge")
    ap.add_argument("--since", default=None, help="YYYY-MM-DD")
    ap.add_argument("--map", dest="map_path",
                    default=str(ROOT / "importers" / "simplefin_accounts.yaml"))
    ap.add_argument("--out", default=None,
                    help="Ledger file to append to (default: stdout)")
    args = ap.parse_args()

    if args.claim:
        claim(args.claim)
        return

    if not ACCESS_FILE.exists():
        sys.exit("No access URL. Run with --claim '<SETUP_TOKEN>' first.")
    if not args.since:
        sys.exit("--since YYYY-MM-DD required")

    acct_map: dict[str, str] = {}
    if yaml and Path(args.map_path).exists():
        data = yaml.safe_load(Path(args.map_path).read_text()) or {}
        acct_map = data.get("accounts", {})

    seen: set[str] = set()
    if SEEN_FILE.exists():
        seen = set(json.loads(SEEN_FILE.read_text()))
    # Also dedupe against ids already present in the ledger files themselves —
    # this makes imports idempotent across machines (the seen-file is local
    # state and gitignored, but the ledger is shared via git).
    ledger_dir = ROOT / "ledger"
    if ledger_dir.exists():
        for lf in ledger_dir.glob("*.beancount"):
            for m in re.finditer(r"; simplefin-id: (\S+)", lf.read_text()):
                seen.add(m.group(1))

    payload = fetch(ACCESS_FILE.read_text().strip(), args.since)
    for err in payload.get("errors", []):
        print(f"; WARNING from SimpleFIN: {err}", file=sys.stderr)

    lines: list[str] = []
    new_ids: list[str] = []
    for account in payload.get("accounts", []):
        sf_name = account.get("name", "?")
        sf_org = (account.get("org") or {}).get("name", "")
        bean_account = acct_map.get(account.get("id", "")) or acct_map.get(sf_name) \
            or "Assets:Bank:Checking"
        for txn in account.get("transactions", []):
            tid = txn.get("id", "")
            if tid in seen:
                continue
            posted = datetime.fromtimestamp(
                int(txn.get("posted") or txn.get("transacted_at") or 0),
                tz=timezone.utc).date()
            amount = Decimal(str(txn.get("amount", "0")))
            desc = (txn.get("description") or "").replace('"', "'").strip()
            payee = (txn.get("payee") or "").replace('"', "'").strip()
            header = (f'{posted} ! "{payee}" "{desc}"' if payee
                      else f'{posted} ! "{desc}"')
            lines += [
                header,
                f"  ; simplefin-id: {tid}",
                f"  ; source: {sf_org} / {sf_name}",
                f"  {bean_account:<44} {amount:>12.2f} USD",
                f"  {'Expenses:Uncategorized':<44} {-amount:>12.2f} USD",
                "",
            ]
            new_ids.append(tid)

    if not lines:
        print("; no new transactions", file=sys.stderr)
        return

    text = "\n".join(lines)
    if args.out:
        with open(args.out, "a") as f:
            f.write("\n" + text)
        print(f"appended {len(new_ids)} txns to {args.out}", file=sys.stderr)
    else:
        print(text)

    seen.update(new_ids)
    SEEN_FILE.write_text(json.dumps(sorted(seen)))


if __name__ == "__main__":
    main()
