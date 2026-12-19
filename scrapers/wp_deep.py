#!/usr/bin/env python3
"""
wp_deep.py — high-recall WordPress scraper.

WHY: free-text ?search= only matches title+content, so a post tagged सिंहस्थ
whose body never spells out कुंभ is invisible. And WP hosts often refuse
page > N, which looks identical to "no more results" and silently truncates.

THIS FIXES BOTH:
  1. Discovers tag + category IDs matching your keywords, then enumerates
     EVERY post under them (?tags=123) — no keyword guessing.
  2. Reads X-WP-Total up front. If the result set is bigger than the host will
     paginate, it slices the query into monthly date windows so each slice
     stays under the ceiling. Nothing gets silently dropped.
  3. Reports, per query, how many the API claims vs how many we actually got.

    python scrapers/wp_deep.py https://www.deshdoot.com
    python scrapers/wp_deep.py https://www.deshdoot.com --start 2023-01-01

Writes the same 13-column schema as the other scrapers, and shares
data/state/multi_state.sqlite so it will not re-fetch what you already have.
"""

import argparse
import csv
import hashlib
import html as htmlmod
import json
import random
import re
import sqlite3
import sys
import time
import warnings
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

warnings.filterwarnings("ignore")

DB = None       # set below, once paths.py is importable
H = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
     "Accept-Language": "mr,en-IN;q=0.9"}
TIMEOUT = 30
DELAY = (0.8, 1.6)
MIN_BODY = 250
PER_PAGE = 100
PAGE_CAP = 30          # stop and switch to date-slicing beyond this

# Taxonomy names worth enumerating wholesale. Deliberately NOT "नाशिक" or
# "महापालिका": on a statewide paper those are desk names, not topics. Loksatta's
# नाशिक category holds 21,249 posts, and enumerating it stored the entire Nashik
# city desk -- beef seizures, drownings, MBBS admissions -- at 4% on-topic.
# Nashik-area coverage is reached through SEARCH_TERMS instead, where the term
# bounds the result set. Deshdoot, whose tags are true topic tags, ran at 88%.
TAG_QUERIES = ["कुंभ", "कुंभमेळा", "सिंहस्थ", "साधुग्राम", "आखाडा", "पर्वणी",
               "त्र्यंबकेश्वर", "गोदावरी",
               "kumbh", "simhastha", "sadhugram", "akhara"]

# A taxonomy bigger than this is a section, not a subject, whatever it is
# called. Measured: Deshdoot's real kumbh tags top out in the low hundreds.
MAX_TAX_POSTS = 1500

SEARCH_TERMS = ["कुंभ", "सिंहस्थ", "साधुग्राम", "त्र्यंबकेश्वर", "गोदावरी",
                "पर्वणी", "आखाडा", "शाहीस्नान", "भूसंपादन", "रिंगरोड",
                "kumbh", "simhastha", "sadhugram", "nashik kumbh", "akhara"]

# The shared vocabulary lives one directory up. This file is run as a script
# (`python scrapers/wp_deep.py <base>`), not imported as part of a package, so
# the parent has to go on sys.path explicitly.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kumbh_terms import CORE_KW, GEO_KW, IMPACT_KW, classify, hits, strip_read_rails  # noqa: E402,F401
from paths import RAW, STATE  # noqa: E402
from scrapers.translator import translate_text  # noqa: E402

DB = STATE / "multi_state.sqlite"
CONTENT_TYPE = "news"   # set from --content-type; blogs run through this crawler too

S = requests.Session()
S.headers.update(H)


def get(url, params=None, retries=3):
    for i in range(retries):
        try:
            r = S.get(url, params=params, timeout=TIMEOUT)
            if r.status_code == 200:
                # Also override a *declared* latin-1/ascii: it is nearly
                # always a CMS default rather than a fact, and decoding UTF-8
                # bytes as latin-1 turns every ° into Â° and mangles Devanagari.
                _declared = "charset" in r.headers.get("content-type", "").lower()
                if not _declared or (r.encoding or "").lower() in (
                        "iso-8859-1", "latin-1", "ascii", ""):
                    r.encoding = r.apparent_encoding or "utf-8"
                return r
            if r.status_code in (400, 404, 410):
                return r          # caller inspects; 400 = past page ceiling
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


# hits() and classify() now come from kumbh_terms (imported above). The
# zodiac veto that used to live here is generalised there: it also covers
# कृषी कुंभ (an agri expo), कुंभे (a hydro project) and कुंभार (a surname),
# and it never overrides an unambiguous event term.


