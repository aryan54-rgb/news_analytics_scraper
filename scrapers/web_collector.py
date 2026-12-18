#!/usr/bin/env python3
"""
web_collector.py -- blogs, small web outlets, magazines and official pages.

Every other scraper here is written for one publisher. This one finds URLs on
hosts we have no scraper for, then runs each through one generic extractor.

DISCOVERY (one adapter per mode):
  gdelt    GDELT DOC 2.0 article search, monthly slices. Returns real publisher
           URLs. Probed 2026-12-17: answers HTTP 429 to this machine even at
           one request per 30s, so the adapter gives up after a few 429s
           instead of hammering it. Best effort.
  wpcom    WordPress.com Reader tag feed (public). Probed 2026-12-17: works,
           and mixes blogs with mainstream outlets, so SKIP_DOMAINS matters.
  medium   medium.com/feed/tag/<tag>. Latest ~10 posts only: useful for
           forward runs, useless for backfill.
  blogger  <blog>/feeds/posts/default?q=<term>. Blogger has no global search,
           so this runs per blog, named with --blogger.

STATE: data/state/web_state.sqlite (same seen/articles tables as wp_deep.py).

    python scrapers/web_collector.py --mode wpcom --mode medium --limit 20
    python scrapers/web_collector.py --mode blogger --blogger https://x.blogspot.com
    python scrapers/web_collector.py --report-domains
"""

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.robotparser
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kumbh_terms import classify, mask_ambiguous, nashik_anchor, relevance  # noqa: E402
from paths import STATE  # noqa: E402
from scrapers.translator import translate_text  # noqa: E402
from scrapers.wp_deep import SEARCH_TERMS, get, init_db, nap, strip_html, to_ms  # noqa: E402

# trafilatura is far better than selectors on a site we have never seen, but it
# must stay optional: feed-only machines run the rest of the repo without it.
try:
    import trafilatura
except ImportError:
    trafilatura = None

DB = STATE / "web_state.sqlite"
SOURCE = "web"
MIN_BODY = 250

# Hosts that already have a dedicated scraper, whose copy is cleaner than a
# generic extraction. Matched as a host suffix.
SKIP_DOMAINS = (
    "esakal.com", "timesofindia.indiatimes.com", "pudhari.news", "maharashtratimes.com",
    "loksatta.com", "sarkarnama.in", "hindustantimes.com", "saamtv.com", "abpmajha.com",
    "dainikprabhat.com", "tv9marathi.com", "news18.com", "lokmat.com", "deshdoot.com",
    "indianexpress.com", "lokmattimes.com", "mahaenews.com", "saamana.com",
    "mymahanagar.com", "punekarnews.in", "navarashtra.com",
    # Out of scope or blocks crawlers (potential_publishers.md section 4).
    "divyamarathi.bhaskar.com", "amarujala.com", "jagran.com", "dainikgomantak.com",
    # Google's own hosts are redirectors, never the article.
    "news.google.com", "google.com",
)

MAGAZINE_DOMAINS = ("swarajyamag.com", "theprint.in", "downtoearth.org.in", "frontline.thehindu.com",
                    "outlookindia.com", "scroll.in", "caravanmagazine.in")
BLOG_HOSTS = ("blogspot.", "wordpress.com", "medium.com", "substack.com", "tumblr.com")

GDELT_QUERIES = ['"Nashik Kumbh"', '"Nashik Simhastha"', '"Trimbakeshwar Kumbh"',
                 '"Godavari" "Kumbh Mela" Nashik', '"Sadhugram"']
WPCOM_TAGS = ["kumbh-mela", "nashik", "trimbakeshwar", "simhastha", "कुंभमेळा", "सिंहस्थ"]
MEDIUM_TAGS = ["kumbh-mela", "nashik", "simhastha"]


def host_of(url):
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def is_skipped(url):
    h = host_of(url)
    return not h or any(h == d or h.endswith("." + d) for d in SKIP_DOMAINS)


def content_type_for(url):
    h = host_of(url)
    if h.endswith((".gov.in", ".nic.in")):
        return "official"
    if any(b in h for b in BLOG_HOSTS):
        return "blog"
    if any(h == d or h.endswith("." + d) for d in MAGAZINE_DOMAINS):
        return "magazine"
    return "web"


