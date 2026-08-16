#!/usr/bin/env python3
"""
toi_kumbh_scraper_v2.py
-----------------------
Scrape Times of India coverage of the Nashik-Trimbakeshwar Simhastha Kumbh Mela
(2027) plus the civic/infra news that feeds into it.

WHY V2: TOI's /archivelist/ endpoint is dead. It ignores the starttime serial
and returns the same boilerplate shell (121 stale links, 2013-era film pages)
for every date. Probe confirmed day-page and month-page are byte-identical.
Discovery is now rebuilt on three live seams:

  topics  : /topic/... and /city/nashik listing pages, auto-paginated
  gnews   : Google News RSS with after:/before: date windows  <- deep history
  urls    : a plain text file of URLs you already have

Output: data/raw/toi_kumbh.csv, schema aligned to the pudhari CSV plus `body`.
State:  data/state/toi_state.sqlite (resume-safe, Ctrl-C any time)

  pip install requests beautifulsoup4 lxml trafilatura pandas

  # full run
  python scrapers/toi_kumbh_scraper_v2.py --mode topics --mode gnews --start 2023-01-01

  # smoke test first
  python scrapers/toi_kumbh_scraper_v2.py --mode topics --limit 15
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
import warnings
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, quote_plus

import requests
from bs4 import BeautifulSoup

try:
    from bs4 import XMLParsedAsHTMLWarning
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
except ImportError:
    pass

try:
    import trafilatura
    HAS_TRAFILATURA = True
except ImportError:
    HAS_TRAFILATURA = False

BASE = "https://timesofindia.indiatimes.com"
# DB_PATH / OUT_CSV are set below, once paths.py can be imported.

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9,mr;q=0.8",
}

# --- seeds: confirmed live by probe, plus plausible siblings (404s are skipped)
SEED_PAGES = [
    f"{BASE}/topic/nashik-kumbh-mela",          # 63 links, all on-target
    f"{BASE}/city/nashik",                      # 209 links
    f"{BASE}/topic/kumbh-mela",
    f"{BASE}/topic/simhastha",
    f"{BASE}/topic/simhastha-kumbh-mela",
    f"{BASE}/topic/nashik-kumbh-mela-2027",
    f"{BASE}/topic/trimbakeshwar",
    f"{BASE}/topic/godavari-river",
    f"{BASE}/topic/nashik-municipal-corporation",
    f"{BASE}/topic/sadhugram",
    f"{BASE}/topic/nashik",
]

# TOI has used several pagination schemes. We try each on page 2 and keep
# whichever actually returns links we haven't already seen.
PAGE_PATTERNS = ["{seed}/{n}", "{seed}?curpg={n}", "{seed}/news/{n}"]
MAX_PAGES = 40

GNEWS_TERMS = [
    "nashik kumbh mela", "simhastha nashik", "trimbakeshwar kumbh",
    "nashik godavari ghat", "sadhugram nashik", "kumbh mela 2027 nashik",
    "nashik municipal corporation kumbh", "nashik kumbh land acquisition",
    "nashik kumbh road", "nashik kumbh water",
]

# Relevance vocabulary and classify() live in kumbh_terms so that every scraper
# labels `is_kumbh_related` on the same rule. They used to be defined here, and
# the three copies had drifted far enough that this scraper dropped
# "नाशिक महापालिका घाट गर्दी अतिक्रमण आराखडा कोटी" while the other two kept it.
#
# The root goes on sys.path first: this file sits in scrapers/, so kumbh_terms
# is no longer a sibling and the bare import would only work when launched from
# the project root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kumbh_terms import CORE_KW, GEO_KW, IMPACT_KW, classify, hits  # noqa: E402,F401
from paths import RAW, STATE  # noqa: E402

DB_PATH = STATE / "toi_state.sqlite"
OUT_CSV = RAW / "toi_kumbh.csv"

MIN_BODY_CHARS = 250
DELAY_RANGE = (1.2, 2.6)
TIMEOUT = 25
ART = re.compile(r"/articleshow/(\d+)\.cms")

SESSION = requests.Session()
SESSION.headers.update(HEADERS)


# --------------------------------------------------------------------------- #
def init_db(path=DB_PATH):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE IF NOT EXISTS seen_urls (url TEXT PRIMARY KEY, status TEXT, ts REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS articles (url TEXT PRIMARY KEY, payload TEXT)")
    con.commit()
    return con


def mark(con, url, status):
    con.execute("INSERT OR REPLACE INTO seen_urls VALUES (?,?,?)", (url, status, time.time()))
    con.commit()


def already_seen(con, url):
    return con.execute("SELECT 1 FROM seen_urls WHERE url=?", (url,)).fetchone() is not None


def save_article(con, rec):
    con.execute("INSERT OR REPLACE INTO articles VALUES (?,?)",
                (rec["url"], json.dumps(rec, ensure_ascii=False)))
    con.commit()


def _fix_encoding(r):
    """Decode as UTF-8 when the header does not credibly say otherwise.

    TOI's *article* pages send bare `content-type: text/html` with no charset,
    and RFC 2616 makes requests fall back to ISO-8859-1 for text/* -- so a body
    whose bytes are UTF-8 gets decoded as latin-1 and every ° becomes Â°. The
    listing pages do declare charset=utf-8, which is why this went unnoticed.

    v1 had a guard here and v2 dropped it; that regression put mojibake into
    1,070 of 1,567 TOI rows. This version also overrides a *declared*
    latin-1/ascii, which is nearly always a CMS default rather than a fact.
    """
    declared = "charset" in (r.headers.get("content-type") or "").lower()
    unreliable = (r.encoding or "").lower() in ("iso-8859-1", "latin-1", "ascii", "")
    if not declared or unreliable:
        r.encoding = r.apparent_encoding or "utf-8"
    return r


def get(url, retries=3, allow_redirects=True):
    for attempt in range(retries):
        try:
            r = SESSION.get(url, timeout=TIMEOUT, allow_redirects=allow_redirects)
            if r.status_code == 200:
                return _fix_encoding(r)
            if r.status_code in (404, 410):
                return None
            if r.status_code in (403, 429, 503):
                w = (attempt + 1) * 8 + random.random() * 5
                print(f"    [{r.status_code}] backoff {w:.0f}s", flush=True)
                time.sleep(w)
                continue
        except requests.RequestException as e:
            print(f"    net {e.__class__.__name__}, retry {attempt+1}", flush=True)
            time.sleep((attempt + 1) * 4)
    return None


def nap():
    time.sleep(random.uniform(*DELAY_RANGE))


def normalize(u):
    if u.startswith("//"):
        u = "https:" + u
    return urljoin(BASE, u).split("?")[0].split("#")[0]


def is_article(u):
    return bool(ART.search(u)) and "timesofindia.indiatimes.com" in u


_hits = hits          # retained: older call sites in this file use the private name


def links_on(html):
    """Return {url: anchor_text} for every article link on a listing page."""
    soup = BeautifulSoup(html, "lxml")
    out = {}
    for a in soup.find_all("a", href=True):
        u = normalize(a["href"])
        if is_article(u):
            out.setdefault(u, a.get_text(" ", strip=True))
    return out


# --------------------------------------------------------------------------- #
# DISCOVERY
# --------------------------------------------------------------------------- #

def discover_topics(loose=False):
    """Walk each seed listing page, auto-detecting its pagination scheme."""
    for seed in SEED_PAGES:
        r = get(seed)
        nap()
        if not r:
            print(f"[topic] {seed}  -- 404/skip", flush=True)
            continue
        page1 = links_on(r.text)
        print(f"[topic] {seed}\n    page 1: {len(page1)} article links", flush=True)
        seen = set(page1)
        for u, t in page1.items():
            yield u, t

        # probe pagination patterns on page 2
        pattern = None
        for pat in PAGE_PATTERNS:
            test = pat.format(seed=seed, n=2)
            rr = get(test)
            nap()
            if not rr:
                continue
            got = links_on(rr.text)
            fresh = set(got) - seen
            if len(fresh) >= 3:
                pattern = pat
                print(f"    pagination via {pat!r} (+{len(fresh)} new)", flush=True)
                seen |= set(got)
                for u in fresh:
                    yield u, got[u]
                break
        if not pattern:
            print("    no working pagination, single page only", flush=True)
            continue

        for n in range(3, MAX_PAGES + 1):
            rr = get(pattern.format(seed=seed, n=n))
            nap()
            if not rr:
                break
            got = links_on(rr.text)
            fresh = set(got) - seen
            if not fresh:
                print(f"    page {n}: exhausted", flush=True)
                break
            print(f"    page {n}: +{len(fresh)}", flush=True)
            seen |= set(got)
            for u in fresh:
                yield u, got[u]


def month_windows(start, end):
    cur = start.replace(day=1)
    while cur <= end:
        nxt = (cur.replace(day=28) + timedelta(days=8)).replace(day=1)
        yield cur, min(nxt - timedelta(days=1), end)
        cur = nxt


def resolve_gnews(link, desc):
    """Google News links are redirects. Try description first, then follow."""
    m = re.findall(r'https?://timesofindia\.indiatimes\.com/[^\s"\'<>]+', desc or "")
    for c in m:
        c = normalize(c)
        if is_article(c):
            return c
    if "news.google.com" in link:
        r = get(link)
        nap()
        if r and is_article(normalize(r.url)):
            return normalize(r.url)
        return None
    return normalize(link) if is_article(normalize(link)) else None


def discover_gnews(start, end):
    """Date-windowed Google News RSS. after:/before: unlocks deep history."""
    for a, b in month_windows(start, end):
        for term in GNEWS_TERMS:
            q = (f"{term} site:timesofindia.indiatimes.com "
                 f"after:{a.isoformat()} before:{b.isoformat()}")
            url = (f"https://news.google.com/rss/search?q={quote_plus(q)}"
                   f"&hl=en-IN&gl=IN&ceid=IN:en")
            r = get(url)
            nap()
            if not r:
                continue
            soup = BeautifulSoup(r.text, "xml")
            items = soup.find_all("item")
            if not items:
                continue
            print(f"[gnews] {a:%Y-%m} {term[:28]:28s} {len(items)} item(s)", flush=True)
            for it in items:
                title = it.title.get_text(strip=True) if it.title else ""
                link = it.link.get_text(strip=True) if it.link else ""
                desc = it.description.get_text() if it.description else ""
                real = resolve_gnews(link, desc)
                if real:
                    yield real, title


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
    out = {}
    for tag in soup.find_all("script", type="application/ld+json"):
        raw = tag.string or tag.get_text()
        if not raw:
            continue
        try:
            data = json.loads(raw.strip())
        except json.JSONDecodeError:
            continue
        for b in (data if isinstance(data, list) else [data]):
            if not isinstance(b, dict):
                continue
            if b.get("@type") in ("NewsArticle", "Article", "ReportageNewsArticle"):
                out.setdefault("headline", b.get("headline"))
                out.setdefault("published", b.get("datePublished"))
                out.setdefault("subheadline", b.get("description"))
                body = b.get("articleBody")
                if body and len(body) > MIN_BODY_CHARS:
                    out.setdefault("body", body)
                au = b.get("author")
                if isinstance(au, dict):
                    out.setdefault("author", au.get("name"))
                elif isinstance(au, list) and au:
                    ns = [x.get("name") if isinstance(x, dict) else str(x) for x in au]
                    out.setdefault("author", ", ".join(n for n in ns if n))
                elif isinstance(au, str):
                    out.setdefault("author", au)
    return {k: v for k, v in out.items() if v}


def parse_meta(soup):
    def m(p, attr="property"):
        t = soup.find("meta", {attr: p})
        return t.get("content") if t and t.get("content") else None
    out = {
        "headline": m("og:title") or (soup.title.get_text(strip=True) if soup.title else None),
        "subheadline": m("og:description") or m("description", "name"),
        "published": m("article:published_time") or m("published-date", "name"),
        "author": m("article:author") or m("author", "name"),
    }
    return {k: v for k, v in out.items() if v}


BODY_SELECTORS = ["div._s30J", "div.ga-headlines", "arttextxml",
                  "div[data-articlebody]", "div.Normal", "section.article-body"]
BOILERPLATE = ["Download the Times of India News App", "Stay updated with the latest",
               "End of Article", "FOLLOW US ON SOCIAL MEDIA", "Trending Stories",
               "About the Author", "Get the app"]


def clean_text(t):
    for b in BOILERPLATE:
        i = t.find(b)
        if i > MIN_BODY_CHARS:
            t = t[:i]
    return re.sub(r"[ \t]{2,}", " ", re.sub(r"\n{3,}", "\n\n", t)).strip()


def extract_body(html, url, soup):
    if HAS_TRAFILATURA:
        txt = trafilatura.extract(html, url=url, include_comments=False,
                                  include_tables=False, favor_recall=True)
        if txt and len(txt) >= MIN_BODY_CHARS:
            return clean_text(txt)
    for sel in BODY_SELECTORS:
        try:
            node = soup.select_one(sel)
        except Exception:
            node = None
        if node:
            t = node.get_text("\n", strip=True)
            if len(t) >= MIN_BODY_CHARS:
                return clean_text(t)
    paras = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
    paras = [p for p in paras if len(p) > 40]
    if paras:
        t = "\n".join(paras)
        if len(t) >= MIN_BODY_CHARS:
            return clean_text(t)
    return ""


def to_epoch_ms(val):
    if not val:
        return ""
    v = str(val).strip().replace("Z", "+0000")
    for f in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z",
              "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(v, f).timestamp() * 1000)
        except ValueError:
            continue
    return ""


def scrape_article(url, fallback_title=""):
    r = get(url)
    if not r:
        return None
    html = r.text
    soup = BeautifulSoup(html, "lxml")
    rec = {**parse_meta(soup), **parse_jsonld(soup)}
    body = rec.get("body") or extract_body(html, url, soup)
    headline = (rec.get("headline") or fallback_title or "").strip()
    subhead = (rec.get("subheadline") or "").strip()

    ok, tier, matched = classify(f"{headline} {subhead} {body[:4000]} {url}",
                                 headline=headline)
    if not ok:
        return {"_skip": True, "url": url}

    m = ART.search(url)
    sid = m.group(1) if m else hashlib.md5(url.encode()).hexdigest()[:12]
    return {
        "headline": headline, "url": url,
        "published": to_epoch_ms(rec.get("published")),
        "published_iso": rec.get("published", ""),
        "author": (rec.get("author") or "").strip(),
        "subheadline": subhead, "story_id": sid, "content_id": sid,
        "source": "timesofindia", "body": body, "body_chars": len(body),
        "matched_keywords": "|".join(sorted(set(matched))[:12]),
        "is_kumbh_related": tier,
    }


FIELDS = ["headline", "url", "published", "published_iso", "author", "subheadline",
          "story_id", "content_id", "source", "body", "body_chars",
          "matched_keywords", "is_kumbh_related"]


def dump_csv(con, path=OUT_CSV):
    rows = [json.loads(r[0]) for r in con.execute("SELECT payload FROM articles")]
    rows.sort(key=lambda r: r.get("published") or 0, reverse=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"\n>> {len(rows)} articles -> {path}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", action="append", choices=["topics", "gnews", "urls"])
    ap.add_argument("--start", default="2023-01-01")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--urlfile", default="urls.txt")
    ap.add_argument("--out", default=OUT_CSV)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    modes = a.mode or ["topics"]

    con = init_db()
    if not HAS_TRAFILATURA:
        print("! trafilatura missing -> weaker body extraction. pip install trafilatura\n")

    gens = []
    if "topics" in modes:
        gens.append(discover_topics())
    if "gnews" in modes:
        s = datetime.strptime(a.start, "%Y-%m-%d").date()
        e = datetime.strptime(a.end, "%Y-%m-%d").date()
        gens.append(discover_gnews(s, e))
    if "urls" in modes and os.path.exists(a.urlfile):
        gens.append(discover_urlfile(a.urlfile))

    seen_run, kept = 0, 0
    try:
        for gen in gens:
            for url, title in gen:
                if already_seen(con, url):
                    continue
                seen_run += 1
                rec = scrape_article(url, title)
                nap()
                if rec is None:
                    mark(con, url, "fetch_failed")
                elif rec.get("_skip"):
                    mark(con, url, "irrelevant")
                else:
                    save_article(con, rec)
                    mark(con, url, "ok")
                    kept += 1
                    print(f"  + [{rec['is_kumbh_related']}] {rec['body_chars']:>5}ch  "
                          f"{rec['headline'][:75]}", flush=True)
                if a.limit and kept >= a.limit:
                    raise KeyboardInterrupt
    except KeyboardInterrupt:
        print("\n-- stopped, flushing (rerun to resume) --")

    dump_csv(con, a.out)
    print(f"   examined {seen_run} new urls, kept {kept}")


if __name__ == "__main__":
    main()