def strip_html(raw):
    if not raw:
        return ""
    s = BeautifulSoup(raw, "lxml")
    for b in s(["script", "style", "figure", "figcaption", "aside", "iframe"]):
        b.decompose()
    return re.sub(r"\n{3,}", "\n\n", htmlmod.unescape(s.get_text("\n", strip=True))).strip()


def to_ms(v):
    if not v:
        return ""
    s = str(v).strip().replace("Z", "+0000")
    for f in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(s, f).timestamp() * 1000)
        except ValueError:
            continue
    return ""


def init_db(path=DB):
    # busy_timeout so a second outlet running against the same file waits for
    # the lock instead of dying on "database is locked" mid-run.
    con = sqlite3.connect(path, timeout=30)
    con.execute("PRAGMA busy_timeout=30000")
    con.execute("CREATE TABLE IF NOT EXISTS seen (url TEXT PRIMARY KEY, status TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS articles (url TEXT PRIMARY KEY, payload TEXT)")
    con.commit()
    return con


def months(a, b):
    cur = a.replace(day=1)
    while cur <= b:
        nxt = (cur.replace(day=28) + timedelta(days=8)).replace(day=1)
        yield cur, min(nxt - timedelta(days=1), b)
        cur = nxt


def discover_taxonomies(base):
    """Find tag/category IDs worth enumerating."""
    found = []
    for kind in ("tags", "categories"):
        seen_ids = set()
        for q in TAG_QUERIES:
            r = get(urljoin(base, f"/wp-json/wp/v2/{kind}"),
                    {"search": q, "per_page": 50})
            nap()
            if r is None or r.status_code != 200:
                continue
            try:
                items = r.json()
            except json.JSONDecodeError:
                continue
            if not isinstance(items, list):
                continue
            for it in items:
                tid, cnt = it.get("id"), it.get("count", 0)
                if tid in seen_ids or cnt < 3:
                    continue
                seen_ids.add(tid)
                if cnt > MAX_TAX_POSTS:
                    print(f"   skip {kind[:3]} {it.get('name','')[:28]!r} "
                          f"({cnt} posts) - a section, not a subject", flush=True)
                    continue
                found.append((kind, tid, it.get("name", ""), cnt))
    found.sort(key=lambda x: -x[3])
    return found


def fetch_page(base, params):
    r = get(urljoin(base, "/wp-json/wp/v2/posts"), params)
    nap()
    if r is None:
        return None, 0
    if r.status_code != 200:
        return None, 0
    total = int(r.headers.get("X-WP-Total", 0) or 0)
    try:
        posts = r.json()
    except json.JSONDecodeError:
        return None, total
    return (posts if isinstance(posts, list) else None), total


def store(con, base_name, posts, stats):
    kept = 0
    for p in posts:
        url = p.get("link", "")
        if not url:
            continue
        if con.execute("SELECT 1 FROM seen WHERE url=?", (url,)).fetchone():
            stats["dupe"] += 1
            continue
        title = strip_html((p.get("title") or {}).get("rendered", ""))
        body = strip_read_rails(strip_html((p.get("content") or {}).get("rendered", "")))
        exc = strip_html((p.get("excerpt") or {}).get("rendered", ""))
        ok, tier, kw = classify(f"{title} {exc} {body[:4000]} {url}", headline=title)
        if not ok or len(body) < MIN_BODY:
            con.execute("INSERT OR REPLACE INTO seen VALUES (?,?)", (url, "irrelevant"))
            stats["rejected"] += 1
            continue
        sid = hashlib.md5(url.encode()).hexdigest()[:12]
        h_en = translate_text(title)
        sub_en = translate_text(exc) if exc else ""
        rec = {"headline_en": h_en, "headline": title, "url": url,
               "published": to_ms(p.get("date_gmt") or p.get("date")),
               "published_iso": p.get("date_gmt") or p.get("date") or "",
               "author": "", "subheadline_en": sub_en, "subheadline": exc,
               "story_id": sid, "content_id": sid,
               "source": base_name, "body": body, "body_chars": len(body),
               "matched_keywords": "|".join(sorted(set(kw))[:12]),
               "is_kumbh_related": tier, "content_type": CONTENT_TYPE}
        con.execute("INSERT OR REPLACE INTO articles VALUES (?,?)",
                    (url, json.dumps(rec, ensure_ascii=False)))
        con.execute("INSERT OR REPLACE INTO seen VALUES (?,?)", (url, "ok"))
        kept += 1
        stats["kept"] += 1
    con.commit()
    return kept


