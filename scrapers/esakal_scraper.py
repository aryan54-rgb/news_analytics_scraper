#!/usr/bin/env python3
"""
esakal_scraper.py
-----------------
Scrape eSakal (Sakal Digital, https://www.esakal.com) — Maharashtra's largest
regional Marathi daily with comprehensive Nashik and North Maharashtra coverage.

DISCOVERY — TWO SEAMS:
  1. sitemap (default)
     - Reads daily sitemaps: https://www.esakal.com/sitemap/sitemap-daily-YYYY-MM-DD.xml
     - Filters article URLs by Marathi and English slug keywords (kumbh, simhastha,
       nashik, godavari, trimbak, sadhugram, etc.) before fetching.
  2. topics & sections
     - Sweeps topic pages: /topic/kumbh-mela, /topic/simhastha, /nashik

EXTRACTION:
  - Parses JSON-LD NewsArticle / Article schema for headline, body, datePublished, author.
  - Fallback to article body selectors (.article-body, #story-content, etc.).
  - Filters using kumbh_terms.py (Tier 1 core, Tier 2 impact).

STATE & OUTPUT:
  - SQLite: data/state/esakal_state.sqlite (resume-safe, per-article commits)
  - CSV: data/raw/kumbh_esakal_raw.csv (13 standard columns)

USAGE:
  python scrapers/esakal_scraper.py --mode sitemap --start 2022-01-01
  python scrapers/esakal_scraper.py --mode sitemap --limit 20
"""

import argparse
import csv
import json
import random
import re
import sqlite3
import sys
import time
import warnings
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

warnings.filterwarnings("ignore")

# Root setup for paths and kumbh_terms
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kumbh_terms import classify, hits  # noqa: E402
from paths import RAW, STATE  # noqa: E402
from scrapers.translator import translate_text  # noqa: E402

# Pudhari and Saam TV run on the same CMS as eSakal: identical daily sitemaps
# and JSON-LD. Their archive floors, probed 2026-10-14, differ:
#   esakal   sitemaps 404 before 2016-09
#   pudhari  back to 2017-11, but under ~12 URLs/day until 2021-09; Nashik
#            stories live under /maharashtra/north-maharashtra/nashik/, so
#            the slug filter catches the whole city desk
#   saamtv   back to 2018, dense only from 2021-09, ~3 Nashik URLs/day
#   sarkarnama  (probed 2026-10-16) political desk; empty in 2016, ~34
#            URLs/day by 2019, ~75/day from 2022. Its on-site search
#            counted 467 hits for सिंहस्थ and 595 for "kumbh"
# Each appends its own promo block to articleBody; build_corpus.strip_promo
# removes it, so the state files keep the body exactly as served.
SITES = {
    "esakal": "https://www.esakal.com",
    "pudhari": "https://pudhari.news",
    "saamtv": "https://saamtv.esakal.com",
    "sarkarnama": "https://sarkarnama.esakal.com",
}

BASE = SITES["esakal"]
DB_PATH = STATE / "esakal_state.sqlite"
OUT_CSV = RAW / "kumbh_esakal_raw.csv"
SOURCE = "esakal"


def use_site(name):
    """Point the module-level paths at one of SITES."""
    global BASE, DB_PATH, OUT_CSV, SOURCE
    BASE, SOURCE = SITES[name], name
    DB_PATH = STATE / f"{name}_state.sqlite"
    OUT_CSV = RAW / f"kumbh_{name}_raw.csv"

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "mr,en-IN;q=0.9,en;q=0.8",
}

TIMEOUT = 25
DELAY = (0.5, 1.2)
MIN_BODY_CHARS = 200

# Keywords for filtering article URLs in sitemaps
SLUG_KEYWORDS = [
    "kumbh", "simhastha", "sinhastha", "singhastha",
    "nashik", "nasik", "godavari", "trimbak", "tryambak",
    "ramkund", "panchavati", "tapovan", "saptashrungi",
    "sadhugram", "sadhu", "shahi-snan", "shahisnan",
    "amrit-snan", "akhada", "akhara", "peshwai", "dhwajarohan",
    "mahakumbh", "maha-kumbh", "kumbhmela", "kumbh-mela"
]