_robots = {}


def robots_ok(url):
    """Fetch robots.txt once per host. Unreadable robots.txt means allowed."""
    p = urlparse(url)
    rp = _robots.get(p.netloc)
    if rp is None:
        rp = urllib.robotparser.RobotFileParser()
        r = get(f"{p.scheme}://{p.netloc}/robots.txt", retries=1)
        if r is not None and r.status_code == 200:
            rp.parse(r.text.splitlines())
        else:
            rp.parse([])
        _robots[p.netloc] = rp
    return rp.can_fetch("*", url)


def _jsonld(soup):
    out = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        for node in (data if isinstance(data, list) else [data]):
            out.extend(node.get("@graph", [node]) if isinstance(node, dict) else [])
    return [n for n in out if isinstance(n, dict)]


def extract_article(html, url=""):
    """Return {title, body, published_iso, author}. Body order: trafilatura,
    then the DOM's biggest content block, then JSON-LD articleBody.

    JSON-LD is last because CMSs append promo blocks to it (see CLAUDE.md
    invariant 2); it only wins when nothing else produced text.
    """
    soup = BeautifulSoup(html, "lxml")
    ld = next((n for n in _jsonld(soup)
               if str(n.get("@type", "")).endswith(("Article", "BlogPosting", "Posting"))), {})

    def meta(*names):
        for n in names:
            t = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
            if t and t.get("content"):
                return t["content"].strip()
        return ""

    title = (ld.get("headline") or meta("og:title", "twitter:title")
             or (soup.title.get_text(strip=True) if soup.title else ""))
    published = ld.get("datePublished") or meta("article:published_time", "date") or ""
    author = ld.get("author")
    author = (author.get("name", "") if isinstance(author, dict)
              else ", ".join(a.get("name", "") for a in author if isinstance(a, dict)) if isinstance(author, list)
              else author or meta("author"))

    body = ""
    if trafilatura is not None:
        body = trafilatura.extract(html, url=url, include_comments=False,
                                   include_tables=False, favor_recall=True) or ""
    if len(body) < MIN_BODY:
        blocks = [strip_html(str(t)) for t in
                  soup.select("article, .entry-content, .post-body, .post-content, main")]
        body = max(blocks + [body], key=len)
    if len(body) < MIN_BODY and isinstance(ld.get("articleBody"), str):
        body = strip_html(ld["articleBody"])
    return {"title": strip_html(title), "body": body.strip(), "published_iso": published,
            "author": author if isinstance(author, str) else ""}


def store(con, rec_in, stats):
    """Classify one discovered item and keep it if relevant. rec_in has url,
    and optionally title / published_iso / html (when discovery already had it)."""
    url = rec_in["url"]
    if is_skipped(url):
        stats["skipped"] += 1
        return False
    if con.execute("SELECT 1 FROM seen WHERE url=?", (url,)).fetchone():
        stats["dupe"] += 1
        return False
    html = rec_in.get("html")
    try:
        if html is None:
            if not robots_ok(url):
                con.execute("INSERT OR REPLACE INTO seen VALUES (?,?)", (url, "robots"))
                stats["robots"] += 1
                return False
            r = get(url)
            nap()
            if r is None:
                stats["error"] += 1   # not marked seen: a later run retries
                return False
            html = r.text
        art = extract_article(html, url)
    except Exception as e:  # one bad page must never end a run
        print(f"   ! {url[:80]}: {e}", flush=True)
        stats["error"] += 1
        return False

    title = art["title"] or rec_in.get("title", "")
    text = f"{title} {art['body'][:4000]} {url}"
    ok, tier, kw = classify(text, headline=title)
    # The open web is full of Prayagraj guides and generic "Kumbh" pages that a
    # newspaper's Nashik desk would never carry, so the corpus-wide "precedent"
    # allowance is too loose here: require a Nashik anchor as well.
    ok = ok and relevance(text, title) in ("core", "impact") and bool(
        nashik_anchor(mask_ambiguous(text), title))
    if not ok or len(art["body"]) < MIN_BODY:
        con.execute("INSERT OR REPLACE INTO seen VALUES (?,?)", (url, "irrelevant"))
        con.commit()
        stats["rejected"] += 1
        return False

    iso = art["published_iso"] or rec_in.get("published_iso") or ""
    sid = hashlib.md5(url.encode()).hexdigest()[:12]
    rec = {"headline_en": translate_text(title), "headline": title, "url": url,
           "published": to_ms(iso[:19]) if iso else "", "published_iso": iso,
           "author": art["author"], "subheadline_en": "", "subheadline": "",
           "story_id": sid, "content_id": sid,
           "source": f"{SOURCE}_{host_of(url)}"[:40], "body": art["body"],
           "body_chars": len(art["body"]), "matched_keywords": "|".join(sorted(set(kw))[:12]),
           "is_kumbh_related": tier, "content_type": content_type_for(url)}
    con.execute("INSERT OR REPLACE INTO articles VALUES (?,?)", (url, json.dumps(rec, ensure_ascii=False)))
    con.execute("INSERT OR REPLACE INTO seen VALUES (?,?)", (url, "ok"))
    con.commit()
    stats["kept"] += 1
    print(f"   + [{rec['content_type']}] {title[:70]}", flush=True)
    return True


