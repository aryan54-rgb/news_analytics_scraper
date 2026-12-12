#!/usr/bin/env python3
"""
news_sites_scraper.py
---------------------
Publishers whose article pages all carry a JSON-LD NewsArticle with a
full articleBody, so they share esakal_scraper's extractor and state layout
and differ only in how their URLs are discovered. Added 2026-10-14 to push
the corpus toward the 1 lakh target; every floor below was probed live then.

  mt               Maharashtra Times, Nashik desk. No archive sitemap -- only
                   a 48-hour one, and articlelist pages ignore ?curpg=. The
                   page's own JS reads global-feed.indiatimes.com, which pages
                   50 items at a time but stops at page 100: ~5,000 stories,
                   back to 2023-02. Every item is Nashik desk, so no slug
                   filter.
  mt_archive       Maharashtra Times again, through the monthly news sitemaps
                   found on 2026-10-15 at /staticsitemap/mt/news/
                   sitemap-index.xml: two shards a month back to 2020-01, the
                   older ones capped at 10,000 URLs. Months before 2020 404.
                   January 2020 alone has ~980 Nashik-desk slugs, so this is
                   the deep MT seam; the feed above only covers the recent tail.
                   Its own state file, so it can run while "mt" does, but the
                   rows are labelled source "mt".
  news18marathi    News18 Lokmat daily sitemaps. Days before ~2023-06 answer
                   200 with zero entries, not 404. /videos/ and /photogallery/
                   sit in the same sitemap and have no body.
  abpmajha         ABP Majha daily sitemaps, news-DD-MM-YYYY.xml, same floor
                   and same empty-but-200 behaviour. Bodies can end in a
                   "ही बातमी वाचा:" teaser; build_corpus.strip_promo cuts it.
  hindustantimes   Monthly sitemaps back to 2002, ~15-20k URLs a month of
                   which 10-30 match the slug filter -- and many of those are
                   Prayagraj/Ujjain Kumbh, which classify() sends to the
                   precedent tier, not core.

Added 2026-10-15, both English:

  news18           News18's English daily sitemaps, same feed layout as
                   news18marathi under /eng/, answering back to 2014. About
                   0.7 slug matches a day, many of them Prayagraj or
                   "kumbha rashifal" horoscopes that classify() rejects.
  lokmattimes      Lokmat Times, Nashik desk. sitemap.xml ignores date
                   parameters and serves today only, so discovery pages
                   /nashik/page/N/: ten stories each, empty past ~page 271
                   (back to about 2022). Bodies open with a "LOKMAT NEWS
                   NETWORK NASHIK, <date>" dateline.

Added 2026-10-16:

  tv9marathi       TV9 Marathi, through /sitemap_index.xml: four post shards
                   a month (post-2018-october-4.xml ...), ~900 URLs each, back
                   to 2018-10. Slugs are English, so the slug filter works;
                   June 2023 had ~20 Nashik slugs per shard. Its WP API is
                   403. /rashi-bhavishya/ is skipped before fetching: every
                   "kumbh" slug sampled there was the Aquarius horoscope.

The slug filter is esakal_scraper.SLUG_KEYWORDS. "kumbh" also matches the
surname Kumbhar in ABP slugs; classify() on the full text rejects those.

USAGE:
  python scrapers/news_sites_scraper.py --site mt
  python scrapers/news_sites_scraper.py --site hindustantimes --start 2014-01-01
  python scrapers/news_sites_scraper.py --site abpmajha --limit 3
"""

import argparse
import hashlib
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import esakal_scraper as es  # noqa: E402
from kumbh_terms import classify  # noqa: E402
from paths import RAW, STATE  # noqa: E402

LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</loc>")
# Listing-type pages that share the article sitemaps but carry no story body.
NON_ARTICLE = re.compile(r"/(?:videos?|photogallery|photo-gallery|photos|"
                         r"web-stories?|webstories|ampstories|gallery)/")

