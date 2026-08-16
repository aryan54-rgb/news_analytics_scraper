#!/usr/bin/env python3
"""
toi_kumbh_scraper.py
--------------------
Scrape Times of India articles about the Nashik-Trimbakeshwar Simhastha Kumbh Mela
(2027) and everything that feeds into it: civic works, Godavari, metro/roads,
land acquisition, akharas, sadhugram, water reservation, permissions, etc.

Output schema is aligned with your existing pudhari CSV, plus a `body` column:
    headline, url, published, author, subheadline, story_id, content_id,
    source, body, matched_keywords, is_kumbh_related

DISCOVERY MODES (mix and match, all results are merged + deduped):
  archive : walk TOI's day-by-day archive index over a date range   <- highest recall
  rss     : poll TOI RSS feeds (only catches recent articles)
  gnews   : Google News RSS restricted to site:timesofindia.indiatimes.com
  urls    : read a plain text file of URLs you already have

USAGE
  pip install requests beautifulsoup4 lxml trafilatura pandas

  # Big historical sweep (this is the one you want)
  python toi_kumbh_scraper.py --mode archive --start 2024-01-01 --end 2026-08-15

  # Quick top-up of recent stuff
  python toi_kumbh_scraper.py --mode rss --mode gnews

  # Resume is automatic — state lives in toi_state.sqlite
"""

import argparse
import csv
import hashlib
import json
import os
import random
import re
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse, quote_plus

import requests
from bs4 import BeautifulSoup

try:
    import trafilatura
    HAS_TRAFILATURA = True
except ImportError:
    HAS_TRAFILATURA = False

# --------------------------------------------------------------------------- #
# CONFIG
# --------------------------------------------------------------------------- #

BASE = "https://timesofindia.indiatimes.com"

# Superseded by toi_kumbh_scraper_v2.py -- kept because its /archivelist/ notes
# are the record of why that seam was abandoned. Paths still resolve through
# paths.py so that running it by mistake cannot scatter files into the cwd.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from paths import RAW, STATE  # noqa: E402

DB_PATH = STATE / "toi_state.sqlite"
OUT_CSV = RAW / "toi_kumbh.csv"

# TOI archive uses an Excel-style day serial: days since 1899-12-30
ARCHIVE_EPOCH = date(1899, 12, 30)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9,mr;q=0.8",
    "Connection": "keep-alive",
}

# Known TOI RSS feeds. The Nashik city feed id can change; the script also
# auto-discovers feeds from /rss.cms so a stale id is not fatal.
RSS_FEEDS = [
    f"{BASE}/rssfeeds/-2128932452.cms",   # India
    f"{BASE}/rssfeeds/2647163.cms",       # Maharashtra / cities
    f"{BASE}/rssfeedstopstories.cms",
]

GNEWS_QUERIES = [
    "nashik kumbh mela site:timesofindia.indiatimes.com",
    "simhastha nashik site:timesofindia.indiatimes.com",
    "trimbakeshwar kumbh site:timesofindia.indiatimes.com",
    "nashik godavari kumbh site:timesofindia.indiatimes.com",
    "sadhugram nashik site:timesofindia.indiatimes.com",
    "kumbh mela 2027 nashik site:timesofindia.indiatimes.com",
]

# --- relevance ------------------------------------------------------------- #
# Tier 1: article is about the Kumbh, full stop.
CORE_KW = [
    "kumbh", "kumbha", "simhastha", "sinhastha", "singhastha",
    "shahi snan", "royal bath", "amrit snan", "akhara", "akhada",
    "sadhugram", "sadhu gram", "peshwai", "dhwajarohan", "sadhus",
    "कुंभ", "सिंहस्थ", "साधुग्राम", "शाहीस्नान", "पर्वणी", "आखाडा",
]

