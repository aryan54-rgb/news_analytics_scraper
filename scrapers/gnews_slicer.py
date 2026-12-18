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
from scrapers.web_collector import content_type_for, extract_article, get as fetch_page, robots_ok  # noqa: E402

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
    # Team-submitted topic queries (sources sheet #10, #11, #14).
    "Kumbh environment river pollution Nashik",
    "Kumbh crowd safety police Nashik",
    "Nashik Kumbh roads power infrastructure",
]

# Marathi edition: outlets we have no scraper for write about this in Marathi
# first, and the English edition never surfaces them.
MARATHI_QUERIES = [
    "नाशिक कुंभमेळा",
    "सिंहस्थ नाशिक",
    "साधुग्राम",
    "त्र्यंबकेश्वर कुंभ",
    "गोदावरी प्रदूषण नाशिक",
]

# Publishers that 403 direct scraping or that our scrapers only cover shallowly.
SITE_QUERIES = [f"Nashik Kumbh site:{s}" for s in (
    "lokmat.com", "divyamarathi.bhaskar.com", "zeenews.india.com/marathi",
    "freepressjournal.in", "mid-day.com", "pib.gov.in",
    # Team-submitted outlets with no direct scraper; gnews is the only route in.
    "apnews.com", "newsonair.gov.in", "khaleejtimes.com", "gulfnews.com",
    "aajtak.in", "reuters.com", "ndtv.com", "bbc.com", "thewire.in",
    "deccanherald.com", "deccanchronicle.com", "thehindu.com", "ddnews.gov.in",
    "oneindia.com", "travel.economictimes.indiatimes.com", "thebetterindia.com",
    # DTE's /rss/pollution and /rss/water 404 and its /feed is an empty shell
    # (checked 2026-12-18), so the sheet's two DTE feeds can only come in here.
    "downtoearth.org.in")]

EDITIONS = {"en": "hl=en-IN&gl=IN&ceid=IN:en", "mr": "hl=mr&gl=IN&ceid=IN:mr"}

SESSION = requests.Session()
SESSION.headers.update(HEADERS)


def decode_gnews_url(link):
    """Resolve a news.google.com/rss/articles/... link to the publisher URL.

    Google no longer redirects these links: the article id is opaque, and the
    real URL comes from a batchexecute call that needs the signature and
    timestamp embedded in the interstitial page. Returns "" on any failure, so
    the caller keeps the snippet instead of losing the row.
    """
    try:
        gid = link.split("/articles/")[1].split("?")[0]
        page = SESSION.get(f"https://news.google.com/rss/articles/{gid}", timeout=TIMEOUT)
        sg = re.search(r'data-n-a-sg="([^"]+)"', page.text)
        ts = re.search(r'data-n-a-ts="([^"]+)"', page.text)
        if not (sg and ts):
            return ""
        inner = ["garturlreq", [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None,
                                 None, None, None, None, 0, 1], "X", "X", 1, [1, 1, 1], 1, 1,
                                None, 0, 0, None, 0], gid, int(ts.group(1)), sg.group(1)]
        body = "f.req=" + urllib.parse.quote(json.dumps([[["Fbv4je", json.dumps(inner), None, "generic"]]]))
        r = SESSION.post("https://news.google.com/_/DotsSplashUi/data/batchexecute", data=body,
                         headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"},
                         timeout=TIMEOUT)
        m = re.search(r'garturlres\\",\\"(.*?)\\"', r.text)
        return m.group(1) if m else ""
    except Exception:
        return ""


def fetch_full_article(link):
    """(real_url, article dict) for a Google News link, or ("", None)."""
    real = decode_gnews_url(link)
    if not real or not robots_ok(real):
        return "", None
    r = fetch_page(real)
    time.sleep(random.uniform(*DELAY))
    if r is None:
        return real, None
    try:
        return real, extract_article(r.text, real)
    except Exception:
        return real, None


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


