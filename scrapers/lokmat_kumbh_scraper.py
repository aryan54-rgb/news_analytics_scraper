#!/usr/bin/env python3
"""
lokmat_kumbh_scraper.py
-----------------------
Scrape Lokmat (Marathi, https://www.lokmat.com) coverage of the Nashik-
Trimbakeshwar Simhastha Kumbh Mela 2027, plus the civic/infra news feeding it.

WHY A BESPOKE SCRAPER: Lokmat is neither WordPress nor Quintype, so neither
wp_deep.py nor a Quintype advanced-search collector reaches it.

  /wp-json/wp/v2/*          301 -> trailing-slash normalisation, then nothing
  /api/v1/advanced-search   403
  on-site /search/?text=    renders results client-side; the served HTML is
                            byte-identical whatever you search for, so there is
                            nothing to parse without a browser
  sitemap.xml               a flat *daily* sitemap, ~2.4k of today's URLs only.
                            No archive sitemap: sitemap_index / news-sitemap
                            / sitemap-archive all 403.

What does work, over plain HTTP with no browser:

  topics    /topics/<slug>/page/N/ -- server-rendered and genuinely paginated.
            Measured on kumbh-mela: fresh articles still arriving at page 40,
            exhausted around page 79. This is the deep seam.
  sections  /<city>/page/N/ -- the city desks, same pagination. Noisier; the
            classifier earns its keep here.
  rss       /rss/<section>.xml -- 10 items each. A monitor, not an archive.
  urls      a plain text file of URLs you already have.

Output: data/raw/kumbh_lokmat_raw.csv, the same 13-column schema as the others.
State:  data/state/lokmat_state.sqlite (resume-safe, Ctrl-C any time), read by
        pipeline/build_corpus.py.

    # full archive run
    python scrapers/lokmat_kumbh_scraper.py --mode topics --mode sections --start 2022-01-01

    # smoke test first
    python scrapers/lokmat_kumbh_scraper.py --mode topics --limit 15

THREE TRAPS, each of which looks like success:

1. AN UNKNOWN TOPIC SLUG RETURNS 200 WITH A FULL PAGE. /topics/simhastha/,
   /topics/mahakumbh/, /topics/sadhugram/ and /topics/godavari-river/ are not
   real topics -- they serve the identical generic fallback that
   /topics/zzz-not-a-real-topic-xyz/ does. Enumerating them harvests site-wide
   trending links and reports a healthy article count while collecting nothing
   on topic. detect_fallback() fingerprints that page up front and skips any
   slug matching it. Confirmed real: kumbh-mela, nashik-kumbh-mela,
   trimbakeshwar, nashik.

2. THE TRAILING URL ID IS NOT UNIQUE. Article URLs end -a-a<digits>/, which
   reads like a story id but is a section id: a301 and a1004 are shared by
   every cricket story, a1013 by Nashik. Keying on it would collapse the corpus
   to a few dozen rows. story_id is an md5 of the URL, as in wp_deep.py.

3. ONLY ABOUT HALF THE LINKS ON A LISTING PAGE ARE ITS RESULTS. The rest are
   site-wide trending/widget rails, identical across every topic. They are
   fetched once, rejected by classify(), and recorded in `seen` so no later
   page pays for them again -- but do not read "13 article links" on a topic
   page as "13 topic results".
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
from scrapers.translator import translate_text  # noqa: E402

BASE = "https://www.lokmat.com"
# Absolute, so the run writes to the same place whatever directory it is
# launched from -- these used to be bare filenames and landed in the cwd.
DB_PATH = STATE / "lokmat_state.sqlite"
OUT_CSV = RAW / "kumbh_lokmat_raw.csv"
SOURCE = "lokmat"

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    # mr first: Lokmat serves the Marathi edition from this host, and the
    # English and Hindi editions live on separate domains entirely
    # (lokmattimes.com, lokmatnews.in). Those are different corpora.
    "Accept-Language": "mr,en-IN;q=0.9",
}

TIMEOUT = 30
DELAY = (0.8, 1.6)
MIN_BODY_CHARS = 250
MAX_PAGES = 120          # kumbh-mela exhausted at ~79; the ceiling is a backstop
# /nashik/ is not exhausted at 120: on 2026-10-14 it still served ~10 Nashik
# links a page at 1,500 and ran out near 3,000. Reaching that archive needs
# --max-pages, ideally with --section /nashik/ so /maharashtra/ is not walked
# just as deep for a fraction of the yield.

# Verified live: each returns a page whose article set differs from the generic
# fallback. Slugs that FAILED that test are listed in trap 1 of the docstring --
# do not add them back without re-running detect_fallback.
TOPIC_SLUGS = [
    "kumbh-mela",
    "nashik-kumbh-mela",
    "trimbakeshwar",
    "nashik",
]

# City desks that carry Kumbh infrastructure news before it reaches a topic
# page. Nashik is the Kumbh district; Trimbakeshwar coverage files under it.
SECTION_PATHS = [
    "/nashik/",
    "/maharashtra/",
    "/bhakti/",
]

RSS_FEEDS = [
    f"{BASE}/rss/nashik.xml",
    f"{BASE}/rss/maharashtra.xml",
]

# /<section>/[<subsection>/]<slug>-a-a<digits>/ -- see trap 2 on that id.
# Both -a<digits> and -a-a<digits> occur in the wild.
ART = re.compile(r"^/[a-z0-9-]+/(?:[a-z0-9-]+/)*[a-z0-9-]+-a-?a?\d+/$")

# Sections that carry a story-shaped slug but no article body.
NON_ARTICLE = ("/videos/", "/photos/", "/amp/", "/web-stories/")

S = requests.Session()
S.headers.update(HEADERS)


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

def get(url, retries=3):
    for i in range(retries):
        try:
            r = S.get(url, timeout=TIMEOUT)
            if r.status_code == 200:
                # Lokmat serves Devanagari but does not always declare a
                # charset; requests then guesses latin-1 and every character
                # comes back mangled. Same fix as wp_deep.get().
                declared = "charset" in r.headers.get("content-type", "").lower()
                if not declared or (r.encoding or "").lower() in (
                        "iso-8859-1", "latin-1", "ascii", ""):
                    r.encoding = r.apparent_encoding or "utf-8"
                return r
            if r.status_code in (400, 404, 410):
                return None
            if r.status_code in (403, 429, 503):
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
    if "lokmat.com" not in u:
        return False
    path = u.split("lokmat.com", 1)[1] or "/"
    if any(seg in path for seg in NON_ARTICLE):
        return False
    return bool(ART.match(path))


def links_on(html):
    """{url: anchor text} for every article link on a listing page.

    Listing pages use root-relative hrefs; an absolute-URL regex finds only the
    handful of links in the site chrome and reports a topic page as empty.
    """
    soup = BeautifulSoup(html, "lxml")
    out = {}
    for a in soup.find_all("a", href=True):
        u = normalize(a["href"])
        if is_article(u):
            out.setdefault(u, a.get_text(" ", strip=True))
    return out


def detect_fallback():
    """Article links on the page an unknown topic slug returns. See trap 1.

    Returns a set, empty if the probe fails -- in which case every slug is
    enumerated, which is the safe direction to fail in.
    """
    r = get(f"{BASE}/topics/zzz-not-a-real-topic-xyz/")
    nap()
    if not r:
        return set()
    return set(links_on(r.text))


# --------------------------------------------------------------------------- #
# DISCOVERY
# --------------------------------------------------------------------------- #

def paginate(label, first_url, page_url, fallback=frozenset(), max_pages=MAX_PAGES):
    """Walk a paginated listing, yielding (url, title) until it runs dry."""
    r = get(first_url)
    nap()
    if not r:
        print(f"[{label}] {first_url}  -- unreachable, skipped", flush=True)
        return
    page1 = links_on(r.text)

    # A slug the site does not know still answers 200 with a populated page.
    # Its article set is the same generic rail every time, so compare against
    # the fingerprint rather than trusting the status code.
    if fallback and set(page1) == fallback:
        print(f"[{label}] {first_url}  -- generic fallback page, not a real "
              f"topic. Skipped.", flush=True)
        return

    print(f"[{label}] {first_url}\n    page 1: {len(page1)} article links", flush=True)
    seen = set(page1)
    for u, t in page1.items():
        yield u, t

    for n in range(2, max_pages + 1):
        rr = get(page_url.format(n=n))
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
            yield u, got[u]


def discover_topics(fallback, max_pages=MAX_PAGES):
    for slug in TOPIC_SLUGS:
        yield from paginate(
            f"topic:{slug}",
            f"{BASE}/topics/{slug}/",
            f"{BASE}/topics/{slug}/page/{{n}}/",
            fallback,
            max_pages,
        )


def discover_sections(fallback, paths=SECTION_PATHS, max_pages=MAX_PAGES):
    for path in paths:
        yield from paginate(
            f"section:{path.strip('/')}",
            f"{BASE}{path}",
            f"{BASE}{path}page/{{n}}/",
            fallback,
            max_pages,
        )


def discover_rss():
    for feed in RSS_FEEDS:
        r = get(feed)
        nap()
        if not r:
            print(f"[rss] {feed}  -- unreachable", flush=True)
            continue
        soup = BeautifulSoup(r.text, "xml")
        items = soup.find_all("item")
        print(f"[rss] {feed}  {len(items)} item(s)", flush=True)
        for it in items:
            link = it.link.get_text(strip=True) if it.link else ""
            title = it.title.get_text(strip=True) if it.title else ""
            u = normalize(link)
            if is_article(u):
                yield u, title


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
    """Lokmat emits a clean NewsArticle block with a complete articleBody.

    Unlike Pudhari and esakal, no app-download or subscription pitch is
    appended to it -- checked against live stories, where articleBody and
    div.article-content agree to within a few characters. So here JSON-LD is
    the preferred body, not the fallback.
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
        "published": m("article:published_time"),
        "author": m("article:author") or m("author", "name"),
    }
    return {k: v for k, v in out.items() if v}


