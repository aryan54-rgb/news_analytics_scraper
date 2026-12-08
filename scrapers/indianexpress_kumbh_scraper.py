#!/usr/bin/env python3
"""
indianexpress_kumbh_scraper.py
------------------------------
Scrape The Indian Express (English, https://indianexpress.com) coverage of the
Nashik-Trimbakeshwar Simhastha Kumbh Mela 2027, Maha Kumbh Prayagraj 2025/2019,
and Nashik Kumbh 2015 historical precedent.

DISCOVERY — TWO SEAMS:

  1. sitemap (default)
     - Reads https://indianexpress.com/archive-sitemap.xml containing day-wise
       sitemaps: https://indianexpress.com/sitemap.xml?yyyy=YYYY&mm=MM&dd=DD
     - Filters article URLs by slug keywords (kumbh, simhastha, nashik, godavari, etc.)
       before fetching, minimizing unnecessary network traffic.
     - Supports date filtering (--start, --end) reaching back to 2014-2015.

  2. topics
     - Sweeps /about/<slug>/ topic archives (kumbh-mela, maha-kumbh, mahakumbh,
       simhastha, nashik, trimbakeshwar) across paginated pages (/page/2/, etc.).

EXTRACTION:
  - Extracts full article text from JSON-LD NewsArticle/Article `articleBody`
    or DOM fallback (`#pcl-full-content p`, `.story-details p`, `.full-details p`).
  - Classifies with kumbh_terms.py (tier 1 core, tier 2 impact).

OUTPUT & STATE:
  - Output CSV: data/raw/kumbh_indianexpress_raw.csv (13 standard columns)
  - SQLite State: data/state/indianexpress_state.sqlite (resume-safe, per-article commits)

USAGE:
  python scrapers/indianexpress_kumbh_scraper.py --mode sitemap --start 2015-01-01
  python scrapers/indianexpress_kumbh_scraper.py --mode topics
  python scrapers/indianexpress_kumbh_scraper.py --mode both --start 2014-01-01
  python scrapers/indianexpress_kumbh_scraper.py --mode sitemap --limit 20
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
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

warnings.filterwarnings("ignore")

try:
    import trafilatura
    HAS_TRAFILATURA = True
except ImportError:
    HAS_TRAFILATURA = False

# Root setup for paths and kumbh_terms
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kumbh_terms import classify, hits  # noqa: E402
from paths import RAW, STATE  # noqa: E402

BASE = "https://indianexpress.com"
DB_PATH = STATE / "indianexpress_state.sqlite"
OUT_CSV = RAW / "kumbh_indianexpress_raw.csv"
SOURCE = "indianexpress"

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
}

TIMEOUT = 25
DELAY = (0.6, 1.4)
MIN_BODY_CHARS = 200

# Keywords to match in URL slugs during sitemap sweep
SLUG_KEYWORDS = [
    "kumbh", "simhastha", "sinhastha", "singhastha",
    "nashik", "nasik", "godavari", "trimbak", "tryambak",
    "ramkund", "panchavati", "tapovan", "saptashrungi",
    "sadhugram", "sadhu", "shahi-snan", "shahi_snan", "shahisnan",
    "amrit-snan", "akhada", "akhara", "peshwai", "dhwajarohan",
    "mahakumbh", "maha-kumbh", "maha_kumbh"
]

TOPIC_SLUGS = [
    "kumbh-mela",
    "maha-kumbh",
    "mahakumbh",
    "simhastha",
    "nashik",
    "trimbakeshwar"
]

SESSION = requests.Session()
SESSION.headers.update(HEADERS)


def init_db(db_path=DB_PATH):
    """Ensure database and schema exist."""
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


def fetch_url(url, retries=3):
    """Fetch URL with retries, timeout and encoding protection."""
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
    """Check if URL contains any Kumbh or Nashik keywords in its path/slug."""
    path = urlparse(url).path.lower()
    return any(kw in path for kw in SLUG_KEYWORDS)


def extract_article(html, url):
    """Extract structured article data from Indian Express HTML."""
    if not html or len(html) < 200:
        return None

    soup = BeautifulSoup(html, "html.parser")

    # 1. Try JSON-LD NewsArticle / Article schema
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
                if isinstance(item, dict) and item.get("@type") in ("NewsArticle", "Article", "ReportageNewsArticle"):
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
        
        # Author
        auth_field = json_ld.get("author")
        if isinstance(auth_field, list) and auth_field:
            author = auth_field[0].get("name", "") if isinstance(auth_field[0], dict) else str(auth_field[0])
        elif isinstance(auth_field, dict):
            author = auth_field.get("name", "")
        elif isinstance(auth_field, str):
            author = auth_field

        body = (json_ld.get("articleBody") or "").strip()

    # 2. Fallbacks for headline / dates / author if missing
    if not headline:
        h1 = soup.find("h1", class_="native_story_title") or soup.find("h1", class_="heading") or soup.find("h1")
        if h1:
            headline = h1.get_text().strip()

    if not subheadline:
        sub_el = soup.find("h2", class_="story-sub-title") or soup.find("h2", class_="synopsis") or soup.find("h2")
        if sub_el:
            subheadline = sub_el.get_text().strip()

    if not published_iso:
        time_tag = soup.find("meta", property="article:published_time") or soup.find("meta", itemprop="datePublished")
        if time_tag and time_tag.get("content"):
            published_iso = time_tag["content"].strip()

    if not author:
        auth_el = soup.find("a", class_="auth-name") or soup.find("div", class_="editor")
        if auth_el:
            author = auth_el.get_text().strip()

    # 3. Fallback for body text if JSON-LD was empty or truncated
    if not body or len(body) < MIN_BODY_CHARS:
        body_div = (soup.find("div", id="pcl-full-content") or
                    soup.find("div", class_="story-details") or
                    soup.find("div", class_="full-details") or
                    soup.find("div", class_="articles"))
        if body_div:
            # Drop ads, scripts, embeds
            for bad in body_div.find_all(["script", "style", "iframe", "figure", "aside"]):
                bad.decompose()
            paras = [p.get_text().strip() for p in body_div.find_all("p") if p.get_text().strip()]
            body = "\n\n".join(paras)

    # 4. Trafilatura ultimate fallback if still too short
    if (not body or len(body) < MIN_BODY_CHARS) and HAS_TRAFILATURA:
        extracted = trafilatura.extract(html)
        if extracted and len(extracted) > len(body):
            body = extracted

    if not headline or len(body) < MIN_BODY_CHARS:
        return None

    # Parse story ID from URL if present (e.g. ...-9780144/)
    id_match = re.search(r'-(\d+)/?$', url)
    if id_match:
        story_id = id_match.group(1)
    else:
        story_id = hashlib.md5(url.encode()).hexdigest()[:10]

    # Convert published_iso to epoch timestamp
    published_ts = 0
    if published_iso:
        try:
            # Handles 2025-01-15T03:36:25+05:30
            dt = datetime.fromisoformat(published_iso)
            published_ts = int(dt.timestamp() * 1000)
        except Exception:
            pass

    return {
        "headline": headline,
        "url": url,
        "published": published_ts,
        "published_iso": published_iso,
        "author": author,
        "subheadline": subheadline,
        "story_id": story_id,
        "content_id": story_id,
        "source": SOURCE,
        "body": body,
        "body_chars": len(body),
    }


def crawl_topics(conn, max_pages=30, limit=None):
    """Crawl Indian Express topic pages."""
    print("\n--- Crawling Indian Express Topics ---")
    collected = 0
    
    for slug in TOPIC_SLUGS:
        print(f"\n[Topic] {slug}")
        page = 1
        consecutive_empty = 0

        while page <= max_pages:
            if page == 1:
                topic_url = f"{BASE}/about/{slug}/"
            else:
                topic_url = f"{BASE}/about/{slug}/page/{page}/"

            st, html = fetch_url(topic_url)
            if st != 200:
                print(f"  Page {page} returned status {st}, moving to next topic.")
                break

            soup = BeautifulSoup(html, "html.parser")
            # Look for article links
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"].split("#")[0].split("?")[0]
                if href.startswith(f"{BASE}/article/") and href not in links:
                    links.append(href)

            if not links:
                consecutive_empty += 1
                if consecutive_empty >= 2:
                    break
            else:
                consecutive_empty = 0

            print(f"  Page {page}: found {len(links)} article links.")

            for link in links:
                if is_seen(conn, link):
                    continue

                mark_seen(conn, link)
                art_st, art_html = fetch_url(link)
                if art_st != 200:
                    continue

                article = extract_article(art_html, link)
                if not article:
                    continue

                # Classify
                full_text = f"{article['headline']} {article.get('subheadline','')} {article['body']}"
                keep, tier, matched = classify(full_text)

                if keep:
                    article["matched_keywords"] = "|".join(matched)
                    article["is_kumbh_related"] = tier
                    save_article(conn, link, article)
                    collected += 1
                    print(f"    + [Tier {tier}] {article['headline'][:70]}...")

                    if limit and collected >= limit:
                        print(f"\nReached limit of {limit} articles.")
                        return collected
                else:
                    mark_seen(conn, link)

            page += 1

    return collected


def crawl_sitemaps(conn, start_date=None, end_date=None, limit=None, slug_only=True):
    """Crawl Indian Express daily sitemaps from archive-sitemap.xml."""
    print("\n--- Crawling Indian Express Sitemaps Archive ---")
    
    archive_url = f"{BASE}/archive-sitemap.xml"
    st, html = fetch_url(archive_url)
    if st != 200:
        print(f"Failed to fetch archive sitemap ({st}), attempting fallback to news sitemaps.")
        return 0

    # Parse all day sitemaps
    # Format: https://indianexpress.com/sitemap.xml?yyyy=2026&mm=06&dd=02
    day_sitemaps = re.findall(r'<loc>(?:<!\[CDATA\[)?(https://indianexpress\.com/sitemap\.xml\?yyyy=\d{4}&mm=\d{2}&dd=\d{2})(?:\]\]>)?</loc>', html)
    print(f"Found {len(day_sitemaps)} daily sitemap entries in archive index.")

    if not start_date:
        start_date = "2014-01-01"
    if not end_date:
        end_date = datetime.now().strftime("%Y-%m-%d")

    # Filter sitemaps by date window
    valid_sitemaps = []
    for sm in day_sitemaps:
        match = re.search(r'yyyy=(\d{4})&mm=(\d{2})&dd=(\d{2})', sm)
        if match:
            sm_date = f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
            if start_date <= sm_date <= end_date:
                valid_sitemaps.append((sm_date, sm))

    # Sort newest to oldest
    valid_sitemaps.sort(key=lambda x: x[0], reverse=True)
    print(f"Target date range [{start_date} to {end_date}]: {len(valid_sitemaps)} sitemaps to scan.")

    collected = 0
    scanned_sitemaps = 0

    for sm_date, sm_url in valid_sitemaps:
        scanned_sitemaps += 1
        st, sm_content = fetch_url(sm_url)
        if st != 200:
            continue

        urls = re.findall(r'<loc>(?:<!\[CDATA\[)?(https://indianexpress\.com/article/[^<>\s]+)(?:\]\]>)?</loc>', sm_content)
        
        # Filter URLs
        candidate_urls = []
        for u in urls:
            u_clean = u.split("?")[0]
            if is_seen(conn, u_clean):
                continue
            if slug_only:
                if matches_slug(u_clean):
                    candidate_urls.append(u_clean)
            else:
                candidate_urls.append(u_clean)

        if candidate_urls:
            print(f"[{sm_date}] Found {len(candidate_urls)} candidate URLs in sitemap.")

        for url in candidate_urls:
            mark_seen(conn, url)
            art_st, art_html = fetch_url(url)
            if art_st != 200:
                continue

            article = extract_article(art_html, url)
            if not article:
                continue

            full_text = f"{article['headline']} {article.get('subheadline','')} {article['body']}"
            keep, tier, matched = classify(full_text)

            if keep:
                article["matched_keywords"] = "|".join(matched)
                article["is_kumbh_related"] = tier
                save_article(conn, url, article)
                collected += 1
                print(f"  + [Tier {tier}] [{sm_date}] {article['headline'][:65]}...")

                if limit and collected >= limit:
                    print(f"\nReached limit of {limit} articles.")
                    return collected

        if scanned_sitemaps % 50 == 0:
            print(f">> Scanned {scanned_sitemaps}/{len(valid_sitemaps)} days. Total collected so far: {collected}")

    return collected


def export_csv(conn, out_csv_path=OUT_CSV):
    """Export all articles in state to CSV."""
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
    parser = argparse.ArgumentParser(description="Indian Express Kumbh Scraper")
    parser.add_argument("--mode", choices=["sitemap", "topics", "both"], default="sitemap",
                        help="Discovery mode: sitemap (archive sweep), topics (tag pages), or both")
    parser.add_argument("--start", default="2014-01-01", help="Start date YYYY-MM-DD for sitemap mode (default: 2014-01-01)")
    parser.add_argument("--end", default=None, help="End date YYYY-MM-DD for sitemap mode (default: today)")
    parser.add_argument("--limit", type=int, default=None, help="Stop after collecting N new articles")
    parser.add_argument("--max-pages", type=int, default=30, help="Max pages per topic in topic mode")
    parser.add_argument("--no-slug-filter", action="store_true", help="Fetch all URLs in sitemap (very slow, not recommended)")
    parser.add_argument("--export-only", action="store_true", help="Just export existing SQLite state to CSV")
    
    args = parser.parse_args()

    conn = init_db()

    if args.export_only:
        export_csv(conn)
        return

    print("==========================================================")
    print(" Indian Express Kumbh Scraper")
    print(f" Mode: {args.mode} | Start: {args.start} | End: {args.end or 'Today'}")
    print(f" State DB: {DB_PATH}")
    print("==========================================================")

    total_collected = 0

    if args.mode in ("topics", "both"):
        cnt = crawl_topics(conn, max_pages=args.max_pages, limit=args.limit)
        total_collected += cnt

    if args.mode in ("sitemap", "both") and (not args.limit or total_collected < args.limit):
        remaining_limit = (args.limit - total_collected) if args.limit else None
        cnt = crawl_sitemaps(conn, start_date=args.start, end_date=args.end,
                             limit=remaining_limit, slug_only=not args.no_slug_filter)
        total_collected += cnt

    print(f"\nSweep complete! Collected {total_collected} new articles.")
    export_csv(conn)


if __name__ == "__main__":
    import hashlib
    main()
