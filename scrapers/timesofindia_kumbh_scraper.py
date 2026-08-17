#!/usr/bin/env python3
"""
timesofindia_kumbh_scraper.py
-----------------------------
Scrape Times of India (English, https://timesofindia.indiatimes.com) coverage of
the Nashik-Trimbakeshwar Simhastha Kumbh Mela 2027, plus the civic/infra news
feeding into it.

WHY THIS EXISTS ALONGSIDE toi_kumbh_scraper_v2.py: that file was inherited from
outside this project and its discovery rests on two seams that this one replaces.
Written from a fresh probe of the site (2026-08-16); every claim below was
measured, not assumed.

DISCOVERY -- four seams, in order of yield

  sitemap   THE deep seam, and the default. robots.txt advertises static
            per-category sitemap indexes:

                /staticsitemap/toi/category/city/sitemap-index.xml    582 shards
                /staticsitemap/toi/category/india/sitemap-index.xml   309 shards

            Both reach back to 2000. City shards run ~3/month and carry 10,000
            <url> entries each; india ~1/month. Every entry has a <lastmod> and
            the city sits in the URL path (/city/nashik/<slug>/articleshow/<id>
            .cms), so a run filters by place AND by date before fetching a single
            article page. Measured: 2026-July-1 held 90 /city/nashik/ URLs out of
            10,000; 2015-August-1 held 162.

            This is what makes the 2015 Simhastha reachable -- the previous
            Nashik mela, and the single most useful precedent in the corpus.
            (/staticsitemap/toi/category/news/ is advertised but 403s.)

  topics    /topic/<slug>, paginated as /topic/<slug>/news/<n>. See trap 2:
            most plausible slugs are not real.

  sections  /city/nashik, paginated as /city/nashik/<n>. 200 article links on
            page 1, 180 more on page 2.

  urls      a plain text file of URLs you already have.

WHAT WAS DROPPED, AND WHY

  gnews     v2 discovers through date-windowed Google News RSS. Google now
            serves opaque /rss/articles/CBMi... links; the real URL is in
            neither the description nor the interstitial, so resolution costs a
            fetch per item and usually fails. The sitemap seam covers the same
            history exhaustively, over first-party URLs, at no resolution cost.

  archive   /archivelist/ is dead -- it ignores the starttime serial and returns
            the same 2013-era shell for every date. v2 says so too; confirmed
            still true.

BODY TEXT comes from JSON-LD `articleBody`, with `div[data-articlebody]` as the
fallback. Unlike Pudhari and esakal, TOI's articleBody is not padded with an
app-download pitch, and it is *cleaner* than the DOM, which prepends the lead
image caption ("Entrance gate of the Anjaneri temple Nashik: The ASI has...").

VERIFIED 2026-08-16 against live articles from 2015 and 2026: titles, dates,
authors, body length, and the tier assigned.

Output: data/raw/kumbh_timesofindia_raw.csv, the same 13-column schema as the
        others.
State:  data/state/timesofindia_state.sqlite (resume-safe, Ctrl-C any time),
        read by pipeline/build_corpus.py.

    # targeted: only URLs whose slug already names the event. Hours, not days.
    python scrapers/timesofindia_kumbh_scraper.py --mode sitemap --slug-only \
        --start 2014-01-01

    # full archive sweep, every Nashik city-desk story in the window
    python scrapers/timesofindia_kumbh_scraper.py --mode sitemap --start 2014-01-01

    # smoke test first
    python scrapers/timesofindia_kumbh_scraper.py --mode sitemap --limit 15

FIVE TRAPS, each of which looks like success:

1. ARTICLE PAGES DECLARE NO CHARSET. `content-type: text/html`, no charset, so
   RFC 2616 makes requests fall back to ISO-8859-1 and every UTF-8 byte pair is
   mangled -- "40Â°C". Listing pages *do* declare utf-8, which is why a run
   looks fine right up until you read the bodies. Confirmed still true on both a
   2015 and a 2026 article. This is not hypothetical: it put mojibake into 1,070
   of the 1,567 TOI rows already in the corpus.

2. AN UNKNOWN TOPIC SLUG RETURNS 200 WITH A FULL PAGE, and echoes the slug back
   into both <h1> and <title>. /topic/qqq-fake-123 renders "Qqq Fake 123: Latest
   News, Videos and Photos of Qqq...". So the page cannot be asked whether it is
   real -- it always says yes. What it actually serves is the site-wide trending
   rail. Measured overlap with a known-fake probe:

       nashik-municipal-corporation  27%   real
       nashik / nashik-kumbh-mela    56%   real
       kumbh-mela                    59%   real
       simhastha                     68%   FALLBACK
       trimbakeshwar                 68%   FALLBACK
       sadhugram                     68%   FALLBACK
       simhastha-kumbh-mela          68%   FALLBACK
       nashik-kumbh-mela-2027        68%   FALLBACK

   Five of those fakes are seeded in toi_kumbh_scraper_v2.py's SEED_PAGES.
   TOPIC_SLUGS below holds only the five that passed, and detect_fallback()
   re-checks at run time so the list cannot rot silently.

   Do NOT try to discriminate by asking whether the linked URLs contain the
   topic words: the trending rail is *itself* full of Kumbh coverage right now,
   so fake slugs score 21-32% on that test and real ones 16-33%. The signal is
   overlap with the fallback, nothing else.

3. THE SEO RAIL IS INSIDE THE BODY, IN BOTH SOURCES. Every city article ends
   "Also Check: Gold Rate in Nashik | Silver Rate in Nashik | Bank Holidays in
   Nashik | ... Stay updated with the latest Nashik news. Download the TOI App."
   It is in articleBody and in the DOM node alike, and it is ~250 characters of
   pure geo vocabulary -- exactly the words the classifier's geo anchor looks
   for, so it can push an unrelated story into tier 2. v2's BOILERPLATE list
   does not contain these markers, so those rows are in the corpus now.

4. div._s30J IS A HASHED CSS-MODULE NAME. v2 lists it first among its body
   selectors. It matched the 2015 article and not the 2026 one, and it will
   change without notice. div[data-articlebody] matched both.

5. A SITEMAP SHARD IS 2.35 MB AND 10,000 URLs. Fetch the article for every entry
   and a single month costs 10,000 requests. Everything filterable -- city, date,
   slug -- is filtered off the sitemap entry itself, before any article fetch.
   Relatedly: /city/<name>/ paths do not exist before roughly 2010. A shard from
   2003 yields zero, which is a URL-scheme change and not an absence of coverage;
   --start defaults to 2014 for that reason.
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
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

warnings.filterwarnings("ignore")

# The shared vocabulary and the path map live in the project root, one level up.
# Run as a script, not imported as part of a package, so the root goes on
# sys.path explicitly -- same reason as the comment in wp_deep.py.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kumbh_terms import classify  # noqa: E402
from paths import RAW, STATE  # noqa: E402

BASE = "https://timesofindia.indiatimes.com"
# Absolute, so the run writes to the same place whatever directory it is
# launched from.
DB_PATH = STATE / "timesofindia_state.sqlite"
OUT_CSV = RAW / "kumbh_timesofindia_raw.csv"
# Deliberately the same slug the inherited scraper uses. build_corpus.py dedupes
# on url across every state file, so the two collections merge into one
# `timesofindia` source rather than double-counting.
SOURCE = "timesofindia"

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9,mr;q=0.8",
}

TIMEOUT = 30
DELAY = (1.0, 2.0)
SITEMAP_TIMEOUT = 120        # a shard is ~2.35 MB
MIN_BODY_CHARS = 250
MAX_PAGES = 60

# --------------------------------------------------------------------------- #
# SITEMAP SEAM
# --------------------------------------------------------------------------- #

# news/ is advertised in robots.txt but 403s; entertainment, sports, business,
# world and life-style exist and are off-topic. city carries the Nashik desk,
# india the national coverage of the mela.
SITEMAP_INDEXES = [
    f"{BASE}/staticsitemap/toi/category/city/sitemap-index.xml",
    f"{BASE}/staticsitemap/toi/category/india/sitemap-index.xml",
]

# Shard filenames are "<year>-<MonthName>-<part>.xml".
SHARD_RE = re.compile(r"/(\d{4})-([A-Za-z]+)-(\d+)\.xml$")
MONTHS = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"], 1)}

# City desks swept wholesale. Nashik only, and that is a deliberate narrowing:
# the rival-host desks -- /city/allahabad/ (TOI still files Prayagraj under the
# old name), /city/ujjain/, /city/dehradun/ (Haridwar) -- add 108,774 URLs over
# the default window against Nashik's 41,065, and almost all of it is those
# cities' ordinary local news, which classify() labels junk. Their Kumbh
# coverage is reached by the event words in SLUG_HINTS instead, which is what
# `precedent` is supposed to mean.
CITY_PATHS = ["/city/nashik/"]

# Matched against the URL slug alone, so these catch Kumbh coverage filed to any
# desk -- /city/lucknow/, /india/, and so on. English only: TOI URL slugs are
# transliterated even on Marathi-subject stories.
#
# Bare "kumbh" is safe HERE in a way it is not in kumbh_terms.CORE_KW: a
# horoscope lives under /astrology/ or /religion/, and those paths are excluded
# by NON_ARTICLE rather than by trusting the word.
#
# Bare rival-host city names are deliberately NOT here. "prayagraj" alone
# matches 14,420 URLs over the window, essentially all of it Prayagraj municipal
# news; a Kumbh story about the place says so in its slug and is caught by the
# event words above it.
SLUG_HINTS = [
    # names the event
    "kumbh", "simhastha", "sinhastha", "singhastha", "sadhugram", "sadhu-gram",
    "shahi-snan", "amrit-snan", "akhara", "akhada", "peshwai",
    # places the story in the Nashik area
    "nashik", "nasik", "trimbak", "tryambak", "godavari", "ramkund",
    "panchavati", "tapovan",
]

# Sections that carry a story-shaped URL but no reportage. /astrology/ and
# /religion/ are where बारा राशी lives -- excluded by path so that "kumbh" can
# stay in SLUG_HINTS above.
NON_ARTICLE = (
    "/videos/", "/photostories/", "/photo/", "/web-stories/", "/amp_",
    "/astrology/", "/religion/", "/horoscope/", "/etimes/", "/tv/",
    "/entertainment/", "/sports/", "/gadgets-news/", "/life-style/",
)

# --------------------------------------------------------------------------- #
# LISTING SEAMS
# --------------------------------------------------------------------------- #

# Verified live: each shows materially less overlap with the fallback rail than
# a known-fake slug does. Slugs that FAILED are named in trap 2 of the
# docstring -- do not add them back without re-running detect_fallback().
TOPIC_SLUGS = [
    "nashik-municipal-corporation",
    "nashik-kumbh-mela",
    "kumbh-mela",
    "nashik",
    "godavari-river",
]

# Above this share of links in common with a known-fake slug, the page is the
# trending rail. Measured gap: real topped out at 59%, fake bottomed at 68%.
FALLBACK_MAX_OVERLAP = 0.65

SECTION_PATHS = ["/city/nashik"]

# TOI pagination has several forms. "/news/<n>" is the one that returns fresh
# links on a topic page; ",page-<n>" also works but robots.txt disallows "*,page".
TOPIC_PAGE = "{seed}/news/{n}"
SECTION_PAGE = "{seed}/{n}"

ART = re.compile(r"/articleshow/(\d+)\.cms")

S = requests.Session()
S.headers.update(HEADERS)


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

def _fix_encoding(r):
    """Decode as UTF-8 unless the header credibly says otherwise. See trap 1.

    Also overrides a *declared* latin-1/ascii, which on this CMS is a default
    rather than a statement of fact.
    """
    declared = "charset" in (r.headers.get("content-type") or "").lower()
    unreliable = (r.encoding or "").lower() in ("iso-8859-1", "latin-1", "ascii", "")
    if not declared or unreliable:
        r.encoding = r.apparent_encoding or "utf-8"
    return r


def get(url, retries=3, timeout=TIMEOUT):
    for i in range(retries):
        try:
            r = S.get(url, timeout=timeout)
            if r.status_code == 200:
                return _fix_encoding(r)
            if r.status_code in (400, 403, 404, 410):
                return None
            if r.status_code in (429, 503):
                wait = (i + 1) * 8 + random.random() * 4
                print(f"      [{r.status_code}] backoff {wait:.0f}s", flush=True)
                time.sleep(wait)
                continue
        except requests.RequestException:
            time.sleep((i + 1) * 3)
    return None


def nap():
    time.sleep(random.uniform(*DELAY))


# --------------------------------------------------------------------------- #
# STATE
# --------------------------------------------------------------------------- #

def init_db(path=DB_PATH):
    con = sqlite3.connect(path, timeout=30)
    con.execute("PRAGMA busy_timeout=30000")
    con.execute("CREATE TABLE IF NOT EXISTS seen (url TEXT PRIMARY KEY, status TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS articles (url TEXT PRIMARY KEY, payload TEXT)")
    con.commit()
    return con


def already_seen(con, url):
    return con.execute("SELECT 1 FROM seen WHERE url=?", (url,)).fetchone() is not None


def mark(con, url, status):
    con.execute("INSERT OR REPLACE INTO seen VALUES (?,?)", (url, status))


def save_article(con, rec):
    con.execute("INSERT OR REPLACE INTO articles VALUES (?,?)",
                (rec["url"], json.dumps(rec, ensure_ascii=False)))
    mark(con, rec["url"], "ok")
    con.commit()


# --------------------------------------------------------------------------- #
# LINK EXTRACTION
# --------------------------------------------------------------------------- #

def normalize(u):
    if u.startswith("//"):
        u = "https:" + u
    return urljoin(BASE, u).split("?")[0].split("#")[0]


def is_article(u):
    if "timesofindia.indiatimes.com" not in u:
        return False
    if not ART.search(u):
        return False
    return not any(seg in u for seg in NON_ARTICLE)


def slug_of(u):
    """The headline-derived segment, i.e. everything between the section path
    and /articleshow/. That is where SLUG_HINTS are matched."""
    head = u.split("/articleshow/")[0]
    return head.rsplit("/", 1)[-1].lower()


def links_on(html):
    """{url: anchor text} for every article link on a listing page."""
    soup = BeautifulSoup(html, "lxml")
    out = {}
    for a in soup.find_all("a", href=True):
        u = normalize(a["href"])
        if is_article(u):
            out.setdefault(u, a.get_text(" ", strip=True))
    return out


def article_ids(html):
    """The /articleshow/<id> set on a page -- the fallback fingerprint."""
    return set(ART.findall(html))


# --------------------------------------------------------------------------- #
# DISCOVERY -- sitemap
# --------------------------------------------------------------------------- #

# One <url> block: <loc> then <lastmod>. Parsed by regex rather than by
# BeautifulSoup because a shard is 2.35 MB and there are hundreds of them.
URL_BLOCK = re.compile(
    r"<url>\s*<loc>(.*?)</loc>\s*(?:<lastmod>(.*?)</lastmod>)?", re.S)


def shard_month(url):
    """(year, month) a shard covers, or None if the name does not parse."""
    m = SHARD_RE.search(url)
    if not m:
        return None
    month = MONTHS.get(m.group(2))
    return (int(m.group(1)), month) if month else None


def wanted_url(u, slug_only):
    """Cheap pre-fetch filter. See trap 5: 10,000 entries per shard."""
    if not is_article(u):
        return False
    if any(c in u for c in CITY_PATHS) and not slug_only:
        return True
    slug = slug_of(u)
    return any(k in slug for k in SLUG_HINTS)


def discover_sitemap(start, end, slug_only=False):
    """Walk the static category sitemaps, newest month first.

    Yields (url, title, iso). title is always "" -- a sitemap carries no
    headline -- but iso comes from <lastmod>, which lets the caller drop
    out-of-window articles without fetching them.
    """
    lo, hi = (start.year, start.month), (end.year, end.month)
    for index in SITEMAP_INDEXES:
        r = get(index, timeout=SITEMAP_TIMEOUT)
        nap()
        if not r:
            print(f"[sitemap] {index}  -- unreachable, skipped", flush=True)
            continue
        shards = re.findall(r"<loc>(.*?)</loc>", r.text)
        in_window = [s for s in shards
                     if shard_month(s) and lo <= shard_month(s) <= hi]
        # Newest first, so an interrupted run has collected the most recent
        # coverage rather than a random slice of 2014.
        in_window.sort(key=shard_month, reverse=True)
        cat = index.split("/category/")[1].split("/")[0]
        print(f"[sitemap] {cat}: {len(in_window)} of {len(shards)} shards in "
              f"window {start:%Y-%m}..{end:%Y-%m}", flush=True)

        for shard in in_window:
            rr = get(shard, timeout=SITEMAP_TIMEOUT)
            nap()
            if not rr:
                print(f"    {shard.rsplit('/', 1)[-1]}  -- unreachable", flush=True)
                continue
            total = kept = 0
            for loc, lastmod in URL_BLOCK.findall(rr.text):
                total += 1
                u = normalize(loc.strip())
                if wanted_url(u, slug_only):
                    kept += 1
                    yield u, "", (lastmod or "").strip()
            print(f"    {shard.rsplit('/', 1)[-1]:<24} {kept:>5} of {total:>6}",
                  flush=True)


# --------------------------------------------------------------------------- #
# DISCOVERY -- listing pages
# --------------------------------------------------------------------------- #

def detect_fallback():
    """Article ids on the page an unknown topic slug returns. See trap 2.

    Two different nonsense slugs are probed and unioned: the rail is rebuilt per
    request, so a single sample overlaps its own repeat by only about two
    thirds, and one sample alone would under-report the overlap of a real fake.

    Returns an empty set if the probe fails -- in which case every slug is
    enumerated, which is the safe direction to fail in.
    """
    ids = set()
    for fake in ("zzz-not-a-real-topic-xyz", "qqq-also-fake-999"):
        r = get(f"{BASE}/topic/{fake}")
        nap()
        if r:
            ids |= article_ids(r.text)
    return ids


def paginate(label, first_url, page_url, fallback=frozenset(),
             max_pages=MAX_PAGES):
    """Walk a paginated listing, yielding (url, title, "") until it runs dry."""
    r = get(first_url)
    nap()
    if not r:
        print(f"[{label}] {first_url}  -- unreachable, skipped", flush=True)
        return
    ids = article_ids(r.text)

    # A slug the site does not know still answers 200 with a populated page and
    # echoes the slug into its own <h1>, so the page's self-description proves
    # nothing. Overlap with the known-fake rail is the only reliable signal.
    if fallback and ids:
        share = len(ids & fallback) / len(ids)
        if share > FALLBACK_MAX_OVERLAP:
            print(f"[{label}] {first_url}  -- {share:.0%} of links are the "
                  f"generic trending rail, not a real topic. Skipped.", flush=True)
            return
        print(f"[{label}] {first_url}   (fallback overlap {share:.0%})", flush=True)
    else:
        print(f"[{label}] {first_url}", flush=True)

    page1 = links_on(r.text)
    print(f"    page 1: {len(page1)} article links", flush=True)
    seen = set(page1)
    for u, t in page1.items():
        yield u, t, ""

    for n in range(2, max_pages + 1):
        rr = get(page_url.format(seed=first_url, n=n))
        nap()
        if not rr:
            print(f"    page {n}: gone", flush=True)
            break
        got = links_on(rr.text)
        fresh = set(got) - seen
        if not fresh:
            print(f"    page {n}: exhausted after {len(seen)} links", flush=True)
            break
        seen |= fresh
        print(f"    page {n}: +{len(fresh)}", flush=True)
        for u in fresh:
            yield u, got[u], ""


def discover_topics(fallback):
    for slug in TOPIC_SLUGS:
        yield from paginate(f"topic:{slug}", f"{BASE}/topic/{slug}",
                            TOPIC_PAGE, fallback)


def discover_sections(fallback):
    for path in SECTION_PATHS:
        yield from paginate(f"section:{path.strip('/')}", f"{BASE}{path}",
                            SECTION_PAGE, fallback)


def discover_urlfile(path):
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            u = line.strip()
            if u and not u.startswith("#"):
                u = normalize(u)
                if is_article(u):
                    yield u, "", ""


# --------------------------------------------------------------------------- #
# ARTICLE PARSING
# --------------------------------------------------------------------------- #

def parse_jsonld(soup):
    """TOI emits a clean NewsArticle block with a complete articleBody.

    Preferred over the DOM, not merely a fallback: the DOM node prepends the
    lead image caption to the story, so it reads "Entrance gate of the Anjaneri
    temple Nashik: The Archaeological Survey of India has..." where articleBody
    starts at "Nashik: The Archaeological...". Both still carry the SEO rail --
    see trap 3 and clean_text().
    """
    out = {}
    for tag in soup.find_all("script", type="application/ld+json"):
        raw = tag.string or tag.get_text()
        if not raw:
            continue
        try:
            data = json.loads(raw.strip())
        except json.JSONDecodeError:
            continue
        for node in (data if isinstance(data, list) else [data]):
            if not isinstance(node, dict):
                continue
            if node.get("@type") not in ("NewsArticle", "Article",
                                         "ReportageNewsArticle"):
                continue
            out.setdefault("headline", node.get("headline"))
            out.setdefault("published", node.get("datePublished"))
            out.setdefault("subheadline", node.get("description"))
            body = node.get("articleBody")
            if body and len(body) > MIN_BODY_CHARS:
                out.setdefault("body", body)
            author = node.get("author")
            if isinstance(author, dict):
                out.setdefault("author", author.get("name"))
            elif isinstance(author, list) and author:
                names = [a.get("name") if isinstance(a, dict) else str(a)
                         for a in author]
                out.setdefault("author", ", ".join(n for n in names if n))
            elif isinstance(author, str):
                out.setdefault("author", author)
    return {k: v for k, v in out.items() if v}


def parse_meta(soup):
    def m(prop, attr="property"):
        tag = soup.find("meta", {attr: prop})
        return tag.get("content") if tag and tag.get("content") else None

    out = {
        "headline": m("og:title") or (soup.title.get_text(strip=True)
                                      if soup.title else None),
        "subheadline": m("og:description") or m("description", "name"),
        "published": m("article:published_time") or m("published-date", "name"),
        "author": m("article:author") or m("author", "name"),
    }
    return {k: v for k, v in out.items() if v}


# data-articlebody is an authored attribute and matched both a 2015 and a 2026
# article. div._s30J is a hashed CSS-module name -- see trap 4 -- and is not
# used here at any priority.
BODY_SELECTORS = ["div[data-articlebody]", "div.js_tbl_article",
                  "section.article-body"]

# The tail rail, verified present in articleBody AND in the DOM node. "Also
# Check:" is the first marker; the other two catch shorter variants that omit it.
BOILERPLATE = [
    "Also Check:", "Stay updated with the latest",
    "Download the TOI App", "Download the Times of India News App",
    "End of Article", "About the Author", "FOLLOW US ON SOCIAL MEDIA",
]


def clean_text(t):
    for b in BOILERPLATE:
        i = t.find(b)
        # Only cut past a plausible body, so a story that happens to open with
        # one of these phrases is not truncated to nothing.
        if i > MIN_BODY_CHARS:
            t = t[:i]
    return re.sub(r"[ \t]{2,}", " ", re.sub(r"\n{3,}", "\n\n", t)).strip()


def extract_body(soup):
    """DOM fallback, used only when JSON-LD carried no articleBody."""
    for sel in BODY_SELECTORS:
        try:
            node = soup.select_one(sel)
        except Exception:
            node = None
        if node:
            text = node.get_text("\n", strip=True)
            if len(text) >= MIN_BODY_CHARS:
                return clean_text(text)
    # Last resort. Modern TOI templates render the story in <div>s and yield
    # zero qualifying <p> tags, so this rescues old articles only.
    paras = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
    paras = [p for p in paras if len(p) > 40]
    if paras:
        text = "\n".join(paras)
        if len(text) >= MIN_BODY_CHARS:
            return clean_text(text)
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
    soup = BeautifulSoup(r.text, "lxml")
    rec = {**parse_meta(soup), **parse_jsonld(soup)}
    # clean_text is applied to the JSON-LD body too: the SEO rail is in both.
    body = clean_text(rec["body"]) if rec.get("body") else extract_body(soup)
    headline = (rec.get("headline") or fallback_title or "").strip()
    subhead = (rec.get("subheadline") or "").strip()

    ok, tier, matched = classify(f"{headline} {subhead} {body[:4000]} {url}",
                                 headline=headline)
    if not ok or len(body) < MIN_BODY_CHARS:
        return {"_skip": True, "url": url}

    # Unlike Lokmat's trailing -a-a<digits>, TOI's /articleshow/<id> really is
    # per-article, and it is what the inherited scraper keyed on -- so rows from
    # the two collections carry matching ids for the same story.
    m = ART.search(url)
    sid = m.group(1)
    return {
        "headline": headline, "url": url,
        "published": to_epoch_ms(rec.get("published")),
        "published_iso": rec.get("published", ""),
        "author": (rec.get("author") or "").strip(),
        "subheadline": subhead, "story_id": sid, "content_id": sid,
        "source": SOURCE, "body": body, "body_chars": len(body),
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
    # utf-8-sig: Excel reads a BOM-less UTF-8 CSV as cp1252.
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"\n>> {len(rows)} articles -> {path}", flush=True)
    tiers = {}
    years = {}
    for r in rows:
        tiers[r.get("is_kumbh_related")] = tiers.get(r.get("is_kumbh_related"), 0) + 1
        y = (r.get("published_iso") or "?")[:4]
        years[y] = years.get(y, 0) + 1
    print(f"   by tier: {dict(sorted(tiers.items(), key=lambda x: str(x[0])))}")
    print(f"   by year: {dict(sorted(years.items()))}")


# --------------------------------------------------------------------------- #

def main():
    ap = argparse.ArgumentParser(
        description="Scrape Times of India coverage of the Nashik Kumbh Mela 2027.")
    ap.add_argument("--mode", action="append", default=[],
                    choices=["sitemap", "topics", "sections", "urls"],
                    help="discovery seam; repeatable. Default: sitemap")
    ap.add_argument("--urlfile", help="text file of URLs, for --mode urls")
    ap.add_argument("--start", default="2014-01-01",
                    help="drop articles published before this date. Defaults to "
                         "2014 so the 2015 Nashik Simhastha is included; /city/ "
                         "URLs do not exist much before 2010 anyway (trap 5).")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--slug-only", action="store_true",
                    help="sitemap mode: fetch only URLs whose slug already names "
                         "the event or a Nashik place, instead of the whole "
                         "Nashik city desk. Roughly a tenth of the requests, and "
                         "it gives up the tier-2 impact rows.")
    ap.add_argument("--limit", type=int, default=0, help="stop after N new articles")
    ap.add_argument("--out", default=OUT_CSV)
    ap.add_argument("--db", default=DB_PATH)
    a = ap.parse_args()

    modes = a.mode or ["sitemap"]
    start = datetime.strptime(a.start, "%Y-%m-%d").date()
    end = datetime.strptime(a.end, "%Y-%m-%d").date()
    start_ms = to_epoch_ms(a.start)
    end_ms = to_epoch_ms(a.end) + 86_400_000     # inclusive of the end date

    con = init_db(a.db)
    before = con.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    print(f"=== timesofindia  {BASE}\nalready have {before} articles\n"
          f"modes: {modes}   window: {start}..{end}\n")

    fallback = set()
    if "topics" in modes or "sections" in modes:
        fallback = detect_fallback()
        print(f"trending-rail fingerprint: {len(fallback)} ids\n", flush=True)

    streams = []
    if "sitemap" in modes:
        streams.append(discover_sitemap(start, end, a.slug_only))
    if "topics" in modes:
        streams.append(discover_topics(fallback))
    if "sections" in modes:
        streams.append(discover_sections(fallback))
    if "urls" in modes:
        if not a.urlfile:
            ap.error("--mode urls needs --urlfile")
        streams.append(discover_urlfile(a.urlfile))

    kept = skipped = dupe = outside = failed = 0
    try:
        for stream in streams:
            for url, title, iso in stream:
                if already_seen(con, url):
                    dupe += 1
                    continue
                # A sitemap entry carries <lastmod>, so an out-of-window article
                # is rejected here for the price of nothing. Listing pages give
                # no date and fall through to the post-fetch check below.
                if iso:
                    ms = to_epoch_ms(iso[:19])
                    if ms and not (start_ms <= ms <= end_ms):
                        mark(con, url, "out-of-window")
                        con.commit()
                        outside += 1
                        continue
                rec = scrape_article(url, title)
                nap()
                if rec is None:
                    mark(con, url, "fetch-failed")
                    con.commit()
                    failed += 1
                    continue
                if rec.get("_skip"):
                    mark(con, url, "irrelevant")
                    con.commit()
                    skipped += 1
                    continue
                # Undated articles are kept: an unparsed date format is commoner
                # than a genuinely undated story, and dropping them silently
                # looks exactly like the source having no coverage.
                pub = rec.get("published")
                if pub and not (start_ms <= pub <= end_ms):
                    mark(con, url, "out-of-window")
                    con.commit()
                    outside += 1
                    continue
                save_article(con, rec)
                kept += 1
                print(f"  + [{rec['is_kumbh_related']}] "
                      f"{(rec['published_iso'] or '?')[:10]}  "
                      f"{rec['headline'][:70]}", flush=True)
                if a.limit and kept >= a.limit:
                    print(f"\n-- limit {a.limit} reached --")
                    raise KeyboardInterrupt
    except KeyboardInterrupt:
        print("\n-- interrupted, flushing --")

    dump_csv(con, a.out)
    after = con.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    print(f"\n   new this run: {after - before}   (kept {kept}, "
          f"off-topic {skipped}, outside window {outside}, "
          f"already had {dupe}, fetch failed {failed})")


if __name__ == "__main__":
    main()