# Tier 2: Nashik context words. On their own they mean nothing, but combined
# with a Tier-3 infra/impact word they usually mean "Kumbh preparation news".
GEO_KW = [
    "nashik", "nasik", "trimbakeshwar", "tryambakeshwar", "godavari",
    "ramkund", "panchavati", "tapovan", "saptashrungi", "igatpuri",
    "नाशिक", "त्र्यंबकेश्वर", "गोदावरी", "रामकुंड", "पंचवटी",
]

# Tier 3: things that affect / are driven by the Kumbh.
IMPACT_KW = [
    "land acquisition", "ring road", "riverfront", "sewage", "stp",
    "water reservation", "dam", "gangapur", "darna", "water release",
    "crowd management", "pilgrim", "devotee", "footfall", "parking",
    "metro neo", "neo metro", "flyover", "bridge", "road widening",
    "nmc", "nashik municipal", "nmrda", "district collector", "guardian minister",
    "encroachment", "sanitation", "toilets", "tent city", "smart city",
    "police bandobast", "bandobast", "security plan", "traffic plan",
    "airport", "railway", "bus", "msrtc", "st mahamandal",
    "cabinet approval", "funds sanctioned", "crore", "tender", "dpr",
    "master plan", "development plan", "eviction", "rehabilitation",
    "godavari pollution", "river cleaning", "ghat", "kund",
]

MIN_BODY_CHARS = 250          # below this, treat extraction as failed
DELAY_RANGE = (1.2, 2.8)      # polite pause between requests, seconds
MAX_RETRIES = 3
TIMEOUT = 25


# --------------------------------------------------------------------------- #
# STATE (resume support)
# --------------------------------------------------------------------------- #

