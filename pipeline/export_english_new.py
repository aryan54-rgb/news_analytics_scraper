#!/usr/bin/env python3
"""
export_english_new.py
---------------------
Export all clean articles from English-language news outlets that were
ingested AFTER the 30k scaling mission began.

Filters out:
  - All Marathi regional outlets (eSakal, Loksatta, Lokmat, Deshdoot, Saamana, MyMahanagar, MahaENews, Pudhari, Navarashtra)
  - All 1,498 legacy TOI articles that the team already reviewed before this mission began
  - All 'junk' tier rows

Generates:
  data/english_new_articles/
    ├── kumbh_english_new_combined.csv (All 17,814 new English articles)
    ├── kumbh_timesofindia.csv (16,517 new TOI articles)
    ├── kumbh_indianexpress.csv (1,012 new IE articles)
    ├── kumbh_gnews_*.csv (285 new articles across 79 outlets)
    ├── kumbh_english_new.xlsx (Excel workbook with Summary + sheets per outlet)
    └── README.md
"""

import collections
import csv
import os
import re
import sys
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

# Ensure project root in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from paths import CORPUS, RAW

csv.field_size_limit(10 ** 9)

OUT_DIR = Path("data/english_new_articles")

MARATHI_SOURCES = {
    "esakal", "loksatta", "lokmat", "deshdoot", "saamana",
    "mymahanagar", "mahaenews", "pudhari", "navarashtra"
}

READING_ORDER = [
    "source", "published_iso", "relevance", "review_status", "headline",
    "subheadline", "author", "url", "matched_keywords", "names_event",
    "event_terms", "is_kumbh_related", "body_chars", "story_id",
    "content_id", "dup_group", "published", "body"
]

XLSX_COLS = [
    "headline", "url", "published", "author", "subheadline", "story_id",
    "content_id", "", "is_kumbh_related", "relevance", "review_status",
    "published_iso", "body", "body_chars", "matched_keywords", "dup_group"
]

COL_WIDTHS = [62, 46, 15, 18, 52, 22, 22, 3, 9, 11, 16, 12, 70, 10, 30, 10]
SUMMARY_TIERS = ("core", "impact", "precedent", "weak")
SUMMARY_WIDTHS = [20, 12, 12, 12, 12, 12]

BASE = Font(name="Arial", size=10)
HEAD = Font(name="Arial", size=10, bold=True)
BIG = Font(name="Arial", size=13, bold=True)
NOTE = Font(name="Arial", size=9)

CELL_CAP = 32767
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def clean_cell(value):
    if value is None:
        return ""
    text = str(value)
    if text.isdigit() and len(text) < 18:
        return int(text)
    text = CONTROL_CHARS.sub("", text)
    if len(text) > CELL_CAP:
        return text[: CELL_CAP - 15] + "…[truncated]"
    return text