MT_FEED = "https://global-feed.indiatimes.com/wufs/feed/list/mixed"
MT_NASHIK_MSID = "51327870"
MT_PAGE_CAP = 100
MT_SITEMAP_INDEX = "https://maharashtratimes.com/staticsitemap/mt/news/sitemap-index.xml"
# Shards are named 2020-January-1.xml, 2020-January-2.xml, ...
MT_SHARD = re.compile(r"/(\d{4})-([A-Za-z]+)-\d+\.xml$")

TV9_INDEX = "https://www.tv9marathi.com/sitemap_index.xml"
TV9_SHARD = re.compile(r"/sitemap/post-(\d{4})-([a-z]+)-\d+\.xml$")
# Horoscope desks: "kumbh" there is Aquarius (kumbh rashi), never the Mela.
TV9_SKIP = re.compile(r"/(?:rashi-bhavishya|astrology)/")

LMT = "https://www.lokmattimes.com"
# Nashik-desk article paths. The 25-character slug floor keeps out the
# listing's own /nashik/page/N/ links.
LMT_LINK = re.compile(r'href="(?:https://www\.lokmattimes\.com)?(/nashik/[a-z0-9-]{25,}/)"')
# Ten stories a page; page 271 was the last with any on 2026-10-15. The cap
# is a backstop in case an empty page ever stops meaning "the end".
LMT_PAGE_CAP = 400


def days(start, end):
    """Each date from end back to start, newest first."""
    d = end
    while d >= start:
        print(f"PROGRESS {(end-d).days}/{(end-start).days+1} days", flush=True)
        yield d
        d -= timedelta(days=1)


def months(start, end):
    """(year, month) from end back to start, newest first."""
    y, m = end.year, end.month
    total = (end.year - start.year) * 12 + end.month - start.month + 1
    while (y, m) >= (start.year, start.month):
        print(f"PROGRESS {(end.year-y)*12 + end.month-m}/{total} months", flush=True)
        yield y, m
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)


def sitemap_urls(sm_url):
    st, content = es.fetch_url(sm_url)
    if st != 200:
        return []
    return [u for u in LOC.findall(content)
            if es.matches_slug(u) and not NON_ARTICLE.search(u)]


def discover_abp(start, end):
    for d in days(start, end):
        yield d.isoformat(), sitemap_urls(
            f"https://marathi.abplive.com/news-{d:%d-%m-%Y}.xml")


def discover_ht(start, end):
    for y, m in months(start, end):
        name = date(y, m, 1).strftime("%B").lower()
        yield f"{y}-{m:02d}", sitemap_urls(
            f"https://www.hindustantimes.com/sitemap/{name}-{y}.xml")


def discover_news18(start, end, lang="mar"):
    for d in days(start, end):
        yield d.isoformat(), sitemap_urls(
            f"https://{'news18marathi' if lang == 'mar' else 'www.news18'}.com"
            f"/commonfeeds/v1/{lang}/sitemap/daily/{d.isoformat()}.xml")


def discover_news18_english(start, end):
    return discover_news18(start, end, lang="eng")


def discover_lokmattimes(start, end):
    # Pages past the end answer 200 with an empty list, so an empty page is
    # the stop signal. Listing pages carry no dates, so start/end cannot
    # prune; the corpus window filter downstream does that.
    for page in range(1, LMT_PAGE_CAP + 1):
        st, html = es.fetch_url(f"{LMT}/nashik/" + (f"page/{page}/" if page > 1 else ""))
        if st != 200:
            return
        urls = sorted({LMT + path for path in LMT_LINK.findall(html)})
        if not urls:
            return
        yield f"page {page}", urls


def discover_mt_archive(start, end):
    st, content = es.fetch_url(MT_SITEMAP_INDEX)
    if st != 200:
        print(f"  sitemap index unreachable ({st})")
        return
    for shard in LOC.findall(content):
        m = MT_SHARD.search(shard)
        if not m:
            continue
        month = datetime.strptime(f"{m[1]} {m[2]}", "%Y %B").date()
        if not (start.replace(day=1) <= month <= end):
            continue
        yield shard.rsplit("/", 1)[-1], sitemap_urls(shard)


