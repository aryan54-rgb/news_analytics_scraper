#!/usr/bin/env python3
"""Split the labelled corpus into per-source CSVs under data/datasets/, laid out
for reading in Google Sheets rather than for machines.

The per-source CSVs at the top of my_scrper/ are the scrapers' raw output: they
predate relabel_corpus.py, so they carry no `relevance` column and still contain
the junk rows. These are cut from kumbh_corpus_relabeled.csv instead, so what
lands in Drive is the same data the workbook shows.

What "arranged for reading" means here, given a spreadsheet opens on column A:

  * `body` goes last. It averages 2,600 characters and, left in the middle,
    pushes every short column off the screen.
  * The columns you sort and filter on -- source, published_iso, relevance,
    headline -- come first, in that order.
  * `published` (epoch milliseconds) is kept but demoted next to `body`;
    `published_iso` is the same instant and is the one a person can read.
  * story_id and content_id are identical in every row. Both are kept, since
    dropping a column silently is worse than a redundant one, but they sit late.

Nothing is dropped and no value is rewritten -- this is a reordering and a
split, so a row here is the corpus row.

    python pipeline/export_datasets.py
    python pipeline/export_datasets.py --exclude pudhari
"""

import argparse
import csv
import collections
import re
from pathlib import Path

import sys

# This file sits in pipeline/; paths.py lives in the project root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from paths import CORPUS, DATASETS  # noqa: E402

# Bodies are full article text; the default 128 KB field cap rejects them.
csv.field_size_limit(10 ** 9)

# Reading order, widest-use first. Every corpus column appears exactly once.
#
# headline_en sits before headline, not after: 80% of the corpus is Marathi, so
# for most readers the English is the one they scan and the Devanagari is the
# one they check against. Both columns are absent unless translate_corpus.py
# has run, which is why they are tolerated as missing below.
READING_ORDER = [
    "source", "published_iso", "relevance", "headline_en", "headline",
    "subheadline_en", "subheadline",
    "author", "url", "matched_keywords", "names_event", "event_terms", "content_type",
    "is_kumbh_related", "body_chars", "story_id", "content_id", "dup_group",
    "published", "translation_status", "quality_flags", "translation_model",
    "translated_at", "headline_translation_status", "body_en_has_devanagari",
    "translation_source_matches", "body", "body_en",
]

# Columns the corpus only has after an optional stage has run. Absent is fine;
# present-but-unplaced is not, which is what the check below distinguishes.
OPTIONAL = {"headline_en", "subheadline_en", "body_en", "translation_status",
            "quality_flags", "translation_model", "translated_at",
            "headline_translation_status", "body_en_has_devanagari",
            "translation_source_matches"}

