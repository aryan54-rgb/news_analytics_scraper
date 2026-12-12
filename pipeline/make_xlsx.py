#!/usr/bin/env python3
"""Build kumbh_articles.xlsx from the labelled corpus: a Summary sheet plus one
sheet per source.

WHY THIS FILE EXISTS: the workbook was here before this script was. It had been
built by hand, or by something that was not kept, so the corpus and the Excel
copy could drift with nothing to bring them back into line. This reproduces the
workbook exactly as it stood -- same sheets, same column order, same widths --
so "regenerate it" is a command rather than an afternoon.

Two things about the layout are inherited, not chosen, and are kept on purpose
so the file stays a drop-in replacement for anyone with saved filters or
column-letter formulas:

  * Column H has a blank header and is empty in every sheet. It is where
    `source` would go, and the sheet name already says that. Dropping it would
    shift eight columns left.
  * The workbook carries three fewer columns than the corpus: `source`,
    `names_event` and `event_terms` are not in it.

The workbook is written into data/datasets/ alongside the per-source CSVs
export_datasets.py cuts, so the whole upload set is one folder and the two views
of the corpus cannot drift apart.

All corpus publishers, including Pudhari, are included by default. Legacy raw
CSVs are only appended with --include-legacy-raw, and a source already in the
corpus is never appended again. Translation columns are retained when present.

    python make_xlsx.py
    python make_xlsx.py --exclude pudhari         # explicitly omit one publisher
    python make_xlsx.py --out kumbh_articles.xlsx
"""

import argparse
import collections
import csv
import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

import sys

# This file sits in pipeline/; paths.py lives in the project root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from paths import CORPUS, DATASETS, RAW  # noqa: E402

# Bodies are full article text; the default 128 KB field cap rejects them.
csv.field_size_limit(10 ** 9)

# Sources whose rows live outside the corpus, each a CSV in the corpus schema.
# Lives in data/raw/: it is a scraper output that never went through
# build_corpus, not a corpus split.
EXTRA_SOURCE_CSVS = ("kumbh_pudhari.csv",)

# The workbook's column order, which is not the corpus's. "" is the blank
# column described above; it is written empty and kept for stable references.
#
# The two _en columns are appended rather than placed next to the Marathi they
# translate, for the same reason column H is still here: anyone with a saved
# filter or a column-letter formula keeps it. They are blank until
# translate_corpus.py has run, and load_rows uses .get so that costs nothing.
XLSX_COLS = [
    "headline", "url", "published", "author", "subheadline", "story_id",
    "content_id", "", "is_kumbh_related", "relevance", "published_iso",
    "body", "body_chars", "matched_keywords", "dup_group",
    "headline_en", "subheadline_en", "body_en", "translation_status",
    "quality_flags", "translation_model", "translated_at",
    "headline_translation_status", "body_en_has_devanagari", "translation_source_matches",
]

# Measured off the workbook as it stood, so the regenerated file opens the same.
COL_WIDTHS = [62, 46, 15, 18, 52, 22, 22, 3, 9, 11, 12, 70, 10, 30, 10, 62, 52,
              70, 22, 36, 44, 28, 27, 25, 26]

SUMMARY_TIERS = ("core", "impact", "precedent", "weak", "junk")
SUMMARY_WIDTHS = [32, 12, 12, 12, 12, 12, 12, 19, 19, 19, 19, 25]

TITLE = "Nashik Kumbh Mela 2027 — scraped article corpus"
NOTES = (
    "Analysis set = core + impact. 'precedent' is other Kumbh melas (Prayagraj "
    "etc), useful as background but not Nashik coverage. 'weak' retained "
    "for recall checks. Junk is excluded by default.",
    "Original text is preserved. English bodies are machine translations; "
    "quality flags and unresolved headline statuses are retained.",
    "SOURCE_CHANGED means the stored translation input differs from the current "
    "source. These translations are retained for review. COMPLETED is processing status, not a quality guarantee.",
    "Excel cells are limited to 32,767 characters. Truncated cells are marked; "
    "the corresponding CSV text is complete.",
)

BASE = Font(name="Arial", size=10)
HEAD = Font(name="Arial", size=10, bold=True)
BIG = Font(name="Arial", size=13, bold=True)
NOTE = Font(name="Arial", size=9)

