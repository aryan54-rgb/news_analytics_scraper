#!/usr/bin/env python3
"""
translate_live_state.py
-----------------------
Scan all state databases (kumbh_wp.sqlite, esakal_state.sqlite, lokmat_state.sqlite, etc.)
and populate headline_en and subheadline_en in-place for every Marathi article.
"""

import json
import re
import sqlite3
import sys
from pathlib import Path

# Paths
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from paths import STATE
from scrapers.translator import translate_text

DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def translate_state_db(db_path):
    if not db_path.exists():
        return
    print(f"\nScanning: {db_path.name}")
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='articles';")
    if not cur.fetchone():
        return

    cur.execute("SELECT url, payload FROM articles;")
    rows = cur.fetchall()
    updated = 0

    for url, payload_str in rows:
        try:
            d = json.loads(payload_str)
            hl = d.get("headline", "")
            sub = d.get("subheadline", "")
            
            needs_update = False

            # Translate headline if Marathi and missing headline_en
            if not d.get("headline_en") or d.get("headline_en") == "":
                if DEVANAGARI.search(hl):
                    d["headline_en"] = translate_text(hl)
                    needs_update = True
                else:
                    d["headline_en"] = hl
                    needs_update = True

            # Translate subheadline if Marathi and missing subheadline_en
            if (not d.get("subheadline_en") or d.get("subheadline_en") == "") and sub:
                if DEVANAGARI.search(sub):
                    d["subheadline_en"] = translate_text(sub)
                    needs_update = True
                else:
                    d["subheadline_en"] = sub
                    needs_update = True

            if needs_update:
                new_payload = json.dumps(d, ensure_ascii=False)
                with conn:
                    conn.execute("UPDATE articles SET payload = ? WHERE url = ?", (new_payload, url))
                updated += 1
                if updated % 100 == 0:
                    print(f"  Translated {updated}/{len(rows)} articles...", flush=True)
        except Exception:
            continue

    print(f">> Done {db_path.name}: {updated} articles updated with English translations.")


def main():
    target_dbs = [
        STATE / "esakal_state.sqlite",
        STATE / "lokmat_state.sqlite",
        STATE / "multi_state.sqlite",
        STATE / "kumbh_wp.sqlite",
        STATE / "gnews_state.sqlite",
        STATE / "indianexpress_state.sqlite",
    ]

    for db_path in target_dbs:
        translate_state_db(db_path)


if __name__ == "__main__":
    main()