def init_db(path=DB_PATH):
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE IF NOT EXISTS seen_urls (
        url TEXT PRIMARY KEY, status TEXT, ts REAL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS articles (
        url TEXT PRIMARY KEY, payload TEXT)""")
    con.execute("""CREATE TABLE IF NOT EXISTS done_days (
        day TEXT PRIMARY KEY)""")
    con.commit()
    return con


def mark(con, url, status):
    con.execute("INSERT OR REPLACE INTO seen_urls VALUES (?,?,?)",
                (url, status, time.time()))
    con.commit()


def already_seen(con, url):
    r = con.execute("SELECT 1 FROM seen_urls WHERE url=?", (url,)).fetchone()
    return r is not None


def save_article(con, rec):
    con.execute("INSERT OR REPLACE INTO articles VALUES (?,?)",
                (rec["url"], json.dumps(rec, ensure_ascii=False)))
    con.commit()


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

SESSION = requests.Session()
SESSION.headers.update(HEADERS)


def get(url, retries=MAX_RETRIES):
    """GET with backoff. Returns response text or None."""
    for attempt in range(retries):
        try:
            r = SESSION.get(url, timeout=TIMEOUT)
            if r.status_code == 200:
                if "charset" not in r.headers.get("content-type", "").lower():
                    r.encoding = r.apparent_encoding or "utf-8"
                return r.text
            if r.status_code in (404, 410):
                return None
            if r.status_code in (403, 429, 503):
                wait = (attempt + 1) * 8 + random.random() * 5
                print(f"    [{r.status_code}] backing off {wait:.0f}s ...", flush=True)
                time.sleep(wait)
                continue
        except requests.RequestException as e:
            print(f"    net error ({e.__class__.__name__}), retry {attempt+1}", flush=True)
            time.sleep((attempt + 1) * 4)
    return None


def nap():
    time.sleep(random.uniform(*DELAY_RANGE))


# --------------------------------------------------------------------------- #
# RELEVANCE FILTER
# --------------------------------------------------------------------------- #

def _hits(text, kws):
    t = text.lower()
    return [k for k in kws if k.lower() in t]


def classify(text):
    """
    Returns (is_relevant: bool, is_kumbh_related: int, matched: list[str])

    is_kumbh_related == 1  -> explicitly about the Kumbh
    is_kumbh_related == 2  -> Nashik infra/impact story likely tied to the Kumbh
    """
    core = _hits(text, CORE_KW)
    if core:
        return True, 1, core
    geo = _hits(text, GEO_KW)
    imp = _hits(text, IMPACT_KW)
    if geo and imp:
        return True, 2, geo + imp
    return False, 0, []


# --------------------------------------------------------------------------- #
# DISCOVERY
# --------------------------------------------------------------------------- #

ARTICLE_RE = re.compile(r"/articleshow/(\d+)\.cms")


def normalize(url):
    if url.startswith("//"):
        url = "https:" + url
    url = urljoin(BASE, url)
    url = url.split("?")[0].split("#")[0]
    return url


def is_article(url):
    return bool(ARTICLE_RE.search(url)) and "timesofindia.indiatimes.com" in url


def discover_archive(con, start, end):
    """Walk TOI's day archive between two dates, yield candidate article URLs."""
    day = start
    while day <= end:
        key = day.isoformat()
        if con.execute("SELECT 1 FROM done_days WHERE day=?", (key,)).fetchone():
            day += timedelta(days=1)
            continue

        serial = (day - ARCHIVE_EPOCH).days
        url = (f"{BASE}/{day.year}/{day.month}/{day.day}/archivelist/"
               f"year-{day.year},month-{day.month},starttime-{serial}.cms")
        print(f"[archive] {key}", flush=True)
        html = get(url)
        nap()
        if not html:
            print(f"    no archive page for {key}", flush=True)
            day += timedelta(days=1)
            continue

        soup = BeautifulSoup(html, "lxml")
        found = 0
        for a in soup.find_all("a", href=True):
            href = normalize(a["href"])
            if not is_article(href):
                continue
            anchor_text = a.get_text(" ", strip=True)
            # cheap pre-filter on headline + url so we don't fetch 400 pages/day
            ok, _, _ = classify(f"{anchor_text} {href}")
            if ok:
                found += 1
                yield href, anchor_text
        print(f"    {found} candidate(s)", flush=True)
        con.execute("INSERT OR REPLACE INTO done_days VALUES (?)", (key,))
        con.commit()
        day += timedelta(days=1)


def discover_rss():
    feeds = list(RSS_FEEDS)
    # try to auto-discover more feeds from the RSS index page
    idx = get(f"{BASE}/rss.cms")
    if idx:
        for m in re.finditer(r'href="([^"]*rssfeed[^"]*\.cms)"', idx):
            feeds.append(normalize(m.group(1)))
    feeds = list(dict.fromkeys(feeds))
    print(f"[rss] {len(feeds)} feed(s)", flush=True)

    for f in feeds:
        xml = get(f)
        nap()
        if not xml:
            continue
        soup = BeautifulSoup(xml, "xml")
        for item in soup.find_all("item"):
            link = item.link.get_text(strip=True) if item.link else ""
            title = item.title.get_text(strip=True) if item.title else ""
            link = normalize(link)
            if is_article(link):
                ok, _, _ = classify(f"{title} {link}")
                if ok:
                    yield link, title


def discover_gnews():
    for q in GNEWS_QUERIES:
        url = (f"https://news.google.com/rss/search?q={quote_plus(q)}"
               f"&hl=en-IN&gl=IN&ceid=IN:en")
        print(f"[gnews] {q}", flush=True)
        xml = get(url)
        nap()
        if not xml:
            continue
        soup = BeautifulSoup(xml, "xml")
        for item in soup.find_all("item"):
            title = item.title.get_text(strip=True) if item.title else ""
            # the real TOI url is usually embedded in the description HTML
            desc = item.description.get_text() if item.description else ""
            cand = re.findall(r'https?://timesofindia\.indiatimes\.com/[^\s"\'<>]+', desc)
            link = item.link.get_text(strip=True) if item.link else ""
            if "timesofindia" in link:
                cand.append(link)
            for c in cand:
                c = normalize(c)
                if is_article(c):
                    yield c, title
                    break


def discover_urlfile(path):
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            u = line.strip()
            if u and not u.startswith("#"):
                u = normalize(u)
                if is_article(u):
                    yield u, ""


# --------------------------------------------------------------------------- #
# ARTICLE PARSING
# --------------------------------------------------------------------------- #

def parse_jsonld(soup):
    """Pull NewsArticle metadata out of ld+json blocks."""
    out = {}
    for tag in soup.find_all("script", type="application/ld+json"):
        raw = tag.string or tag.get_text()
        if not raw:
            continue
        try:
            data = json.loads(raw.strip())
        except json.JSONDecodeError:
            continue
        blocks = data if isinstance(data, list) else [data]
        for b in blocks:
            if not isinstance(b, dict):
                continue
            if b.get("@type") in ("NewsArticle", "Article", "ReportageNewsArticle"):
                out.setdefault("headline", b.get("headline"))
                out.setdefault("published", b.get("datePublished"))
                out.setdefault("modified", b.get("dateModified"))
                out.setdefault("subheadline", b.get("description"))
                body = b.get("articleBody")
                if body and len(body) > MIN_BODY_CHARS:
                    out.setdefault("body", body)
                auth = b.get("author")
                if isinstance(auth, dict):
                    out.setdefault("author", auth.get("name"))
                elif isinstance(auth, list) and auth:
                    names = [a.get("name") if isinstance(a, dict) else str(a) for a in auth]
                    out.setdefault("author", ", ".join(n for n in names if n))
                elif isinstance(auth, str):
                    out.setdefault("author", auth)
    return {k: v for k, v in out.items() if v}


def parse_meta(soup):
    out = {}
    def m(prop, attr="property"):
        t = soup.find("meta", {attr: prop})
        return t.get("content") if t and t.get("content") else None

    out["headline"] = m("og:title") or (soup.title.get_text(strip=True) if soup.title else None)
    out["subheadline"] = m("og:description") or m("description", "name")
    out["published"] = m("article:published_time") or m("published-date", "name")
    out["author"] = m("article:author") or m("author", "name")
    return {k: v for k, v in out.items() if v}


BODY_SELECTORS = [
    "div._s30J",              # TOI main article body (current)
    "div.ga-headlines",
    "arttextxml",
    "div[data-articlebody]",
    "div.Normal",
    "section.article-body",
]


def extract_body(html, url, soup):
    # 1. trafilatura — most robust to layout changes
    if HAS_TRAFILATURA:
        txt = trafilatura.extract(html, url=url, include_comments=False,
                                  include_tables=False, favor_recall=True)
        if txt and len(txt) >= MIN_BODY_CHARS:
            return clean_text(txt)

    # 2. known TOI containers
    for sel in BODY_SELECTORS:
        try:
            node = soup.select_one(sel)
        except Exception:
            node = None
        if node:
            txt = node.get_text("\n", strip=True)
            if len(txt) >= MIN_BODY_CHARS:
                return clean_text(txt)

    # 3. last resort: densest <p> cluster
    paras = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
    paras = [p for p in paras if len(p) > 40]
    if paras:
        txt = "\n".join(paras)
        if len(txt) >= MIN_BODY_CHARS:
            return clean_text(txt)
    return ""


BOILERPLATE = [
    "Download the Times of India News App",
    "Stay updated with the latest",
    "End of Article",
    "FOLLOW US ON SOCIAL MEDIA",
    "Get the app",
    "Trending Stories",
    "About the Author",
]


def clean_text(t):
    for b in BOILERPLATE:
        i = t.find(b)
        if i > MIN_BODY_CHARS:
            t = t[:i]
    t = re.sub(r"\n{3,}", "\n\n", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    return t.strip()


def to_epoch_ms(val):
    """Match the pudhari CSV's epoch-millis `published` column."""
    if not val:
        return ""
    val = str(val).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z",
                "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(val.replace("Z", "+0000"), fmt)
            return int(dt.timestamp() * 1000)
        except ValueError:
            continue
    return ""


def scrape_article(url, fallback_title=""):
    html = get(url)
    if not html:
        return None
    soup = BeautifulSoup(html, "lxml")

    meta = parse_meta(soup)
    ld = parse_jsonld(soup)
    rec = {**meta, **ld}          # ld+json wins where present

    body = ld.get("body") or extract_body(html, url, soup)
    headline = (rec.get("headline") or fallback_title or "").strip()
    subhead = (rec.get("subheadline") or "").strip()

    ok, tier, matched = classify(f"{headline} {subhead} {body[:4000]} {url}")
    if not ok:
        return {"_skip": True, "url": url}

    m = ARTICLE_RE.search(url)
    story_id = m.group(1) if m else hashlib.md5(url.encode()).hexdigest()[:12]

    return {
        "headline": headline,
        "url": url,
        "published": to_epoch_ms(rec.get("published")),
        "published_iso": rec.get("published", ""),
        "author": (rec.get("author") or "").strip(),
        "subheadline": subhead,
        "story_id": story_id,
        "content_id": story_id,
        "source": "timesofindia",
        "body": body,
        "body_chars": len(body),
        "matched_keywords": "|".join(sorted(set(matched))[:12]),
        "is_kumbh_related": tier,
    }


# --------------------------------------------------------------------------- #
# OUTPUT
# --------------------------------------------------------------------------- #

FIELDS = ["headline", "url", "published", "published_iso", "author", "subheadline",
          "story_id", "content_id", "source", "body", "body_chars",
          "matched_keywords", "is_kumbh_related"]


def dump_csv(con, path=OUT_CSV):
    rows = [json.loads(r[0]) for r in con.execute("SELECT payload FROM articles")]
    rows.sort(key=lambda r: r.get("published") or 0, reverse=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    print(f"\n>> wrote {len(rows)} articles -> {path}", flush=True)
    return len(rows)


# --------------------------------------------------------------------------- #
# MAIN
# --------------------------------------------------------------------------- #

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", action="append",
                    choices=["archive", "rss", "gnews", "urls"],
                    help="repeatable; default: archive")
    ap.add_argument("--start", default="2024-01-01")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--urlfile", default="urls.txt")
    ap.add_argument("--out", default=OUT_CSV)
    ap.add_argument("--limit", type=int, default=0, help="stop after N new articles")
    args = ap.parse_args()
    modes = args.mode or ["archive"]

    con = init_db()
    if not HAS_TRAFILATURA:
        print("! trafilatura not installed - body extraction will be weaker.")
        print("  pip install trafilatura\n")

    candidates = []
    if "archive" in modes:
        s = datetime.strptime(args.start, "%Y-%m-%d").date()
        e = datetime.strptime(args.end, "%Y-%m-%d").date()
        candidates.append(discover_archive(con, s, e))
    if "rss" in modes:
        candidates.append(discover_rss())
    if "gnews" in modes:
        candidates.append(discover_gnews())
    if "urls" in modes and os.path.exists(args.urlfile):
        candidates.append(discover_urlfile(args.urlfile))

    new = kept = 0
    try:
        for gen in candidates:
            for url, title in gen:
                if already_seen(con, url):
                    continue
                new += 1
                rec = scrape_article(url, title)
                nap()
                if rec is None:
                    mark(con, url, "fetch_failed")
                    print(f"  x fail  {url}", flush=True)
                elif rec.get("_skip"):
                    mark(con, url, "irrelevant")
                else:
                    save_article(con, rec)
                    mark(con, url, "ok")
                    kept += 1
                    print(f"  + [{rec['is_kumbh_related']}] {rec['body_chars']:>5}ch  "
                          f"{rec['headline'][:80]}", flush=True)
                if args.limit and kept >= args.limit:
                    raise KeyboardInterrupt
    except KeyboardInterrupt:
        print("\n-- stopping, flushing what we have (rerun to resume) --")

    dump_csv(con, args.out)
    print(f"   examined {new} new urls this run, kept {kept}")


if __name__ == "__main__":
    main()
