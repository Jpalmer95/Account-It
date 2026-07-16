#!/usr/bin/env python3
"""Categorization helpers for pending (!) entries.

Designed for both humans and agents:

  --list            print pending entries as JSON
  --rules           apply deterministic payee rules from rules.yaml, rewrite
                    matching pending entries in place (flag -> *, account set)
  --apply ID ACCOUNT  categorize a single pending entry by id comment

Agent workflow:
  1. python scripts/categorize.py --rules        (handles the obvious ~80%)
  2. python scripts/categorize.py --list         (remaining ambiguous ones)
  3. LLM judges each; for confident ones: --apply <id> <account>
  4. Anything still '!' is left for the human in Fava.

Always run bean-check afterwards; this script also runs it automatically
after any rewrite and reverts the file if validation fails.

IDs are taken from the first matching comment among:
  ; simplefin-id: ...
  ; wave-id: ...
  ; txn-id: ...
If none exist, the full header line is used as a fallback match key.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEDGER_DIR = ROOT / "ledger"
MAIN = ROOT / "main.beancount"
RULES = ROOT / "scripts" / "rules.yaml"

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None

TXN_RE = re.compile(
    r'^(?P<date>\d{4}-\d{2}-\d{2}) ! (?P<rest>.*)$'
)
ID_PATTERNS = (
    re.compile(r";\s*simplefin-id:\s*(\S+)"),
    re.compile(r";\s*wave-id:\s*(\S+)"),
    re.compile(r";\s*txn-id:\s*(\S+)"),
)


def iter_pending(text: str):
    """Yield (start_line, end_line, block_lines) for each pending txn."""
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if TXN_RE.match(lines[i]):
            j = i + 1
            while j < len(lines) and (lines[j].startswith("  ") or lines[j].strip() == ""):
                if lines[j].strip() == "" and j + 1 < len(lines) and not lines[j + 1].startswith("  "):
                    break
                j += 1
            yield i, j, lines[i:j]
            i = j
        else:
            i += 1


def block_meta(block: list[str]) -> dict:
    meta = {"header": block[0]}
    m = re.match(r'^(\d{4}-\d{2}-\d{2}) ! (?:"([^"]*)" )?"([^"]*)"', block[0])
    if m:
        meta["date"], meta["payee"], meta["narration"] = m.group(1), m.group(2) or "", m.group(3)
    joined = "\n".join(block)
    for pat in ID_PATTERNS:
        found = pat.search(joined)
        if found:
            meta["id"] = found.group(1)
            break
    if "id" not in meta:
        meta["id"] = block[0]
    for line in block:
        amt = re.match(r"\s+(Assets|Liabilities)[\w:.-]*\s+(-?[\d.]+) USD", line)
        if amt:
            meta["amount"] = amt.group(2)
    return meta


def bean_check() -> bool:
    r = subprocess.run(["bean-check", str(MAIN)], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr or r.stdout, file=sys.stderr)
    return r.returncode == 0


def rewrite(path: Path, txn_id: str, account: str) -> bool:
    text = path.read_text()
    backup = text
    out_lines = text.splitlines()
    changed = False
    for start, end, block in iter_pending(text):
        if txn_id not in "\n".join(block):
            continue
        block = [block[0].replace(" ! ", " * ", 1)] + [
            l.replace("Expenses:Uncategorized", f"{account:<22}".strip())
            if "Expenses:Uncategorized" in l else l
            for l in block[1:]
        ]
        out_lines[start:end] = block
        changed = True
        break
    if not changed:
        return False
    path.write_text("\n".join(out_lines) + ("\n" if text.endswith("\n") else ""))
    if not bean_check():
        path.write_text(backup)
        print(f"REVERTED {txn_id}: bean-check failed", file=sys.stderr)
        return False
    return True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--rules", action="store_true")
    ap.add_argument("--apply", nargs=2, metavar=("ID", "ACCOUNT"))
    args = ap.parse_args()

    ledgers = sorted(LEDGER_DIR.glob("*.beancount"))

    if args.list:
        pending = []
        for path in ledgers:
            for _, _, block in iter_pending(path.read_text()):
                meta = block_meta(block)
                meta["file"] = path.name
                pending.append(meta)
        print(json.dumps(pending, indent=2))
        return

    if args.apply:
        txn_id, account = args.apply
        for path in ledgers:
            if rewrite(path, txn_id, account):
                print(f"categorized {txn_id} -> {account}")
                return
        sys.exit(f"pending txn with id {txn_id} not found")

    if args.rules:
        if yaml is None:
            sys.exit("pip install pyyaml")
        rules = (yaml.safe_load(RULES.read_text()) or {}).get("rules", []) if RULES.exists() else []
        if not rules:
            sys.exit(f"No rules in {RULES}")
        applied = 0
        for path in ledgers:
            todo = []
            for _, _, block in iter_pending(path.read_text()):
                meta = block_meta(block)
                hay = f"{meta.get('payee','')} {meta.get('narration','')}".lower()
                for rule in rules:
                    if re.search(rule["match"].lower(), hay):
                        todo.append((meta.get("id"), rule["account"]))
                        break
            for tid, account in todo:
                if tid and rewrite(path, tid, account):
                    applied += 1
        print(f"applied rules to {applied} transactions")
        return

    ap.print_help()


if __name__ == "__main__":
    main()