# --- discovery adapters: each yields {"url", "title", "published_iso"[, "html"]} ---

def discover_gdelt(start, end):
    strikes = 0
    for q in GDELT_QUERIES:
        for a, b in _month_windows(start, end):
            time.sleep(5.5)    # GDELT's stated limit is one request per 5s
            r = get("https://api.gdeltproject.org/api/v2/doc/doc",
                    {"query": q, "mode": "artlist", "format": "json", "maxrecords": 250,
                     "startdatetime": a.strftime("%Y%m%d000000"),
                     "enddatetime": b.strftime("%Y%m%d235959")}, retries=1)
            if r is None or r.status_code == 429:
                strikes += 1
                if strikes >= 3:
                    print("   gdelt: repeated 429, giving up (rerun later)", flush=True)
                    return
                continue
            try:
                items = r.json().get("articles", [])
            except ValueError:   # GDELT answers plain text on a malformed query
                continue
            for it in items:
                d = it.get("seendate", "")
                yield {"url": it["url"], "title": it.get("title", ""),
                       "published_iso": f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) >= 8 else ""}


def _month_windows(start, end):
    cur = start.replace(day=1)
    while cur <= end:
        nxt = (cur.replace(day=28) + timedelta(days=8)).replace(day=1)
        yield max(cur, start), min(nxt - timedelta(days=1), end)
        cur = nxt


def discover_wpcom(start, end):
    for tag in WPCOM_TAGS:
        before = f"{end.isoformat()}T23:59:59"
        for _ in range(30):   # 30 pages x 100: the API has no stated ceiling, this bounds a runaway
            r = get(f"https://public-api.wordpress.com/rest/v1.2/read/tags/{tag}/posts",
                    {"number": 100, "before": before})
            nap()
            posts = (r.json().get("posts") if r is not None and r.status_code == 200 else None) or []
            if not posts:
                break
            for p in posts:
                if p.get("URL"):
                    yield {"url": p["URL"], "title": p.get("title", ""), "published_iso": p.get("date", "")}
            oldest = min(p.get("date", "9") for p in posts)
            if oldest[:10] < start.isoformat():
                break
            before = oldest


def discover_medium(start, end):
    for tag in MEDIUM_TAGS:
        r = get(f"https://medium.com/feed/tag/{tag}")
        nap()
        if r is None:
            continue
        try:
            root = ET.fromstring(r.content)
        except ET.ParseError:
            continue
        for it in root.findall("./channel/item"):
            link = (it.findtext("link") or "").split("?")[0]
            if link:
                yield {"url": link, "title": it.findtext("title") or "",
                       "published_iso": it.findtext("pubDate") or ""}


# Team-sheet feeds verified live 2026-12-18. PIB's feed is Hindi, undated and a
# rolling 20 items; store() drops anything without a Nashik anchor, so most of
# it is rejected by design. content_type comes from the host, not from here.
RSS_FEEDS = [
    "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3",
    "https://feeds.bbci.co.uk/news/world/asia/india/rss.xml",
]