def fetch_rss(query, start_str, end_str, edition="en"):
    q_str = f"{query} after:{start_str} before:{end_str}"
    encoded = urllib.parse.quote(q_str)
    rss_url = f"https://news.google.com/rss/search?q={encoded}&{EDITIONS[edition]}"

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
    # A named --query runs alone; the default sweep adds Marathi and site: queries.
    jobs = [(q, "en") for q in queries] if queries else (
        [(q, "en") for q in QUERIES + SITE_QUERIES] + [(q, "mr") for q in MARATHI_QUERIES])
    queries = jobs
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

    for q_idx, (q, edition) in enumerate(queries, 1):
        print(f"PROGRESS {q_idx - 1}/{len(queries)} queries", flush=True)
        print(f"\n[{q_idx}/{len(queries)}] Query: \"{q}\"")
        curr_start = start_dt
        
        while curr_start < end_dt:
            # 1-month slices
            curr_end = min(curr_start + timedelta(days=31), end_dt)
            s_str = curr_start.strftime("%Y-%m-%d")
            e_str = curr_end.strftime("%Y-%m-%d")
            curr_start = curr_end

            items = fetch_rss(q, s_str, e_str, edition)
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

                    # Upgrade the snippet to the real article where we can. The
                    # row keeps the snippet if decoding or fetching fails.
                    real_url, full = fetch_full_article(link)
                    url, body_text = link, ""
                    if full and len(full["body"]) >= 250:
                        url, body_text = real_url, full["body"]
                        keep2, tier, matched = classify(f"{clean_title} {body_text[:4000]} {real_url}",
                                                        headline=clean_title)
                        if not keep2:   # the snippet matched but the article does not
                            mark_seen(conn, link)
                            continue
                    elif real_url:
                        url = real_url
                    if url != link and conn.execute("SELECT 1 FROM articles WHERE url=?", (url,)).fetchone():
                        mark_seen(conn, link)
                        continue

                    story_id = hashlib.md5(url.encode()).hexdigest()[:12]

                    article = {
                        "headline": clean_title,
                        "url": url,
                        "content_type": _gnews_content_type(url),
                        "published": published_ts,
                        "published_iso": published_iso,
                        "author": it.get("publisher", ""),
                        "subheadline": desc[:300] if desc != title else "",
                        "story_id": story_id,
                        "content_id": story_id,
                        "source": f"gnews_{it.get('publisher','generic').lower().replace(' ','_')[:12]}",
                        "body": body_text or (desc if len(desc) > 100 else f"{clean_title}. Published by {it.get('publisher','Google News')}."),
                        "body_chars": len(body_text) or len(desc),
                        "matched_keywords": "|".join(matched),
                        "is_kumbh_related": tier,
                    }

                    save_article(conn, url, article)
                    mark_seen(conn, link)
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


def _gnews_content_type(url):
    """Google News carries mostly newspapers, so the web_collector default of
    "web" would mislabel them; only the specific kinds are kept."""
    ct = content_type_for(url)
    return "news" if ct == "web" else ct


def backfill_bodies(conn, limit=None):
    """Re-fetch rows stored as a Google link plus snippet (body under 250 chars).

    The real URL replaces the Google one as the row key; the old link stays in
    `seen` so the sweep never re-adds it.
    """
    rows = conn.execute("SELECT url, payload FROM articles WHERE url LIKE 'https://news.google.com/%'").fetchall()
    done = 0
    for old_url, payload in rows:
        rec = json.loads(payload)
        if rec.get("body_chars", 0) >= 250:
            continue
        real_url, full = fetch_full_article(old_url)
        if not full or len(full["body"]) < 250:
            continue
        if conn.execute("SELECT 1 FROM articles WHERE url=?", (real_url,)).fetchone():
            with conn:
                conn.execute("DELETE FROM articles WHERE url=?", (old_url,))
            continue
        rec.update(url=real_url, body=full["body"], body_chars=len(full["body"]),
                   content_type=_gnews_content_type(real_url),
                   story_id=hashlib.md5(real_url.encode()).hexdigest()[:12])
        rec["content_id"] = rec["story_id"]
        with conn:
            conn.execute("DELETE FROM articles WHERE url=?", (old_url,))
            conn.execute("INSERT OR IGNORE INTO seen (url) VALUES (?)", (real_url,))
            conn.execute("INSERT OR REPLACE INTO articles (url, payload) VALUES (?, ?)",
                         (real_url, json.dumps(rec, ensure_ascii=False)))
        done += 1
        print(f"  upgraded {real_url[:90]}", flush=True)
        if limit and done >= limit:
            break
    return done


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
        "matched_keywords", "is_kumbh_related", "content_type"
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
    parser.add_argument("--backfill-bodies", action="store_true",
                        help="replace stored Google-link snippet rows with the real article")

    args = parser.parse_args()
    conn = init_db()

    if args.export_only:
        export_csv(conn)
        return

    if args.backfill_bodies:
        print(f"Upgraded {backfill_bodies(conn, args.limit)} rows")
        export_csv(conn)
        return

    queries = [args.query] if args.query else None
    collected = run_slicer(conn, queries=queries, start_date=args.start, end_date=args.end, limit=args.limit)
    print(f"\nGoogle News sweep finished! Collected {collected} new articles.")


if __name__ == "__main__":
    main()