README = """data/datasets — Nashik Kumbh Mela 2027 news corpus
==================================================

One CSV per publisher, cut from kumbh_corpus_relabeled.csv.
UTF-8 with BOM, so Devanagari opens correctly in both Excel and Google Sheets.

kumbh_articles.xlsx is the same data as one workbook: a Summary sheet with the
per-source tier counts, then one sheet per publisher. Same rows, same totals --
it is the browsable view, the CSVs are the machine-readable one.

Rows are newest first. Columns are ordered for reading: the ones you sort and
filter on come first, and `body` (the full article text, ~2,600 chars average)
is last so it does not push everything else off the screen.

relevance
  core       names the event outright (kumbhmela / simhastha / kumbh mela)
  impact     a Nashik-area place plus impact evidence, without naming the event
  precedent  a rival host city (Prayagraj, Ujjain, Haridwar) -- background,
             not Nashik coverage
  weak       Nashik-anchored but marginal
  Analysis set = core + impact. Junk rows have been removed.

columns
  source            publisher slug, same as the filename
  published_iso     publication time, ISO-8601 -- the readable one
  relevance         see above
  headline_en       English headline, where available, so the corpus can be
                    scanned. Translated text is
                    machine output, not the publisher's words -- check anything
                    you intend to quote against `headline` beside it. Rows that
                    were English already are copied across unchanged.
  headline          as published
  subheadline_en    machine translation of the standfirst, same caveat
  subheadline       standfirst, where the publisher has one
  author            byline, often blank on wire copy
  url               canonical article URL
  matched_keywords  terms that fired, pipe-separated -- trace a false positive
  names_event       1 when an unambiguous event term appears
  event_terms       which event terms fired
  is_kumbh_related  legacy tier: 1 core, 2 impact, 0 none, -1 vetoed
  body_chars        length of body
  story_id          publisher's id; identical to content_id in every row
  content_id        .
  dup_group         near-duplicate cluster id, blank when not clustered
  published         same instant as published_iso, epoch milliseconds
  body              full article text
  body_en           English body; original English is copied when no translation is needed
  translation_status  COMPLETED, NOT_REQUIRED, MISSING, or SOURCE_CHANGED
  quality_flags     automated translation warnings; COMPLETED does not mean manually validated
  translation_model model provenance, where translated
  translated_at     UTC translation timestamp
  headline_translation_status  TRANSLATED, ORIGINAL_ENGLISH, or NEEDS_TRANSLATION
  body_en_has_devanagari  YES when any Devanagari remains, even below the quality threshold
  translation_source_matches  NO means the current source differs from the translated input
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--in", dest="src", default="kumbh_corpus_relabeled.csv")
    ap.add_argument("--out", dest="dst", default=str(DATASETS))
    ap.add_argument(
        "--exclude", nargs="*", default=[],
        help="source slugs to leave out of the export",
    )
    ap.add_argument(
        "--keep-junk", action="store_true",
        help="keep relevance=junk rows. Off by default: relabel_corpus.py "
             "labels junk rather than deleting it, so the corpus keeps every "
             "row, but what gets published here must not -- the README below "
             "promises junk has been removed.",
    )
    args = ap.parse_args()

    with open(CORPUS / args.src, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        columns = reader.fieldnames
        rows = list(reader)

    missing = [c for c in columns if c not in READING_ORDER]
    unknown = [c for c in READING_ORDER if c not in columns and c not in OPTIONAL]
    if missing or unknown:
        raise SystemExit(
            f"READING_ORDER is out of step with the corpus: "
            f"not placed={missing} not in corpus={unknown}"
        )
    # DictWriter would raise on a fieldname no row has; drop the optional
    # columns from the header when the translate stage has not run.
    order = [c for c in READING_ORDER if c in columns]

    if not args.keep_junk:
        before = len(rows)
        rows = [r for r in rows if r.get("relevance") != "junk"]
        print(f"   dropped {before - len(rows)} junk rows ({len(rows)} kept)")

    by_source = collections.defaultdict(list)
    for row in rows:
        by_source[row["source"]].append(row)

    out_dir = Path(args.dst)
    out_dir.mkdir(exist_ok=True)

    written = []
    for source in sorted(by_source, key=lambda s: (-len(by_source[s]), s)):
        if source in args.exclude:
            print(f"   skipping {source} ({len(by_source[source])} rows)")
            continue
        records = sorted(
            by_source[source], key=lambda r: int(r["published"] or 0), reverse=True
        )
        # gnews labels rows by publisher name, and one publisher's name came
        # through as a bare URL ("https://mega..."); ':' is illegal on Windows.
        path = out_dir / f"kumbh_{re.sub(r'[^A-Za-z0-9_.-]+', '_', source)}.csv"
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=order, extrasaction="ignore")
            w.writeheader()
            w.writerows(records)
        tiers = collections.Counter(r["relevance"] for r in records)
        written.append((source, len(records), path.stat().st_size, tiers))

    (out_dir / "README.txt").write_text(README, encoding="utf-8")

    print(f"\n   {out_dir.name}/")
    total = 0
    for source, n, size, tiers in written:
        total += n
        mix = " ".join(f"{t}={tiers[t]}" for t in ("core", "impact", "precedent", "weak") if tiers[t])
        print(f"     kumbh_{source + '.csv':<22}{n:>6} rows{size / 1e6:>8.1f} MB   {mix}")
    print(f"     {'README.txt':<28}")
    print(f"\n>> {total} rows across {len(written)} files -> {out_dir.name}/")


if __name__ == "__main__":
    main()