TOPIC_SLUGS = [
    "kumbh-mela",
    "simhastha",
    "simhastha-kumbh-mela",
    "nashik-kumbh-mela",
    "trimbakeshwar",
    "godavari-river"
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
    # JSON-LD sometimes escapes an emoji as half a surrogate pair (News18,
    # 2026-08); sqlite cannot encode a lone surrogate and the whole run died.
    payload_str = payload_str.encode("utf-8", "replace").decode("utf-8")
    with conn:
        conn.execute("INSERT OR IGNORE INTO seen (url) VALUES (?)", (url,))
        conn.execute("INSERT OR REPLACE INTO articles (url, payload) VALUES (?, ?)", (url, payload_str))


def fetch_url(url, retries=3):
    for i in range(retries):
        try:
            time.sleep(random.uniform(*DELAY))
            r = SESSION.get(url, timeout=TIMEOUT)
            if r.status_code == 200:
                if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
                    r.encoding = r.apparent_encoding or "utf-8"
                return r.status_code, r.text
            elif r.status_code in (404, 410):
                return r.status_code, ""
        except Exception as e:
            if i == retries - 1:
                return 0, str(e)
            time.sleep(1.0)
    return 0, "Max retries exceeded"


def matches_slug(url):
    path = urlparse(url).path.lower()
    return any(kw in path for kw in SLUG_KEYWORDS)


def extract_article(html, url):
    if not html or len(html) < 200:
        return None

    soup = BeautifulSoup(html, "html.parser")

    json_ld = None
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or "")
            items = []
            if isinstance(data, list):
                items = data
            elif isinstance(data, dict):
                items = data.get("@graph", [data])

            for item in items:
                if isinstance(item, dict) and item.get("@type") in ("NewsArticle", "Article"):
                    json_ld = item
                    break
            if json_ld:
                break
        except Exception:
            continue

    headline = ""
    subheadline = ""
    published_iso = ""
    author = ""
    body = ""
    story_id = ""

    if json_ld:
        headline = (json_ld.get("headline") or "").strip()
        subheadline = (json_ld.get("description") or "").strip()
        published_iso = (json_ld.get("datePublished") or "").strip()
        
        auth = json_ld.get("author")
        if isinstance(auth, list) and auth:
            author = auth[0].get("name", "") if isinstance(auth[0], dict) else str(auth[0])
        elif isinstance(auth, dict):
            author = auth.get("name", "")
        elif isinstance(auth, str):
            author = auth

        body = (json_ld.get("articleBody") or "").strip()

    if not headline:
        h1 = soup.find("h1")
        if h1:
            headline = h1.get_text().strip()

    if not published_iso:
        meta_time = soup.find("meta", property="article:published_time")
        if meta_time and meta_time.get("content"):
            published_iso = meta_time["content"].strip()

    if not body or len(body) < MIN_BODY_CHARS:
        body_div = (soup.find("div", class_="article-body") or
                    soup.find("div", class_="story-content") or
                    soup.find("div", class_="story-text") or
                    soup.find("article"))
        if body_div:
            for bad in body_div.find_all(["script", "style", "iframe", "aside"]):
                bad.decompose()
            paras = [p.get_text().strip() for p in body_div.find_all("p") if p.get_text().strip()]
            body = "\n\n".join(paras)

    if not headline or len(body) < MIN_BODY_CHARS:
        return None

    slug_match = re.search(r'-([a-zA-Z0-9]+)$', url.rstrip("/"))
    if slug_match:
        story_id = slug_match.group(1)
    else:
        story_id = str(hash(url) & 0xffffffff)

    published_ts = 0
    if published_iso:
        try:
            dt = datetime.fromisoformat(published_iso)
            published_ts = int(dt.timestamp() * 1000)
        except Exception:
            pass

    headline_en = translate_text(headline)
    subheadline_en = translate_text(subheadline) if subheadline else ""

    return {
        "headline_en": headline_en,
        "headline": headline,
        "url": url,
        "published": published_ts,
        "published_iso": published_iso,
        "author": author,
        "subheadline_en": subheadline_en,
        "subheadline": subheadline,
        "story_id": story_id,
        "content_id": story_id,
        "source": SOURCE,
        "body": body,
        "body_chars": len(body),
    }