def discover_rss(start, end):
    for feed in RSS_FEEDS:
        r = get(feed)
        nap()
        if r is None or r.status_code != 200:
            continue
        try:
            # PIB serves a UTF-8 BOM, which ElementTree rejects.
            root = ET.fromstring(r.content.lstrip(b"\xef\xbb\xbf"))
        except ET.ParseError:
            continue
        for it in root.findall("./channel/item"):
            link = (it.findtext("link") or "").split("?")[0]
            if link:
                yield {"url": link, "title": it.findtext("title") or "",
                       "published_iso": it.findtext("pubDate") or ""}


def discover_blogger(bases):
    for base in bases:
        for term in SEARCH_TERMS:
            r = get(base.rstrip("/") + "/feeds/posts/default",
                    {"q": term, "alt": "json", "max-results": 150})
            nap()
            if r is None or r.status_code != 200:
                continue
            for e in r.json().get("feed", {}).get("entry", []):
                link = next((l["href"] for l in e.get("link", []) if l.get("rel") == "alternate"), "")
                html = (e.get("content") or e.get("summary") or {}).get("$t", "")
                if link and html:
                    yield {"url": link, "title": e.get("title", {}).get("$t", ""),
                           "published_iso": e.get("published", {}).get("$t", ""),
                           "html": f"<html><body><article>{html}</article></body></html>"}


def report_domains(db_paths):
    """Rank hosts by rows kept, and probe each for a platform we already have a
    deep crawler for. Hosts only; the choice of which to crawl stays manual."""
    rows = Counter()
    for p in db_paths:
        if not Path(p).exists():
            continue
        for (payload,) in init_db(p).execute("SELECT payload FROM articles"):
            u = json.loads(payload).get("url", "")
            if u and not is_skipped(u):
                rows[host_of(u)] += 1
    print(f"{'host':<40}{'rows':>6}  platform")
    for h, n in rows.most_common(40):
        wp = get(f"https://{h}/wp-json/wp/v2/posts", {"per_page": 1}, retries=1)
        bl = get(f"https://{h}/feeds/posts/default", {"alt": "json", "max-results": 1}, retries=1)
        # A bare 200 is not proof: catch-all hosts answer any path. Require the
        # JSON shape each platform actually returns.
        is_wp = wp is not None and wp.status_code == 200 and wp.text.lstrip().startswith("[")
        is_bl = bl is not None and bl.status_code == 200 and '"feed"' in bl.text[:200]
        plat = "wordpress -> wp_deep.py" if is_wp else "blogger -> --blogger" if is_bl else "-"
        print(f"{h:<40}{n:>6}  {plat}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", action="append", choices=["gdelt", "wpcom", "medium", "rss", "blogger"])
    ap.add_argument("--blogger", action="append", default=[], help="blog base URL (repeatable)")
    ap.add_argument("--start", default="2022-01-01")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--limit", type=int, help="stop after N kept articles")
    ap.add_argument("--db", default=str(DB))
    ap.add_argument("--report-domains", action="store_true")
    a = ap.parse_args()

    if a.report_domains:
        report_domains([a.db, STATE / "gnews_state.sqlite"])
        return

    start, end = date.fromisoformat(a.start), date.fromisoformat(a.end)
    modes = a.mode or ["gdelt", "wpcom", "medium"] + (["blogger"] if a.blogger else [])
    adapters = {"gdelt": lambda: discover_gdelt(start, end), "wpcom": lambda: discover_wpcom(start, end),
                "medium": lambda: discover_medium(start, end), "rss": lambda: discover_rss(start, end),
                "blogger": lambda: discover_blogger(a.blogger)}
    con = init_db(a.db)
    stats = Counter(kept=0, rejected=0, dupe=0, skipped=0, robots=0, error=0)
    try:
        for i, m in enumerate(modes):
            print(f"PROGRESS {i}/{len(modes)} queries", flush=True)
            for item in adapters[m]():
                store(con, item, stats)
                if a.limit and stats["kept"] >= a.limit:
                    break
            if a.limit and stats["kept"] >= a.limit:
                break
    except KeyboardInterrupt:
        print("\n-- interrupted --")
    print(f"\n{dict(stats)}")


if __name__ == "__main__":
    main()
