#!/usr/bin/env python3
"""
multi_scraper.py — scrape Kumbh coverage from any outlet, via whichever seam
that outlet exposes. Output schema matches toi_kumbh.csv exactly, so
merge_sources.py folds everything into one corpus.

TWO ADAPTERS
  wp      : WordPress REST API. Returns full body text as JSON, 100 posts per
            request, exact counts via X-WP-Total. Fast and complete — always
            prefer this when probe_sources.py says the outlet supports it.
  sitemap : Crawl sitemap index -> child sitemaps -> article URLs, filter by
            slug keywords, then fetch + extract. Slower, but works anywhere.

USAGE
  python probe_sources.py                       # find out who supports what
  python multi_scraper.py --list                # show configured outlets
  python multi_scraper.py --outlet deshdoot
  python multi_scraper.py --outlet deshdoot --adapter sitemap --start 2023-01-01
  python multi_scraper.py --all                 # every configured outlet

State per outlet in multi_state.sqlite; Ctrl-C safe, rerun resumes.
"""

import argparse
import csv
import hashlib
import html as htmlmod
import json
import os
import random
import re
import sqlite3
import sys
import time
import warnings
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

try:
    from bs4 import XMLParsedAsHTMLWarning
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
except ImportError:
    pass

try:
    import trafilatura
    HAS_TRAF = True
except ImportError:
    HAS_TRAF = False

DB_PATH = None  # set below, once paths.py is importable
TIMEOUT = 25
DELAY = (1.0, 2.2)
MIN_BODY = 250

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept-Language": "en-IN,en;q=0.9,mr;q=0.8",
}

# --------------------------------------------------------------------------- #
# OUTLET REGISTRY — adjust after probe_sources.py tells you what works
# --------------------------------------------------------------------------- #
OUTLETS = {
    "deshdoot":     {"base": "https://www.deshdoot.com",        "adapter": "wp"},
    "tv9marathi":   {"base": "https://www.tv9marathi.com",      "adapter": "wp"},
    "mymahanagar":  {"base": "https://www.mymahanagar.com",     "adapter": "wp"},
    "saamana":      {"base": "https://www.saamana.com",         "adapter": "wp"},
    "fpj":          {"base": "https://www.freepressjournal.in", "adapter": "sitemap"},
    "lokmat":       {"base": "https://www.lokmat.com",          "adapter": "sitemap"},
    "esakal":       {"base": "https://www.esakal.com",          "adapter": "sitemap"},
    "loksatta":     {"base": "https://www.loksatta.com",        "adapter": "sitemap"},
    "divyamarathi": {"base": "https://divyamarathi.bhaskar.com","adapter": "sitemap"},
    "mataonline":   {"base": "https://maharashtratimes.com",    "adapter": "sitemap"},
    "indianexpress":{"base": "https://indianexpress.com",       "adapter": "sitemap"},
}

WP_SEARCH_TERMS = ["कुंभ", "सिंहस्थ", "साधुग्राम", "त्र्यंबकेश्वर",
                   "kumbh", "simhastha", "nashik kumbh", "godavari"]

# --------------------------------------------------------------------------- #
# The shared vocabulary lives one directory up. This file is run as a script,
# not imported as part of a package, so the parent goes on sys.path explicitly.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kumbh_terms import CORE_KW, GEO_KW, IMPACT_KW, classify, hits  # noqa: E402,F401
from paths import RAW, STATE  # noqa: E402

DB_PATH = STATE / "multi_state.sqlite"

_hits = hits          # retained: older call sites in this file use the private name


def fix_mojibake(t):
    if not t:
        return t
    if any(c in t for c in ("â", "Â", "à", "Ã", "å")):
        try:
            rep = t.encode("latin-1", "ignore").decode("utf-8", "ignore")
            if rep.count("\ufffd") <= t.count("\ufffd"):
                t = rep
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return t


def strip_html(raw):
    if not raw:
        return ""
    soup = BeautifulSoup(raw, "lxml")
    for bad in soup(["script", "style", "figure", "figcaption", "aside"]):
        bad.decompose()
    txt = soup.get_text("\n", strip=True)
    txt = htmlmod.unescape(txt)
    return re.sub(r"\n{3,}", "\n\n", txt).strip()


# --------------------------------------------------------------------------- #
SESSION = requests.Session()
SESSION.headers.update(HEADERS)


def get(url, params=None, retries=3):
    for i in range(retries):
        try:
            r = SESSION.get(url, params=params, timeout=TIMEOUT)
            if r.status_code == 200:
                # Also override a *declared* latin-1/ascii: it is nearly
                # always a CMS default rather than a fact, and decoding UTF-8
                # bytes as latin-1 turns every ° into Â° and mangles Devanagari.
                _declared = "charset" in r.headers.get("content-type", "").lower()
                if not _declared or (r.encoding or "").lower() in (
                        "iso-8859-1", "latin-1", "ascii", ""):
                    r.encoding = r.apparent_encoding or "utf-8"
                return r
            if r.status_code in (404, 410, 400):
                return None
            if r.status_code in (403, 429, 503):
                w = (i + 1) * 8 + random.random() * 4
                print(f"      [{r.status_code}] backoff {w:.0f}s", flush=True)
                time.sleep(w)
                continue
        except requests.RequestException:
            time.sleep((i + 1) * 3)
    return None