# Excel rejects a cell over this, and openpyxl rejects the C0 control codes
# that survive in scraped HTML. Neither shows up until the write fails.
CELL_CAP = 32767
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def load_rows(corpus_path, include_legacy_raw=False):
    """Every row the workbook covers, grouped by source, newest first."""
    by_source = collections.defaultdict(list)

    with open(corpus_path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            by_source[row["source"]].append(row)

    corpus_sources = set(by_source)
    for name in (EXTRA_SOURCE_CSVS if include_legacy_raw else ()):
        path = RAW / name
        if not path.exists():
            print(f"   note: {name} not found, skipping that source")
            continue
        with open(path, encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                if row["source"] in corpus_sources:
                    continue
                by_source[row["source"]].append(row)

    for rows in by_source.values():
        # The corpus already arrives newest-first; sorting makes that a
        # property of this script rather than of whatever wrote the CSV.
        rows.sort(key=lambda r: int(r["published"] or 0), reverse=True)
    return by_source


def clean(value):
    """A cell openpyxl will accept, as a number where the column is numeric."""
    if value is None:
        return ""
    text = str(value)
    if text.isdigit() and len(text) < 18:
        return int(text)
    text = CONTROL_CHARS.sub("", text)
    if len(text) > CELL_CAP:
        return text[: CELL_CAP - 15] + "…[truncated]"
    return text


def write_source_sheet(wb, source, rows):
    # Excel rejects []:*?/\ and >31 chars in sheet names; a gnews source is
    # literally "gnews_https://mega", as export_datasets also had to handle.
    ws = wb.create_sheet(re.sub(r"[\[\]:*?/\\]+", "_", source)[:31])
    ws.append([c for c in XLSX_COLS])
    for cell in ws[1]:
        cell.font = HEAD
        cell.alignment = Alignment(vertical="top")

    truncated = 0
    for row in rows:
        out = []
        for col in XLSX_COLS:
            raw = "" if col == "" else row.get(col, "")
            value = clean(raw)
            if isinstance(value, str) and value.endswith("…[truncated]"):
                truncated += 1
            out.append(value)
        ws.append(out)

    for cell_row in ws.iter_rows(min_row=2):
        for cell in cell_row:
            if cell.data_type == "f":
                cell.data_type = "s"  # Scraped text is never a workbook formula.
            cell.font = BASE

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(XLSX_COLS))}{ws.max_row}"
    for i, width in enumerate(COL_WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width
    return truncated


def write_summary(wb, by_source, order):
    ws = wb.create_sheet("Summary", 0)
    ws["A1"] = TITLE
    ws["A1"].font = BIG

    ws.append([])
    extra_keys = ("translated", "native", "unavailable", "residual", "headline_missing")
    ws.append(["source", "articles", *SUMMARY_TIERS, "Bodies translated", "English originals",
               "Unavailable bodies", "Residual script", "Headlines unresolved"])
    for cell in ws[3]:
        cell.font = HEAD

    totals = collections.Counter()
    for source in order:
        rows = by_source[source]
        counts = collections.Counter(r.get("relevance", "") for r in rows)
        extras = {
            "translated": sum(r.get("translation_status") == "COMPLETED" for r in rows),
            "native": sum(r.get("translation_status") == "NOT_REQUIRED" for r in rows),
            "unavailable": sum(r.get("translation_status") not in ("COMPLETED", "NOT_REQUIRED") for r in rows),
            "residual": sum(r.get("body_en_has_devanagari") == "YES" for r in rows),
            "headline_missing": sum(r.get("headline_translation_status") == "NEEDS_TRANSLATION" for r in rows),
        }
        ws.append([source, len(rows), *(counts.get(t, 0) for t in SUMMARY_TIERS),
                   *(extras[k] for k in extra_keys)])
        for cell in ws[ws.max_row]:
            cell.font = BASE
        totals["articles"] += len(rows)
        for tier in SUMMARY_TIERS:
            totals[tier] += counts.get(tier, 0)
        totals.update(extras)

    ws.append(["TOTAL", totals["articles"], *(totals[t] for t in SUMMARY_TIERS),
               *(totals[k] for k in extra_keys)])
    for cell in ws[ws.max_row]:
        cell.font = HEAD

    ws.append([])
    for note in NOTES:
        # The pudhari footnote explains a sheet that is not always here.
        if "pudhari" in note and "pudhari" not in order:
            continue
        ws.append([note])
        ws[ws.max_row][0].font = NOTE

    for i, width in enumerate(SUMMARY_WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width
    return totals


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--in", dest="src", default="kumbh_corpus_relabeled.csv")
    ap.add_argument("--out", dest="dst", default=str(DATASETS / "kumbh_articles.xlsx"))
    ap.add_argument(
        "--exclude", nargs="*", default=[],
        help="source slugs to leave out (default: keep all corpus publishers)",
    )
    ap.add_argument(
        "--keep-junk", action="store_true",
        help="keep relevance=junk rows (off by default, matching the CSVs)",
    )
    ap.add_argument("--include-legacy-raw", action="store_true",
                    help="append raw publishers absent from the corpus (off by default)")
    args = ap.parse_args()

    by_source = load_rows(CORPUS / args.src, include_legacy_raw=args.include_legacy_raw)
    if not args.keep_junk:
        dropped = 0
        for source, rows in by_source.items():
            kept = [r for r in rows if r.get("relevance") != "junk"]
            dropped += len(rows) - len(kept)
            by_source[source] = kept
        # kumbh_pudhari.csv predates the relabel and carries no `relevance`
        # column at all, so its rows have no junk label and all survive.
        print(f"   dropped {dropped} junk rows")
    for source in args.exclude:
        if source in by_source:
            print(f"   excluding {source} ({len(by_source.pop(source))} rows)")
    # Biggest source first, which is the order the workbook already used.
    order = sorted(by_source, key=lambda s: (-len(by_source[s]), s))

    wb = Workbook()
    wb.remove(wb.active)

    truncated = 0
    for source in order:
        truncated += write_source_sheet(wb, source, by_source[source])
    totals = write_summary(wb, by_source, order)

    dst = Path(args.dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".xlsx.tmp")
    wb.save(tmp)
    tmp.replace(dst)

    print(f"   sheets: Summary + {len(order)} sources ({', '.join(order)})")
    for source in order:
        print(f"     {source:<14}{len(by_source[source]):>6}")
    print(f"   {'TOTAL':<14}{totals['articles']:>6}")
    print("   tiers: " + "  ".join(f"{t}={totals[t]}" for t in SUMMARY_TIERS))
    if truncated:
        print(f"   {truncated} cells truncated at Excel's {CELL_CAP}-char cap")
    print(f"\n>> {totals['articles']} rows -> {dst.name}")


if __name__ == "__main__":
    main()