def crawl_sitemaps(conn, start_date="2022-01-01", end_date=None, limit=None):
    print(f"\n--- Crawling {SOURCE} Daily Sitemaps ---")
    
    if not end_date:
        end_date = datetime.now().strftime("%Y-%m-%d")

    start_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
    end_dt = datetime.strptime(end_date, "%Y-%m-%d").date()

    curr_dt = end_dt
    collected = 0
    scanned_days = 0

    total_days = (end_dt - start_dt).days + 1
    print(f"Target date range [{start_date} to {end_date}]: {total_days} days to scan.")

    while curr_dt >= start_dt:
        print(f"PROGRESS {scanned_days}/{total_days} days", flush=True)
        dt_str = curr_dt.strftime("%Y-%m-%d")
        sm_url = f"{BASE}/sitemap/sitemap-daily-{dt_str}.xml"
        scanned_days += 1
        curr_dt -= timedelta(days=1)

        st, content = fetch_url(sm_url)
        if st != 200:
            continue

        urls = re.findall(rf'<loc>({re.escape(BASE)}/[^<>\s]+)</loc>', content)
        candidate_urls = [u for u in urls if not is_seen(conn, u) and matches_slug(u)]

        if candidate_urls:
            print(f"[{dt_str}] Found {len(candidate_urls)} candidate URLs.")

        for url in candidate_urls:
            mark_seen(conn, url)
            ast, ahtml = fetch_url(url)
            if ast != 200:
                continue

            article = extract_article(ahtml, url)
            if not article:
                continue

            full_text = f"{article['headline']} {article.get('subheadline','')} {article['body']}"
            keep, tier, matched = classify(full_text)

            if keep:
                article["matched_keywords"] = "|".join(matched)
                article["is_kumbh_related"] = tier
                save_article(conn, url, article)
                collected += 1
                print(f"  + [Tier {tier}] [{dt_str}] {article['headline'][:65]}...")

                if limit and collected >= limit:
                    print(f"\nReached limit of {limit} articles.")
                    return collected

        if scanned_days % 50 == 0:
            print(f">> Scanned {scanned_days}/{total_days} days. Total collected: {collected}")

    return collected


def export_csv(conn, out_csv_path=OUT_CSV):
    cur = conn.cursor()
    cur.execute("SELECT payload FROM articles;")
    rows = [json.loads(row[0]) for row in cur.fetchall()]
    
    if not rows:
        print("No articles to export.")
        return

    fields = [
        "source", "published_iso", "headline_en", "headline",
        "subheadline_en", "subheadline", "author", "url",
        "story_id", "content_id", "body", "body_chars",
        "matched_keywords", "is_kumbh_related", "published"
    ]

    out_csv_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    print(f"\n>> Wrote {len(rows)} articles to {out_csv_path}")


def main():
    parser = argparse.ArgumentParser(description="eSakal-CMS Kumbh Scraper")
    parser.add_argument("--site", choices=sorted(SITES), default="esakal")
    parser.add_argument("--mode", choices=["sitemap"], default="sitemap")
    parser.add_argument("--start", default="2022-01-01", help="Start date YYYY-MM-DD")
    parser.add_argument("--end", default=None, help="End date YYYY-MM-DD")
    parser.add_argument("--limit", type=int, default=None, help="Stop after N articles")
    parser.add_argument("--export-only", action="store_true")

    args = parser.parse_args()
    use_site(args.site)
    # Explicit paths: the defaults were bound at import, before use_site ran.
    conn = init_db(DB_PATH)

    if args.export_only:
        export_csv(conn, OUT_CSV)
        return

    print("==========================================================")
    print(f" {SOURCE} Kumbh Scraper")
    print(f" Start: {args.start} | End: {args.end or 'Today'}")
    print(f" State DB: {DB_PATH}")
    print("==========================================================")

    collected = crawl_sitemaps(conn, start_date=args.start, end_date=args.end, limit=args.limit)
    print(f"\nSweep complete! Collected {collected} new articles.")
    export_csv(conn, OUT_CSV)


if __name__ == "__main__":
    main()