BODY_SELECTORS = ["div.article-content", "div[itemprop='articleBody']",
                  "section.article-body"]

# Trailing rails the CMS renders inside the story wrapper.
BOILERPLATE = ["Web Title:", "टॅग्स :", "Open in app", "मराठी बातम्या",
               "वाचकहो नमस्कार"]


def clean_text(t):
    for b in BOILERPLATE:
        i = t.find(b)
        # Only cut when the marker is past a plausible body, so a story that
        # happens to open with one of these words is not truncated to nothing.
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
    # Deliberately not <article>: it wraps the related-stories rail too, and
    # measured 4,219 chars against the story's real 2,619.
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
    body = rec.get("body") or extract_body(soup)
    headline = (rec.get("headline") or fallback_title or "").strip()
    subhead = (rec.get("subheadline") or "").strip()

    ok, tier, matched = classify(f"{headline} {subhead} {body[:4000]} {url}",
                                 headline=headline)
    if not ok or len(body) < MIN_BODY_CHARS:
        return {"_skip": True, "url": url}

    # md5, not the trailing -a-a<digits> id -- see trap 2.
    sid = hashlib.md5(url.encode()).hexdigest()[:12]
    h_en = translate_text(headline)
    sub_en = translate_text(subhead) if subhead else ""
    return {
        "headline_en": h_en,
        "headline": headline, "url": url,
        "published": to_epoch_ms(rec.get("published")),
        "published_iso": rec.get("published", ""),
        "author": (rec.get("author") or "").strip(),
        "subheadline_en": sub_en,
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
    # utf-8-sig: Excel reads a BOM-less UTF-8 CSV as cp1252 and renders every
    # Devanagari character as mojibake.
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"\n>> {len(rows)} articles -> {path}", flush=True)
    tiers = {}
    for r in rows:
        tiers[r.get("is_kumbh_related")] = tiers.get(r.get("is_kumbh_related"), 0) + 1
    print(f"   by tier: {dict(sorted(tiers.items(), key=lambda x: str(x[0])))}")