def discover_tv9marathi(start, end):
    st, content = es.fetch_url(TV9_INDEX)
    if st != 200:
        print(f"  sitemap index unreachable ({st})")
        return
    for shard in LOC.findall(content):
        m = TV9_SHARD.search(shard)
        if not m:
            continue
        month = datetime.strptime(f"{m[1]} {m[2]}", "%Y %B").date()
        if not (start.replace(day=1) <= month <= end):
            continue
        yield shard.rsplit("/", 1)[-1], [u for u in sitemap_urls(shard)
                                         if not TV9_SKIP.search(u)]


def discover_mt(start, end):
    for page in range(1, MT_PAGE_CAP + 1):
        try:
            r = es.SESSION.get(MT_FEED, timeout=es.TIMEOUT, params=dict(
                client="mt", pc="mt", dm="t", msid=MT_NASHIK_MSID, cp=page, pp=50))
            items = r.json().get("items") or []
        except Exception as e:
            print(f"  feed page {page} failed: {e}")
            return
        if not items:
            return
        urls, oldest = [], None
        for it in items:
            if it.get("cmstype") != "ARTICLE" or not it.get("seolocation"):
                continue
            try:
                oldest = datetime.strptime(it["dl"], "%b %d, %Y, %I:%M %p").date()
            except (KeyError, ValueError):
                pass
            if oldest and not (start <= oldest <= end):
                continue
            urls.append(f"https://maharashtratimes.com/{it['seolocation']}"
                        f"/articleshow/{it['id']}.cms")
        yield f"page {page}", urls
        if oldest and oldest < start:
            return


SITES = {
    "mt": discover_mt,
    "news18marathi": discover_news18,
    "mt_archive": discover_mt_archive,
    "news18": discover_news18_english,
    "lokmattimes": discover_lokmattimes,
    "abpmajha": discover_abp,
    "hindustantimes": discover_ht,
    "tv9marathi": discover_tv9marathi,
}


def crawl(conn, source, discover, start, end, limit):
    collected = 0
    for label, urls in discover(start, end):
        fresh = [u for u in urls if not es.is_seen(conn, u)]
        if fresh:
            print(f"[{label}] {len(fresh)} candidate URLs.", flush=True)
        for url in fresh:
            es.mark_seen(conn, url)
            st, page = es.fetch_url(url)
            if st != 200:
                continue
            article = es.extract_article(page, url)
            if not article:
                continue
            keep, tier, matched = classify(
                f"{article['headline']} {article.get('subheadline', '')} {article['body']}")
            if not keep:
                continue
            # extract_article falls back to hash(url) for ids, which changes
            # with every process; md5 is what the other scrapers use.
            sid = hashlib.md5(url.encode()).hexdigest()[:12]
            article.update(source=source, story_id=sid, content_id=sid,
                           matched_keywords="|".join(matched), is_kumbh_related=tier)
            es.save_article(conn, url, article)
            collected += 1
            print(f"  + [Tier {tier}] [{article['published_iso'][:10]}] "
                  f"{article['headline'][:65]}", flush=True)
            if limit and collected >= limit:
                return collected
    return collected


def main():
    ap = argparse.ArgumentParser(description="JSON-LD news sites Kumbh scraper")
    ap.add_argument("--site", choices=sorted(SITES), required=True)
    ap.add_argument("--start", default="2014-01-01", help="YYYY-MM-DD")
    ap.add_argument("--end", default=date.today().isoformat(), help="YYYY-MM-DD")
    ap.add_argument("--limit", type=int, default=None, help="stop after N articles")
    ap.add_argument("--export-only", action="store_true")
    a = ap.parse_args()

    db, out = STATE / f"{a.site}_state.sqlite", RAW / f"kumbh_{a.site}_raw.csv"
    conn = es.init_db(db)
    if not a.export_only:
        start = datetime.strptime(a.start, "%Y-%m-%d").date()
        end = datetime.strptime(a.end, "%Y-%m-%d").date()
        print(f"=== {a.site}  {start} -> {end}  state {db.name}", flush=True)
        source = "mt" if a.site == "mt_archive" else a.site
        n = crawl(conn, source, SITES[a.site], start, end, a.limit)
        print(f"\nSweep complete! Collected {n} new articles.")
    es.export_csv(conn, out)


if __name__ == "__main__":
    main()
