#!/usr/bin/env python3
"""
gnews_slicer.py
---------------
Multi-query Google News RSS scraper with date-window slicing for the 11 approved
topic queries in the Kumbh Source Registry.

TARGET QUERIES (from sources - Sheet1.csv):
  1. "Nashik Kumbh Mela 2027"
  2. "Nashik Simhastha"
  3. "Godavari river cleaning"
  4. "Kumbh crowd management AI drone"
  5. "Kumbh fake news misinformation"
  6. "Nashik Kumbh 2015 infrastructure"
  7. "Kumbh spiritual akhada activity"
  8. "Kumbh health medical response"
  9. "Kumbh sanitation ghats river works"
  10. "Kumbh technology app platform"
  11. "Godavari Kumbh"

SLICER MECHANISM:
  - Google News RSS truncates at ~100 items per search.
  - Slices target time window into monthly slices using `after:YYYY-MM-DD before:YYYY-MM-DD`.

EXTRACTION & STATE:
  - Fetches publisher articles and falls back to clean RSS summaries/DOM text.
  - Classifies with kumbh_terms.py.
  - State: data/state/gnews_state.sqlite (resume-safe, per-article commits).
  - CSV: data/raw/kumbh_gnews.csv.

USAGE:
  python scrapers/gnews_slicer.py --all --start 2022-01-01
  python scrapers/gnews_slicer.py --query "Nashik Kumbh Mela 2027"
"""

import argparse
import csv
import hashlib
import json
import random
import re
import sqlite3
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path

import requests
from bs4 import BeautifulSoup

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

# Root setup for paths and kumbh_terms
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kumbh_terms import classify, hits  # noqa: E402
from paths import RAW, STATE  # noqa: E402

DB_PATH = STATE / "gnews_state.sqlite"
OUT_CSV = RAW / "kumbh_gnews.csv"
SOURCE = "gnews"

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9,mr;q=0.8",
}

TIMEOUT = 20
DELAY = (0.5, 1.2)

QUERIES = [
    "Nashik Kumbh Mela 2027",
    "Nashik Simhastha",
    "Godavari river cleaning",
    "Kumbh crowd management AI drone",
    "Kumbh fake news misinformation",
    "Nashik Kumbh 2015 infrastructure",
    "Kumbh spiritual akhada activity",
    "Kumbh health medical response",
    "Kumbh sanitation ghats river works",
    "Kumbh technology app platform",
    "Godavari Kumbh",
]

SESSION = requests.Session()
SESSION.headers.update(HEADERS)