# --------------------------------------------------------------------------- #

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[3])
    ap.add_argument("--mode", action="append", default=[],
                    choices=["topics", "sections", "rss", "urls"],
                    help="discovery seam; repeatable. Default: topics")
    ap.add_argument("--urlfile", help="text file of URLs, for --mode urls")
    ap.add_argument("--start", default="2022-01-01",
                    help="drop articles published before this date")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--limit", type=int, default=0, help="stop after N new articles")
    ap.add_argument("--max-pages", type=int, default=MAX_PAGES,
                    help="listing-page ceiling for topics and sections")
    ap.add_argument("--section", action="append", default=[],
                    help="section path for --mode sections, e.g. /nashik/; "
                         "repeatable. Default: all of SECTION_PATHS")
    ap.add_argument("--out", default=OUT_CSV)
    ap.add_argument("--db", default=DB_PATH)
    a = ap.parse_args()

    modes = a.mode or ["topics"]
    start_ms = to_epoch_ms(a.start)
    end_ms = to_epoch_ms(a.end) + 86_400_000   # inclusive of the end date

    con = init_db(a.db)
    before = con.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    print(f"=== lokmat  {BASE}\nalready have {before} articles\nmodes: {modes}\n")

    fallback = set()
    if "topics" in modes or "sections" in modes:
        fallback = detect_fallback()
        print(f"generic-fallback fingerprint: {len(fallback)} links\n", flush=True)

    streams = []
    if "topics" in modes:
        streams.append(discover_topics(fallback, a.max_pages))
    if "sections" in modes:
        streams.append(discover_sections(fallback, a.section or SECTION_PATHS,
                                         a.max_pages))
    if "rss" in modes:
        streams.append(discover_rss())
    if "urls" in modes:
        if not a.urlfile:
            ap.error("--mode urls needs --urlfile")
        streams.append(discover_urlfile(a.urlfile))

    kept = skipped = dupe = outside = failed = 0
    try:
        for stream in streams:
            for url, title in stream:
                if already_seen(con, url):
                    dupe += 1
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
                # Date filtering happens here, not at discovery: a topic page
                # gives no date, so the article has to be fetched to learn one.
                # Undated articles are kept -- an unparsed format is commoner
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