def nap():
    time.sleep(random.uniform(*DELAY))


def init_db():
    con = sqlite3.connect(DB_PATH)
    con.execute("CREATE TABLE IF NOT EXISTS seen (url TEXT PRIMARY KEY, status TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS articles (url TEXT PRIMARY KEY, payload TEXT)")
    con.commit()
    return con


def seen(con, u):
    return con.execute("SELECT 1 FROM seen WHERE url=?", (u,)).fetchone() is not None


def mark(con, u, s):
    con.execute("INSERT OR REPLACE INTO seen VALUES (?,?)", (u, s))
    con.commit()


def save(con, rec):
    con.execute("INSERT OR REPLACE INTO articles VALUES (?,?)",
                (rec["url"], json.dumps(rec, ensure_ascii=False)))
    con.commit()


def to_ms(v):
    if not v:
        return ""
    s = str(v).strip().replace("Z", "+0000")
    for f in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S",
              "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(s, f).timestamp() * 1000)
        except ValueError:
            continue
    return ""


def mkrec(source, url, headline, subhead, body, published, author):
    ok, tier, kw = classify(f"{headline} {subhead} {body[:4000]} {url}",
                            headline=headline)
    if not ok:
        return None
    sid = hashlib.md5(url.encode()).hexdigest()[:12]
    return {
        "headline": fix_mojibake(headline or "").strip(),
        "url": url,
        "published": to_ms(published),
        "published_iso": published or "",
        "author": (author or "").strip(),
        "subheadline": fix_mojibake(subhead or "").strip(),
        "story_id": sid, "content_id": sid, "source": source,
        "body": fix_mojibake(body or ""), "body_chars": len(body or ""),
        "matched_keywords": "|".join(sorted(set(kw))[:12]),
        "is_kumbh_related": tier,
    }


# --------------------------------------------------------------------------- #
# ADAPTER: WordPress REST
# --------------------------------------------------------------------------- #

def adapter_wp(con, name, base, start, end, limit=0):
    api = urljoin(base, "/wp-json/wp/v2/posts")
    kept = 0
    for term in WP_SEARCH_TERMS:
        page = 1
        total = None
        while page <= 50:
            params = {"search": term, "per_page": 100, "page": page,
                      "orderby": "date", "order": "desc",
                      "after": f"{start}T00:00:00", "before": f"{end}T23:59:59"}
            r = get(api, params=params)
            nap()
            if not r:
                break
            if total is None:
                total = r.headers.get("X-WP-Total", "?")
                print(f"   [wp] {term:<14} total={total}", flush=True)
            try:
                posts = r.json()
            except json.JSONDecodeError:
                break
            if not isinstance(posts, list) or not posts:
                break

            for p in posts:
                url = p.get("link", "")
                if not url or seen(con, url):
                    continue
                title = strip_html((p.get("title") or {}).get("rendered", ""))
                body = strip_html((p.get("content") or {}).get("rendered", ""))
                excerpt = strip_html((p.get("excerpt") or {}).get("rendered", ""))
                rec = mkrec(name, url, title, excerpt, body,
                            p.get("date_gmt") or p.get("date"), "")
                if rec and rec["body_chars"] >= MIN_BODY:
                    save(con, rec)
                    mark(con, url, "ok")
                    kept += 1
                    print(f"     + [{rec['is_kumbh_related']}] {rec['body_chars']:>5}ch "
                          f"{rec['headline'][:64]}", flush=True)
                else:
                    mark(con, url, "irrelevant")
                if limit and kept >= limit:
                    return kept
            page += 1
    return kept


# --------------------------------------------------------------------------- #
# ADAPTER: sitemap crawl
# --------------------------------------------------------------------------- #

SLUG_HINTS = [k.lower() for k in CORE_KW if k.isascii()] + \
             ["kumbh", "simhastha", "nashik", "nasik", "trimbakeshwar", "godavari"]


def sitemap_urls(base):
    """Yield child sitemap URLs from robots.txt or common locations."""
    out = []
    r = get(urljoin(base, "/robots.txt"))
    if r:
        out += re.findall(r"(?im)^\s*sitemap:\s*(\S+)", r.text)
    if not out:
        for c in ["/sitemap.xml", "/sitemap_index.xml", "/sitemap-index.xml",
                  "/news-sitemap.xml"]:
            rr = get(urljoin(base, c))
            if rr and "<" in rr.text[:200]:
                out.append(urljoin(base, c))
                break
    return out