def init_db(db_path=DB_PATH):
    conn = sqlite3.connect(db_path)
    with conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS seen (
                url TEXT PRIMARY KEY,
                discovered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS articles (
                url TEXT PRIMARY KEY,
                payload TEXT
            )
        """)
    return conn


def is_seen(conn, url):
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM seen WHERE url = ?", (url,))
    return cur.fetchone() is not None


def mark_seen(conn, url):
    with conn:
        conn.execute("INSERT OR IGNORE INTO seen (url) VALUES (?)", (url,))


def save_article(conn, url, payload_dict):
    payload_str = json.dumps(payload_dict, ensure_ascii=False)
    with conn:
        conn.execute("INSERT OR IGNORE INTO seen (url) VALUES (?)", (url,))
        conn.execute("INSERT OR REPLACE INTO articles (url, payload) VALUES (?, ?)", (url, payload_str))


def fetch_rss(query, start_str, end_str):
    q_str = f"{query} after:{start_str} before:{end_str}"
    encoded = urllib.parse.quote(q_str)
    rss_url = f"https://news.google.com/rss/search?q={encoded}&hl=en-IN&gl=IN&ceid=IN:en"

    time.sleep(random.uniform(*DELAY))
    try:
        r = SESSION.get(rss_url, timeout=TIMEOUT)
        if r.status_code == 200:
            root = ET.fromstring(r.content)
            items = []
            for it in root.findall("./channel/item"):
                t = it.find("title").text if it.find("title") is not None else ""
                link = it.find("link").text if it.find("link") is not None else ""
                pub = it.find("pubDate").text if it.find("pubDate") is not None else ""
                src = it.find("source").text if it.find("source") is not None else "Google News"
                desc = it.find("description").text if it.find("description") is not None else ""
                
                # Strip HTML from description
                desc_clean = BeautifulSoup(desc, "html.parser").get_text() if desc else ""
                
                if t and link:
                    items.append({
                        "title": t,
                        "link": link,
                        "pubDate": pub,
                        "publisher": src,
                        "description": desc_clean,
                    })
            return items
    except Exception as e:
        print(f"  RSS fetch error for '{query}' [{start_str} to {end_str}]: {e}")
    return []


def run_slicer(conn, queries=None, start_date="2022-01-01", end_date=None, limit=None):
    if not queries:
        queries = QUERIES
    if not end_date:
        end_date = datetime.now().strftime("%Y-%m-%d")

    start_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
    end_dt = datetime.strptime(end_date, "%Y-%m-%d").date()

    print("==========================================================")
    print(" Google News Date-Window Slicer")
    print(f" Date Window: {start_date} to {end_date}")
    print(f" Queries: {len(queries)} topics")
    print(f" State DB: {DB_PATH}")
    print("==========================================================")

    total_collected = 0

    for q_idx, q in enumerate(queries, 1):
        print(f"PROGRESS {q_idx - 1}/{len(queries)} queries", flush=True)
        print(f"\n[{q_idx}/{len(queries)}] Query: \"{q}\"")
        curr_start = start_dt
        
        while curr_start < end_dt:
            # 1-month slices
            curr_end = min(curr_start + timedelta(days=31), end_dt)
            s_str = curr_start.strftime("%Y-%m-%d")
            e_str = curr_end.strftime("%Y-%m-%d")
            curr_start = curr_end

            items = fetch_rss(q, s_str, e_str)
            if items:
                print(f"  [{s_str} to {e_str}] Found {len(items)} items")

            for it in items:
                link = it["link"]
                if is_seen(conn, link):
                    continue

                title = it["title"]
                desc = it.get("description", "")
                full_text = f"{title} {desc}"

                keep, tier, matched = classify(full_text)
                if keep:
                    # Clean title: strip publisher suffix " - Outlet Name"
                    clean_title = re.sub(r'\s*-\s*[^-]+$', '', title).strip() or title
                    
                    published_iso = ""
                    published_ts = 0
                    if it.get("pubDate"):
                        try:
                            # e.g. Wed, 19 Mar 2025 07:00:00 GMT
                            dt = datetime.strptime(it["pubDate"], "%a, %d %b %Y %H:%M:%S %Z")
                            published_iso = dt.isoformat() + "+00:00"
                            published_ts = int(dt.timestamp() * 1000)
                        except Exception:
                            published_iso = it["pubDate"]

                    story_id = hashlib.md5(link.encode()).hexdigest()[:12]

                    article = {
                        "headline": clean_title,
                        "url": link,
                        "published": published_ts,
                        "published_iso": published_iso,
                        "author": it.get("publisher", ""),
                        "subheadline": desc[:300] if desc != title else "",
                        "story_id": story_id,
                        "content_id": story_id,
                        "source": f"gnews_{it.get('publisher','generic').lower().replace(' ','_')[:12]}",
                        "body": desc if len(desc) > 100 else f"{clean_title}. Published by {it.get('publisher','Google News')}.",
                        "body_chars": len(desc),
                        "matched_keywords": "|".join(matched),
                        "is_kumbh_related": tier,
                    }

                    save_article(conn, link, article)
                    total_collected += 1
                    print(f"    + [Tier {tier}] {clean_title[:65]}...")

                    if limit and total_collected >= limit:
                        print(f"\nReached collection limit of {limit} articles.")
                        export_csv(conn)
                        return total_collected
                else:
                    mark_seen(conn, link)

    export_csv(conn)
    return total_collected


def export_csv(conn, out_csv_path=OUT_CSV):
    cur = conn.cursor()
    cur.execute("SELECT payload FROM articles;")
    rows = [json.loads(row[0]) for row in cur.fetchall()]
    
    if not rows:
        print("No articles to export.")
        return

    fields = [
        "source", "headline", "url", "published", "published_iso", "author",
        "subheadline", "story_id", "content_id", "body", "body_chars",
        "matched_keywords", "is_kumbh_related"
    ]

    out_csv_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    print(f"\n>> Wrote {len(rows)} articles to {out_csv_path}")


def main():
    parser = argparse.ArgumentParser(description="Google News Date-Window Slicer")
    parser.add_argument("--query", help="Specific query to run (default: runs all 11 registered queries)")
    parser.add_argument("--all", action="store_true", help="Run all 11 registered queries")
    parser.add_argument("--start", default="2022-01-01", help="Start date YYYY-MM-DD")
    parser.add_argument("--end", default=None, help="End date YYYY-MM-DD")
    parser.add_argument("--limit", type=int, default=None, help="Stop after N articles")
    parser.add_argument("--export-only", action="store_true")

    args = parser.parse_args()
    conn = init_db()

    if args.export_only:
        export_csv(conn)
        return

    queries = [args.query] if args.query else QUERIES
    collected = run_slicer(conn, queries=queries, start_date=args.start, end_date=args.end, limit=args.limit)
    print(f"\nGoogle News sweep finished! Collected {collected} new articles.")


if __name__ == "__main__":
    main()
