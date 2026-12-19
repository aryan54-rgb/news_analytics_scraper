#!/usr/bin/env python3
"""Fold every scraper's sqlite state into one corpus CSV.

Reads the state files directly rather than the per-scraper CSVs: a CSV is only
written when a run finishes, so a killed or still-running scraper leaves a stale
one, while sqlite is committed per article and always current.

Adds two columns the individual scrapers do not carry:

  names_event  the headline or body contains an unambiguous event term. This is
               the honest relevance signal. `is_kumbh_related` tier 2 means
               "geo word + impact word", which on a city desk matches most local
               news -- see the sweep notes in README. Filter on this column.
  event_terms  which terms fired, so a false positive can be traced.

    python pipeline/build_corpus.py              # -> data/corpus/kumbh_corpus.csv
    python pipeline/build_corpus.py --core-only  # only rows that name the event
"""

import argparse
import csv
import html
import json
import re
import sqlite3
from pathlib import Path

import sys

# This file sits in pipeline/, so the project root -- where kumbh_terms and
# paths live, and one level up from the data -- goes on sys.path explicitly.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from paths import CORPUS, STATE  # noqa: E402

# (state file, table) for every scraper that has run.
#
# Order matters: rows are deduped on url, first file wins. timesofindia_state
# comes before toi_state on purpose -- both collect `timesofindia` and their
# URLs overlap, but the newer scraper strips the "Also Check: Gold Rate in
# Nashik..." SEO rail and cannot emit latin-1 mojibake, so where the two hold
# the same story its copy is the better one.
SOURCES = [
    (STATE / "timesofindia_state.sqlite", "articles"),
    (STATE / "indianexpress_state.sqlite", "articles"),
    (STATE / "esakal_state.sqlite", "articles"),
    (STATE / "pudhari_state.sqlite", "articles"),
    (STATE / "saamtv_state.sqlite", "articles"),
    (STATE / "sarkarnama_state.sqlite", "articles"),
    (STATE / "mt_state.sqlite", "articles"),
    (STATE / "mt_archive_state.sqlite", "articles"),
    (STATE / "news18marathi_state.sqlite", "articles"),
    (STATE / "abpmajha_state.sqlite", "articles"),
    (STATE / "hindustantimes_state.sqlite", "articles"),
    (STATE / "news18_state.sqlite", "articles"),
    (STATE / "lokmattimes_state.sqlite", "articles"),
    (STATE / "tv9marathi_state.sqlite", "articles"),
    (STATE / "punekarnews_state.sqlite", "articles"),
    (STATE / "punemirror_state.sqlite", "articles"),
    (STATE / "urbanacres_state.sqlite", "articles"),
    (STATE / "epunyanagari_state.sqlite", "articles"),
    (STATE / "toi_state.sqlite", "articles"),
    (STATE / "lokmat_state.sqlite", "articles"),
    (STATE / "multi_state.sqlite", "articles"),
    (STATE / "kumbh_wp.sqlite", "articles"),
    # Last on purpose: first file wins on a duplicate URL, and these two hold
    # generic extractions that must lose to any dedicated scraper's copy.
    (STATE / "gnews_state.sqlite", "articles"),
    (STATE / "web_state.sqlite", "articles"),
]

# Event and veto vocabulary come from kumbh_terms so this file cannot drift from
# the scrapers. It previously kept its own EVENT_TERMS list containing bare
# आखाडा, which mislabelled the Loksatta food column as event coverage.
from kumbh_terms import EVENT_KW as EVENT_TERMS
from kumbh_terms import hits, strip_read_rails

FIELDS = ["source", "headline_en", "headline", "url", "published", "published_iso", "author",
          "subheadline_en", "subheadline", "story_id", "content_id", "body", "body_chars",
          "matched_keywords", "is_kumbh_related", "names_event", "event_terms", "content_type"]


# UTF-8 bytes decoded as latin-1. Three signatures, by leading byte:
#   C3 xx -> Ã + Latin-1 supplement  (accented letters)
#   C2 xx -> Â + Latin-1 supplement  (degree, nbsp -- "40Â°C")
#   E2 8x -> â + C1 control          (curly quotes, dashes)
# The first version of this pattern covered only the third, which is why
# five rows of "40Â°C" survived the first repair pass.
MOJIBAKE = re.compile("[\u00c3\u00c2][\u0080-\u00bf]|\u00e2[\u0080-\u009f]")


def fix_mojibake(text):
    """Reverse a latin-1/UTF-8 mix-up, or return the text untouched.

    Strict on both legs on purpose. The 'ignore' variant in probe_sources.py
    silently drops every Devanagari character on the encode step, so a Marathi
    row that merely tripped the signature would come back gutted rather than
    repaired. If the round-trip is not clean, the original is better.
    """
    if not text or not MOJIBAKE.search(text):
        return text
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


# Where a CMS's appended promo block starts; everything from here on is cut.
# esakal-family sites (esakal, saamtv) put a membership pitch and an English
# SEO paragraph after the story -- 18,021 of 18,083 esakal rows carried it on
# 2026-10-14. Saam TV drops the space ("सकाळ+चे"). Pudhari (same CMS)
# appends an app-download pitch instead.
PROMO_START = re.compile(
    r"सकाळ\+\s*चे सदस्य व्हा"
    r"|Read (?:latest )?Marathi news"
    r"|लोकल ते ग्लोबल बातम्यांसाठी डाऊनलोड करा"
    r"|'Pudhari' is excited to announce")