def expand_sitemap(url, depth=0, start=None, end=None):
    """Recursively expand a sitemap / sitemap index into article URLs."""
    if depth > 2:
        return
    r = get(url)
    nap()
    if not r:
        return
    soup = BeautifulSoup(r.text, "xml")

    children = [l.get_text(strip=True) for l in soup.select("sitemap > loc")]
    if children:
        for c in children:
            # date-filter child sitemaps by any YYYY / YYYY-MM in the filename
            m = re.search(r"(20\d{2})[-_/]?(\d{2})?", c)
            if m and start and end:
                y = int(m.group(1))
                if y < start.year or y > end.year:
                    continue
            yield from expand_sitemap(c, depth + 1, start, end)
        return

    for loc in soup.select("url > loc"):
        u = loc.get_text(strip=True)
        parent = loc.parent
        title_el = parent.find("news:title") or parent.find("title")
        title = title_el.get_text(strip=True) if title_el else ""
        yield u, title


def adapter_sitemap(con, name, base, start, end, limit=0):
    maps = sitemap_urls(base)
    print(f"   [sitemap] {len(maps)} root sitemap(s)", flush=True)
    if not maps:
        print("   !! no sitemaps found - try adapter wp, or scrape listing pages")
        return 0

    s = datetime.strptime(start, "%Y-%m-%d").date()
    e = datetime.strptime(end, "%Y-%m-%d").date()
    kept = checked = 0
    for m in maps:
        for url, title in expand_sitemap(m, 0, s, e):
            if seen(con, url):
                continue
            slug = urlparse(url).path.lower()
            probe_text = f"{title} {slug}"
            # cheap slug/title prefilter so we don't fetch the whole site
            if not (any(h in probe_text for h in SLUG_HINTS) or
                    any(k in probe_text for k in CORE_KW)):
                continue
            checked += 1
            r = get(url)
            nap()
            if not r:
                mark(con, url, "fetch_failed")
                continue
            body = ""
            if HAS_TRAF:
                body = trafilatura.extract(r.text, url=url, favor_recall=True) or ""
            if len(body) < MIN_BODY:
                soup = BeautifulSoup(r.text, "lxml")
                ps = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
                body = "\n".join(p for p in ps if len(p) > 40)
            soup = BeautifulSoup(r.text, "lxml")
            og = soup.find("meta", {"property": "og:title"})
            pub = soup.find("meta", {"property": "article:published_time"})
            head = title or (og.get("content") if og else "")
            rec = mkrec(name, url, head, "", body,
                        pub.get("content") if pub else "", "")
            if rec and rec["body_chars"] >= MIN_BODY:
                save(con, rec)
                mark(con, url, "ok")
                kept += 1
                print(f"     + [{rec['is_kumbh_related']}] {rec['body_chars']:>5}ch "
                      f"{rec['headline'][:64]}", flush=True)
            else:
                mark(con, url, "irrelevant")
            if limit and kept >= limit:
                return kept
    print(f"   checked {checked} candidate urls", flush=True)
    return kept


# --------------------------------------------------------------------------- #
FIELDS = ["headline", "url", "published", "published_iso", "author", "subheadline",
          "story_id", "content_id", "source", "body", "body_chars",
          "matched_keywords", "is_kumbh_related"]


def dump(con, path):
    rows = [json.loads(r[0]) for r in con.execute("SELECT payload FROM articles")]
    rows.sort(key=lambda r: r.get("published") or 0, reverse=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    by = {}
    for r in rows:
        by[r["source"]] = by.get(r["source"], 0) + 1
    print(f"\n>> {len(rows)} articles -> {path}")
    for k, v in sorted(by.items(), key=lambda x: -x[1]):
        print(f"     {k:<16} {v}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outlet", action="append")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--adapter", choices=["wp", "sitemap"])
    ap.add_argument("--start", default="2023-01-01")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--out", default=str(RAW / "multi_news.csv"))
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    if a.list:
        for k, v in OUTLETS.items():
            print(f"  {k:<14} {v['adapter']:<8} {v['base']}")
        return

    names = list(OUTLETS) if a.all else (a.outlet or ["deshdoot"])
    con = init_db()
    if not HAS_TRAF:
        print("! pip install trafilatura  (sitemap adapter needs it)\n")

    total = 0
    for n in names:
        if n not in OUTLETS:
            print(f"unknown outlet {n!r}; --list to see options")
            continue
        cfg = OUTLETS[n]
        adapter = a.adapter or cfg["adapter"]
        print(f"\n=== {n}  [{adapter}]  {cfg['base']}", flush=True)
        try:
            if adapter == "wp":
                total += adapter_wp(con, n, cfg["base"], a.start, a.end, a.limit)
            else:
                total += adapter_sitemap(con, n, cfg["base"], a.start, a.end, a.limit)
        except KeyboardInterrupt:
            print("\n-- interrupted, flushing --")
            break
        except Exception as e:
            print(f"   !! {n} failed: {e.__class__.__name__}: {e}")

    dump(con, a.out)
    print(f"   kept {total} this run")


if __name__ == "__main__":
    main()