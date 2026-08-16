#!/usr/bin/env python3
"""One-off: repair mojibake already stored in a scraper's sqlite state.

`_fix_encoding` in the fetchers stops NEW rows being mangled, and build_corpus
repairs on the way out, but the stored payloads are still wrong -- so the state
file and the corpus disagree, and anything reading sqlite directly gets the bad
copy. This rewrites the payloads in place.

Re-decoding, not re-scraping: the damage is a pure latin-1/UTF-8 round trip and
is reversible offline, so there is no reason to re-fetch 1,567 pages.

    python repair_encoding.py                     # dry run, reports only
    python repair_encoding.py --apply             # writes, after a .bak copy
    python repair_encoding.py --apply --db deshddot_scraper/multi_state.sqlite
"""

import argparse
import json
import shutil
import sqlite3
from pathlib import Path

from build_corpus import fix_mojibake

import sys

# This file sits in pipeline/; paths.py lives in the project root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from paths import STATE  # noqa: E402
FIELDS = ("headline", "subheadline", "body")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="toi_state.sqlite",
                    help="name under data/state/, or an absolute path")
    ap.add_argument("--table", default="articles")
    ap.add_argument("--apply", action="store_true",
                    help="write the repairs; without it nothing is modified")
    a = ap.parse_args()

    db = (STATE / a.db) if not Path(a.db).is_absolute() else Path(a.db)
    if not db.exists():
        raise SystemExit(f"no such state file: {db}")

    con = sqlite3.connect(db)
    rows = list(con.execute(f"SELECT url, payload FROM {a.table}"))
    print(f"{db.name}: {len(rows)} rows")

    repairs, per_field = [], {f: 0 for f in FIELDS}
    for url, payload in rows:
        rec = json.loads(payload)
        changed = False
        for f in FIELDS:
            before = rec.get(f)
            if not before:
                continue
            after = fix_mojibake(before)
            if after != before:
                rec[f] = after
                per_field[f] += 1
                changed = True
        if changed:
            repairs.append((url, json.dumps(rec, ensure_ascii=False)))

    print(f"  rows needing repair: {len(repairs)}")
    for f, n in per_field.items():
        print(f"    {f:<12} {n}")

    if repairs:
        sample = json.loads(dict((u, p) for u, p in repairs)[repairs[0][0]])
        print(f"\n  example after repair: {sample.get('headline','')[:70]}")

    if not a.apply:
        print("\n  dry run -- nothing written. Re-run with --apply.")
        return

    if repairs:
        backup = db.with_suffix(db.suffix + ".bak")
        shutil.copy2(db, backup)
        print(f"\n  backed up -> {backup.name}")
        con.executemany(
            f"UPDATE {a.table} SET payload=? WHERE url=?",
            [(p, u) for u, p in repairs],
        )
        con.commit()
        print(f"  repaired {len(repairs)} rows in place")

    left = sum(
        1 for (_, p) in con.execute(f"SELECT url, payload FROM {a.table}")
        if any(fix_mojibake(json.loads(p).get(f) or "") != (json.loads(p).get(f) or "")
               for f in FIELDS)
    )
    print(f"  rows still containing mojibake: {left}")


if __name__ == "__main__":
    main()