# The "Also Read" link survives as a dangling "हेही वाचा -" once its anchor
# text is gone; it sits at the end, or just before the promo block.
ALSO_READ_TAIL = re.compile(r"[\s.]*हेही वाचा\s*[-:]?[\s.]*$")
# ABP Majha closes with "ही बातमी वाचा:" and a teaser headline. The phrase can
# also open a mid-story aside, so it is only cut in the last 40% of the body.
# It also uses a bare "हेही वाचा" line with the teaser on the next line.
TEASER_TAIL = re.compile(r"ही बातमी (?:पण |ही )?वाचा\s*:"
                         r"|\n[ \t]*हेही वाचा[ \t]*[:-]?[ \t]*\r?\n")


def strip_promo(text):
    """Unescape entities and cut an appended promo block, or return as is."""
    if not text:
        return text
    # The JSON-LD bodies arrive entity-escaped (&#43; &#39;), which would also
    # hide the "+" in the first marker.
    text = html.unescape(text)
    # A match at 0 is a story-less page that is all promo; emptying it is right.
    m = PROMO_START.search(text)
    if m:
        text = text[:m.start()]
    tails = [t.start() for t in TEASER_TAIL.finditer(text) if t.start() > 0.6 * len(text)]
    if tails:
        text = text[:tails[0]]
    return strip_read_rails(ALSO_READ_TAIL.sub("", text.rstrip()).rstrip()).rstrip()


def write_csv(path, rows):
    # utf-8-sig: Excel reads a BOM-less UTF-8 CSV as cp1252 and shows Devanagari
    # as mojibake, which is the same failure this script exists to undo.
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out", default="kumbh_corpus.csv")
    ap.add_argument("--core-only", action="store_true",
                    help="keep only rows whose headline/body names the event")
    ap.add_argument("--split", action="store_true",
                    help="also write one kumbh_<outlet>.csv per source")
    a = ap.parse_args()

    seen, rows = set(), []
    for path, table in SOURCES:
        if not path.exists():
            print(f"  skip (missing) {path.name}")
            continue
        con = sqlite3.connect(path)
        n = dupe = 0
        for (payload,) in con.execute(f"SELECT payload FROM {table}"):
            rec = json.loads(payload)
            rec.setdefault("content_type", "news")
            url = rec.get("url", "")
            if not url or url in seen:
                dupe += 1
                continue
            seen.add(url)

            for field in ("headline", "subheadline", "body"):
                if rec.get(field):
                    rec[field] = fix_mojibake(rec[field])
            # WordPress JSON-LD headlines carry &#8230; and &#8220; as text;
            # strip_promo only unescapes the body.
            for field in ("headline", "subheadline"):
                if rec.get(field):
                    rec[field] = html.unescape(rec[field])
            if rec.get("body"):
                rec["body"] = strip_promo(rec["body"])
                rec["body_chars"] = len(rec["body"])

            text = f"{rec.get('headline','')} {rec.get('body','') or ''}"
            found = hits(text, EVENT_TERMS)
            rec["names_event"] = int(bool(found))
            rec["event_terms"] = "|".join(sorted(set(found))[:8])
            # is_kumbh_related is left exactly as the scraper wrote it. The
            # unified relabel is relabel_corpus.py's job, which needs these
            # original values to print a before/after crosstab.
            rows.append(rec)
            n += 1
        print(f"  {path.name:22} +{n:5} rows ({dupe} dup/skipped)")
        con.close()

    if a.core_only:
        rows = [r for r in rows if r["names_event"]]

    rows.sort(key=lambda r: r.get("published") or 0, reverse=True)
    out = write_csv(CORPUS / a.out, rows)

    core = sum(r["names_event"] for r in rows)
    print(f"\n>> {len(rows)} rows -> {out.name}")
    print(f"   names the event: {core}   context-only: {len(rows) - core}")

    by = {}
    for r in rows:
        s = r.get("source", "?")
        by.setdefault(s, [0, 0])
        by[s][0] += 1
        by[s][1] += r["names_event"]
    print(f"\n   {'source':<16}{'rows':>7}{'names event':>13}")
    for s, (tot, ev) in sorted(by.items(), key=lambda x: -x[1][0]):
        print(f"   {s:<16}{tot:>7}{ev:>13}")

    years = {}
    for r in rows:
        y = (r.get("published_iso") or "?")[:4]
        years[y] = years.get(y, 0) + 1
    print("\n   by year:", dict(sorted(years.items())))

    if a.split:
        per = {}
        for r in rows:
            per.setdefault(r.get("source") or "unknown", []).append(r)
        print(f"\n   per-outlet files:")
        for src, rs in sorted(per.items(), key=lambda x: -len(x[1])):
            # Source names come from --name / the scrapers, but a stray path
            # separator would write outside the directory.
            slug = re.sub(r"[^a-z0-9_-]+", "-", src.lower()).strip("-")
            p = write_csv(CORPUS / f"kumbh_{slug}.csv", rs)
            ev = sum(r["names_event"] for r in rs)
            print(f"     {p.name:<28} {len(rs):>5} rows   {ev:>5} name the event")


if __name__ == "__main__":
    main()