def run_query(con, name, base, label, qparams, start, end, stats):
    """Paginate one query; slice by month if it exceeds the host's page cap."""
    probe = dict(qparams, per_page=1)
    _, total = fetch_page(base, probe)
    if not total:
        return
    print(f"  {label:<34} API says {total}", flush=True)

    windows = [(start, end)]
    if total > PER_PAGE * PAGE_CAP:
        windows = list(months(start, end))
        print(f"     large set -> slicing into {len(windows)} monthly windows", flush=True)

    got = 0
    for a, b in windows:
        page = 1
        while page <= PAGE_CAP:
            params = dict(qparams, per_page=PER_PAGE, page=page,
                          orderby="date", order="desc",
                          after=f"{a.isoformat()}T00:00:00",
                          before=f"{b.isoformat()}T23:59:59")
            posts, _ = fetch_page(base, params)
            if not posts:
                break
            got += len(posts)
            k = store(con, name, posts, stats)
            if k:
                print(f"     {a:%Y-%m} p{page}: +{k} new", flush=True)
            if len(posts) < PER_PAGE:
                break
            page += 1
        if page > PAGE_CAP and len(windows) == 1:
            print("     !! hit page cap on an unsliced query - rerun with slicing",
                  flush=True)
    print(f"  {label:<34} retrieved {got}", flush=True)


FIELDS = ["headline", "url", "published", "published_iso", "author", "subheadline",
          "story_id", "content_id", "source", "body", "body_chars",
          "matched_keywords", "is_kumbh_related", "content_type"]


def dump(con, path):
    rows = [json.loads(r[0]) for r in con.execute("SELECT payload FROM articles")]
    rows.sort(key=lambda r: r.get("published") or 0, reverse=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"\n>> {len(rows)} total articles -> {path}")
    by = {}
    for r in rows:
        by[r["source"]] = by.get(r["source"], 0) + 1
    for k, v in sorted(by.items(), key=lambda x: -x[1]):
        print(f"     {k:<16} {v}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--name", default=None)
    ap.add_argument("--start", default="2022-01-01")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--out", default=str(RAW / "multi_news.csv"))
    ap.add_argument("--db", default=str(DB),
                    help="state file; use a separate one to run outlets concurrently")
    ap.add_argument("--skip-search", action="store_true",
                    help="tags/categories only, no free-text queries. Required for "
                         "hosts that ignore ?search= and would otherwise return "
                         "their entire archive for every term (navarashtra).")
    ap.add_argument("--content-type", default="news", choices=["news", "blog", "magazine", "web", "official"])
    a = ap.parse_args()
    global CONTENT_TYPE
    CONTENT_TYPE = a.content_type

    base = a.base.rstrip("/")
    name = a.name or re.sub(r"^www\.|\..*$", "", base.split("//")[-1])
    start = datetime.strptime(a.start, "%Y-%m-%d").date()
    end = datetime.strptime(a.end, "%Y-%m-%d").date()

    con = init_db(a.db)
    before = con.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    stats = {"kept": 0, "rejected": 0, "dupe": 0}

    print(f"=== {name}  {base}\nalready have {before} articles\n")
    print("discovering tags + categories ...", flush=True)
    taxes = discover_taxonomies(base)
    if taxes:
        print(f"found {len(taxes)} taxonomies worth enumerating:")
        for kind, tid, nm, cnt in taxes[:25]:
            print(f"   {kind[:3]} id={tid:<7} count={cnt:<6} {nm[:40]}")
    else:
        print("   none found (site may not expose taxonomy endpoints)")

    try:
        total = len(taxes) + (0 if a.skip_search else len(SEARCH_TERMS))
        for i, (kind, tid, nm, cnt) in enumerate(taxes):
            print(f"PROGRESS {i}/{total} queries", flush=True)
            run_query(con, name, base, f"{kind}:{nm[:24]}", {kind: tid},
                      start, end, stats)
        if not a.skip_search:
            for i, t in enumerate(SEARCH_TERMS, len(taxes)):
                print(f"PROGRESS {i}/{total} queries", flush=True)
                run_query(con, name, base, f"search:{t}", {"search": t},
                          start, end, stats)
    except KeyboardInterrupt:
        print("\n-- interrupted, flushing --")

    dump(con, a.out)
    after = con.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    print(f"\n   new this run: {after - before}   "
          f"(kept {stats['kept']}, rejected {stats['rejected']}, "
          f"already had {stats['dupe']})")


if __name__ == "__main__":
    main()