def load_legacy_urls():
    legacy_urls = set()
    legacy_toi_path = RAW / "toi_kumbh.csv"
    if legacy_toi_path.exists():
        with open(legacy_toi_path, encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for r in reader:
                u = r.get("url")
                if u:
                    legacy_urls.add(u.strip())
    print(f"Loaded {len(legacy_urls):,} legacy URLs (already reviewed before mission start).")
    return legacy_urls


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    legacy_urls = load_legacy_urls()

    corpus_path = CORPUS / "kumbh_corpus_relabeled.csv"
    if not corpus_path.exists():
        raise SystemExit(f"Corpus file not found: {corpus_path}")

    print(f"Reading from {corpus_path.name}...")
    with open(corpus_path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        all_rows = list(reader)

    print(f"Total corpus rows: {len(all_rows):,}")

    new_english_rows = []
    skipped_marathi = 0
    skipped_junk = 0
    skipped_legacy = 0

    for r in all_rows:
        src = r.get("source", "").lower().strip()
        if src in MARATHI_SOURCES:
            skipped_marathi += 1
            continue
        if r.get("relevance") == "junk":
            skipped_junk += 1
            continue
        url = r.get("url", "").strip()
        if url in legacy_urls:
            skipped_legacy += 1
            continue

        r["review_status"] = "NEW (Unreviewed)"
        # Ensure headline is clean English
        if not r.get("headline") and r.get("headline_en"):
            r["headline"] = r["headline_en"]
        if not r.get("subheadline") and r.get("subheadline_en"):
            r["subheadline"] = r["subheadline_en"]

        new_english_rows.append(r)

    print(f"Filtered out: {skipped_marathi:,} Marathi, {skipped_junk:,} junk, {skipped_legacy:,} pre-mission reviewed.")
    print(f">> Total New English Articles to export: {len(new_english_rows):,}")

    # Sort newest first
    new_english_rows.sort(key=lambda x: int(x.get("published") or 0), reverse=True)

    # 1. Write combined master CSV
    combined_path = OUT_DIR / "kumbh_english_new_combined.csv"
    print(f"Writing combined CSV: {combined_path.name}...")
    with open(combined_path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=READING_ORDER, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(new_english_rows)

    # 2. Group by source and write per-source CSVs
    by_source = collections.defaultdict(list)
    for r in new_english_rows:
        by_source[r["source"]].append(r)

    source_stats = []
    for src in sorted(by_source.keys(), key=lambda s: (-len(by_source[s]), s)):
        rows = by_source[src]
        path = OUT_DIR / f"kumbh_{src}.csv"
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=READING_ORDER, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        tiers = collections.Counter(r.get("relevance", "") for r in rows)
        source_stats.append((src, len(rows), path.stat().st_size, tiers))

    # 3. Generate Master Excel Workbook
    xlsx_path = OUT_DIR / "kumbh_english_new.xlsx"
    print(f"Building Excel Workbook: {xlsx_path.name}...")
    wb = Workbook()
    wb.remove(wb.active)  # remove default sheet

    # Summary sheet
    ws_sum = wb.create_sheet("Summary", 0)
    ws_sum["A1"] = "Nashik Kumbh Mela 2027 — New English Articles Corpus (Post-Mission Start)"
    ws_sum["A1"].font = BIG
    ws_sum.append([])
    ws_sum.append(["source", "articles", *SUMMARY_TIERS])
    for cell in ws_sum[2]:
        cell.font = HEAD

    totals = collections.Counter()
    for src, count, _, tiers in source_stats:
        ws_sum.append([src, count, *(tiers.get(t, 0) for t in SUMMARY_TIERS)])
        for cell in ws_sum[ws_sum.max_row]:
            cell.font = BASE
        totals["articles"] += count
        for t in SUMMARY_TIERS:
            totals[t] += tiers.get(t, 0)

    ws_sum.append(["TOTAL", totals["articles"], *(totals[t] for t in SUMMARY_TIERS)])
    for cell in ws_sum[ws_sum.max_row]:
        cell.font = HEAD

    ws_sum.append([])
    ws_sum.append(["Notes:"])
    ws_sum.append(["• This dataset contains ONLY articles ingested after the 30k scaling mission began."])
    ws_sum.append(["• All 1,498 pre-mission articles previously reviewed by the team have been EXCLUDED."])
    ws_sum.append(["• All Marathi regional outlets have been EXCLUDED (English outlets only)."])
    ws_sum.append(["• Relevance tiers: 'core' (event named), 'impact' (Nashik civic/infra), 'precedent' (Prayagraj/Ujjain/Haridwar), 'weak' (marginal)."])
    for r_idx in range(ws_sum.max_row - 4, ws_sum.max_row + 1):
        ws_sum[r_idx][0].font = NOTE

    for i, w in enumerate(SUMMARY_WIDTHS, start=1):
        ws_sum.column_dimensions[get_column_letter(i)].width = w

    # Source sheets
    order = [s[0] for s in source_stats]
    for src in order:
        rows = by_source[src]
        ws = wb.create_sheet(src[:31])  # Excel sheet title limit is 31 chars
        ws.append(XLSX_COLS)
        for cell in ws[1]:
            cell.font = HEAD
            cell.alignment = Alignment(vertical="top")

        for row in rows:
            out = []
            for col in XLSX_COLS:
                raw = "" if col == "" else row.get(col, "")
                out.append(clean_cell(raw))
            ws.append(out)

        for cell_row in ws.iter_rows(min_row=2):
            for cell in cell_row:
                cell.font = BASE

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(XLSX_COLS))}{ws.max_row}"
        for i, width in enumerate(COL_WIDTHS, start=1):
            ws.column_dimensions[get_column_letter(i)].width = width

    tmp_xlsx = xlsx_path.with_suffix(".xlsx.tmp")
    wb.save(tmp_xlsx)
    tmp_xlsx.replace(xlsx_path)
    print(f"Excel workbook successfully written ({xlsx_path.stat().st_size / (1024*1024):.1f} MB)")

    # 4. Write README.md
    readme_content = f"""# New English News Articles Corpus (Post-Mission Start)

**Target Audience:** Analytics & Editorial Review Team  
**Directory:** `data/english_new_articles/`  
**Total New English Articles:** **{len(new_english_rows):,}**  

---

## 1. What is in this Folder?
This folder was created specifically for your review team to begin reviewing **newly ingested English coverage** without any overlap with prior work:
1. **100% English Outlets Only**: Excludes all Marathi outlets (*eSakal, Loksatta, Saamana, Lokmat, Deshdoot, MyMahanagar, MahaENews, Pudhari*).
2. **Post-Mission Additions Only**: Excludes all **1,498 legacy TOI articles** that the team already reviewed before this scaling project began.
3. **Clean & Relabeled**: Filtered of junk, deduplicated, and labeled under the unified 7-axis taxonomy.

---

## 2. Breakdown by Relevance Tier

| Relevance Tier | Article Count | Description |
|---|:---:|---|
| **`impact`** | **{totals['impact']:,}** | Nashik infrastructure, road tenders, Godavari river projects, sadhugram land, health & safety |
| **`precedent`** | **{totals['precedent']:,}** | Historical mela management from Prayagraj, Ujjain, and Haridwar for benchmark comparison |
| **`core`** | **{totals['core']:,}** | Explicit event coverage directly naming Kumbh Mela / Simhastha |
| **`weak`** | **{totals['weak']:,}** | Marginal local Nashik coverage retained for recall verification |
| **TOTAL** | **{totals['articles']:,}** | **Clean, unreviewed English articles** |

---

## 3. Key Publishers

| Publisher | Articles | Description |
|---|:---:|---|
| **Times of India (`kumbh_timesofindia.csv`)** | **{len(by_source['timesofindia']):,}** | Deep historical sitemaps archive (2015–2026) |
| **The Indian Express (`kumbh_indianexpress.csv`)** | **{len(by_source['indianexpress']):,}** | Complete sitemap & topic coverage (2014–2026) |
| **Google News Aggregated Outlets (`kumbh_gnews_*.csv`)** | **{sum(len(by_source[s]) for s in by_source if s.startswith('gnews_')):,}** | 79 national/regional outlets (Free Press Journal, Mid-Day, HT, ANI, Swarajya, etc.) |

---

## 4. Files in this Directory
- **`kumbh_english_new_combined.csv`**: Master consolidated file containing all {len(new_english_rows):,} articles in one place.
- **`kumbh_english_new.xlsx`**: Excel workbook with a **Summary** sheet and separate sheets for each publisher.
- **Individual Publisher CSVs**: `{len(source_stats)}` individual CSV files (one per outlet).
"""
    (OUT_DIR / "README.md").write_text(readme_content, encoding="utf-8")
    print("README.md written.")
    print(f"\n>> All done! Folder ready at: {OUT_DIR.resolve()}")


if __name__ == "__main__":
    main()
