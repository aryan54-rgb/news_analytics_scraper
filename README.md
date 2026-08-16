# Nashik Kumbh Mela 2027 — news corpus

A multi-publisher news corpus about the **Nashik–Trimbakeshwar Simhastha Kumbh
Mela 2027**, in Marathi and English. Each publisher is reached by whichever seam
its site actually exposes — WordPress REST, topic pages, Google News — and every
article is labelled by one shared classifier so relevance means the same thing
across sources.

All counts below are measured from the files as they stand, not estimated.

---

## Getting started

```bash
git clone https://github.com/aryan54-rgb/news_analytics_scraper.git
cd news_analytics_scraper
python -m venv .venv && .venv\Scripts\activate     # Windows
# python3 -m venv .venv && source .venv/bin/activate  # macOS / Linux
pip install -r requirements.txt
python -m pytest test_kumbh_terms.py               # 43 tests, should all pass
```

### Getting the data

**The datasets are not in this repository.** They are full article text from
commercial publishers, which is not ours to redistribute — so this repo holds
the code that produces them, and the CSVs are shared separately (ask Aryan for
the Drive folder).

Two ways to get a corpus locally:

1. **Ask for the data drop.** Unzip it so that `data/` sits beside `scrapers/`
   and `pipeline/`. Everything then works with no scraping.
2. **Build it yourself.** `data/` is created automatically on first run:

   ```bash
   python scrapers/wp_deep.py https://www.deshdoot.com --name deshdoot
   python scrapers/lokmat_kumbh_scraper.py --mode topics
   python pipeline/build_corpus.py
   python pipeline/relabel_corpus.py
   python pipeline/export_datasets.py
   python pipeline/make_xlsx.py
   ```

   A full sweep of every publisher takes several hours. Every scraper is
   resume-safe — Ctrl-C and re-run, and it picks up where it stopped.

Be considerate when scraping: the delays and backoff in these scrapers are
deliberate. Do not remove them to go faster.

---

## Layout

```
my_scrper/
├── kumbh_terms.py        the shared vocabulary and classify(). One rule set.
├── test_kumbh_terms.py   43 tests over that vocabulary
├── paths.py              where data lives; every script imports this
│
├── scrapers/             collection — one publisher, or family, each
│   ├── lokmat_kumbh_scraper.py    Lokmat, via topic pages
│   ├── toi_kumbh_scraper_v2.py    Times of India, via topics + Google News
│   ├── toi_kumbh_scraper.py       superseded v1, kept for its /archivelist/ notes
│   ├── wp_deep.py                 any WordPress outlet, via the REST API
│   ├── probe_sources.py           find out how a new publisher can be reached
│   ├── probe_toi.py               one-off TOI archive probe
│   └── run_outlets.sh             the WordPress sweep, in order
│
├── pipeline/             everything after collection
│   ├── build_corpus.py            fold all scraper state into one corpus
│   ├── relabel_corpus.py          recompute labels under the unified rules
│   ├── export_datasets.py         split into per-publisher published CSVs
│   ├── make_xlsx.py               same data as one browsable workbook
│   ├── repair_encoding.py         undo latin-1/UTF-8 mojibake in a state file
│   └── merge_sources.py           legacy two-file merge
│
├── data/
│   ├── state/            scraper resume state (sqlite) — the source of truth
│   ├── raw/              what each scraper wrote, before merging
│   ├── corpus/           merged across scrapers
│   ├── datasets/         PUBLISHED — hand these out
│   └── archive/          superseded splits and .bak files, kept not deleted
│
├── logs/
└── debug/                saved HTML from probing, for offline re-parsing
```

Scripts are run directly from the project root and resolve their own paths, so
the working directory does not matter:

```bash
python scrapers/lokmat_kumbh_scraper.py --mode topics
python pipeline/build_corpus.py --split
python -m pytest test_kumbh_terms.py
```

---

## The pipeline

```
scrapers/*  ──►  data/state/*.sqlite  ──►  build_corpus.py  ──►  data/corpus/kumbh_corpus.csv
                        │                                                 │
                   data/raw/*.csv                                  relabel_corpus.py
                   (per-scraper                                           │
                    convenience dump)                        kumbh_corpus_relabeled.csv
                                                                          │
                                                   export_datasets.py ────┴──── make_xlsx.py
                                                            │                        │
                                                   data/datasets/*.csv    kumbh_articles.xlsx
```

`build_corpus.py` reads the **sqlite state**, not the raw CSVs: a CSV is only
written when a run finishes, so a killed or still-running scraper leaves a stale
one, while sqlite is committed per article and always current.

---

## Published datasets — `data/datasets/`

One CSV per publisher, cut from `kumbh_corpus_relabeled.csv`. UTF-8 with BOM, so
Devanagari opens correctly in Excel and Google Sheets. Rows newest first.

| Dataset | Rows | Core | Impact | Precedent | Weak | Years | Avg body | Size |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| `kumbh_loksatta.csv` | 3,596 | 1,904 | 963 | 278 | 451 | 2022–2026 | 2,772 | 29.9 MB |
| `kumbh_timesofindia.csv` | 1,498 | 444 | 848 | — | 206 | 2025–2026 | 2,187 | 4.1 MB |
| `kumbh_deshdoot.csv` | 513 | 393 | 79 | 11 | 30 | 2022–2026 | 2,546 | 4.2 MB |
| `kumbh_mymahanagar.csv` | 338 | 228 | 35 | 39 | 36 | 2022–2026 | 2,970 | 3.2 MB |
| `kumbh_saamana.csv` | 338 | 212 | 53 | 33 | 40 | 2025–2026 | 2,247 | 2.5 MB |
| `kumbh_mahaenews.csv` | 237 | 189 | 14 | 29 | 5 | 2022–2026 | 2,509 | 1.9 MB |
| `kumbh_navarashtra.csv` | 1 | — | 1 | — | — | 2026 | 1,906 | <0.1 MB |
| **Total** | **6,521** | **3,370** | **1,993** | **390** | **768** | 2022–2026 | 2,593 | 45.9 MB |

`kumbh_articles.xlsx` (11.8 MB) is the same 6,521 rows as one workbook — a
Summary sheet of per-source tier counts, then one sheet per publisher. It is the
browsable view; the CSVs are the machine-readable one.

**Analysis set = `core` + `impact`** (5,363 rows). `weak` and `precedent` are
kept deliberately but are not Nashik-2027 coverage — see the labels below.

> **Lokmat is not in these files yet.** It was collected after this corpus was
> last built. Re-run `build_corpus.py` → `relabel_corpus.py` → `export_datasets.py`
> to fold in its 962 articles.

### Why navarashtra has one row

Its WordPress API ignores every filter — `?search=`, `?tags=` and `?categories=`
are all dropped, so each of 16 taxonomies returned the same unfiltered 560
posts, and taxonomy discovery came back with "IPL" and "Fifa World Cup 2022".
Measured cost: ~9,000 fetches, 1 article kept. It is disabled in
`run_outlets.sh`; do not re-add it without a different seam.

---

## Labels

Two label columns, and they answer different questions.

`relevance` — the editorial label, added by `relabel_corpus.py`:

| Value | Meaning |
|---|---|
| `core` | names the event outright (कुंभमेळ / सिंहस्थ / kumbh mela), Nashik-anchored |
| `impact` | no event term, but a Nashik-area anchor plus infrastructure evidence |
| `precedent` | names the event at a **rival** host city — Prayagraj, Ujjain, Haridwar. Kept because how Prayagraj 2025 was run is planning input for Nashik 2027 |
| `weak` | Nashik-anchored but marginal |
| `junk` | vetoed — labelled, never deleted |

`is_kumbh_related` — the legacy numeric tier the scrapers write at collection
time: `1` core, `2` impact, `0` none, `-1` vetoed. Kept so a relabel can print a
before/after crosstab.

`names_event` (in `kumbh_corpus.csv`) is the honest relevance signal: tier 2
means "geo word + impact word", which on a city desk matches a lot of ordinary
local news. **Filter on `names_event` or `relevance`, not on tier alone.**

### The zodiac trap

`कुंभ` on its own is **Aquarius**. Bare `कुंभ`/`kumbh` is deliberately not a core
term, and `kumbh_terms.VETO_ANYWHERE` blocks horoscope vocabulary, because
otherwise the corpus fills with astrology columns.

*Known gap:* 2 rows in `kumbh_lokmat_raw.csv` are weekly tarot columns that slip
through. They write the signs slash-separated — `(राशी : वृषभ/सिंह/वृश्चिक/कुंभ)` —
so neither `कुंभ राशी` nor `राशीभविष्य` ever forms as a substring. Both score
`names_event=0`, so filtering on that excludes them. Adding `'टॅरो'` to
`VETO_ANYWHERE` would close it.

---

## Columns

Ordered for reading: what you sort and filter on comes first, `body` last so it
does not push everything off screen.

| Column | Meaning |
|---|---|
| `source` | publisher slug, same as the filename |
| `published_iso` | publication time, ISO-8601 — the readable one |
| `relevance` | see above |
| `headline` | |
| `subheadline` | standfirst, where the publisher has one |
| `author` | byline, often blank on wire copy |
| `url` | canonical article URL |
| `matched_keywords` | terms that fired, pipe-separated — trace a false positive |
| `names_event` | 1 when an unambiguous event term appears |
| `event_terms` | which event terms fired |
| `is_kumbh_related` | legacy tier — see above |
| `body_chars` | length of body |
| `story_id` / `content_id` | identical in every row |
| `dup_group` | near-duplicate cluster id, blank when not clustered |
| `published` | same instant as `published_iso`, epoch milliseconds |
| `body` | full article text |

Near-duplicates are **flagged, never removed**: wire copy runs near-verbatim
across publishers, and `dup_group` lets you collapse it or study it.

---

## Scraper state — `data/state/`

The source of truth. Resume-safe: re-running a scraper skips everything in
`seen` and costs only new articles.

| File | Articles | URLs visited | Publishers | Size |
|---|---:|---:|---|---:|
| `kumbh_wp.sqlite` | 5,488 | 14,210 | loksatta, mymahanagar, saamana, mahaenews, navarashtra | 56.9 MB |
| `toi_state.sqlite` | 1,567 | 2,373 | timesofindia | 7.7 MB |
| `lokmat_state.sqlite` | 962 | 4,044 | lokmat | 8.9 MB |
| `multi_state.sqlite` | 706 | 992 | deshdoot | 6.9 MB |

"URLs visited" exceeds "articles" because listing pages carry site-wide trending
rails alongside their real results; those are fetched once, rejected, and never
paid for again.

---

## Raw scraper output — `data/raw/`

What each scraper wrote directly. Superseded by the corpus for analysis, useful
for debugging a single collector.

| File | Rows | Publishers | Years | Notes |
|---|---:|---|---|---|
| `kumbh_wp.csv` | 5,488 | the 5 WordPress outlets | 2022–2026 | from `run_outlets.sh` |
| `kumbh_pudhari.csv` | 1,996 | pudhari | 2021–2026 | **no body text** — headlines/metadata only, from the older `voice/scrape` collector. `make_xlsx.py` reads it from here |
| `toi_kumbh.csv` | 1,567 | timesofindia | 2025–2026 | |
| `kumbh_lokmat_raw.csv` | 962 | lokmat | 2022–2026 | 538 tier 1, 424 tier 2; not yet in the corpus |
| `multi_news.csv` | 706 | deshdoot | 2022–2026 | |

---

## Merged corpus — `data/corpus/`

| File | Rows | Contents |
|---|---:|---|
| `kumbh_corpus.csv` | 7,761 | raw merge of all state files, tier labels as each scraper wrote them |
| `kumbh_corpus_relabeled.csv` | 6,521 | after the unified relabel; adds `relevance` and `dup_group` |

The drop from 7,761 to 6,521 is the unified classifier vetoing rows the
individual scrapers had accepted under drifted rule sets — the reason
`relabel_corpus.py` exists and prints a crosstab.

---

## Publisher coverage and how each is reached

| Publisher | Language | Seam | Depth |
|---|---|---|---|
| Loksatta | Marathi | WordPress REST | 2022–2026, deepest source |
| Times of India | English | topic pages + Google News RSS windows | 2025–2026 |
| Lokmat | Marathi | topic pages, `/topics/<slug>/page/N/` | 2022–2026 |
| Deshdoot | Marathi | WordPress REST, true topic tags | 2022–2026 |
| MyMahanagar | Marathi | WordPress REST | 2022–2026 |
| Saamana | Marathi | WordPress REST | 2025–2026 |
| Mahaenews | Marathi | WordPress REST | 2022–2026 |
| Pudhari | Marathi | `voice/scrape` (Selenium search) | metadata only |
| Navarashtra | Marathi | WordPress REST — **broken filters** | 1 row |

Coverage is thin before 2025 for the English and newer sources, and heaviest
across 2025–2026: Prayagraj Mahakumbh 2025 drove national coverage while Nashik
2027 planning ramped up locally.

---

## Adding a publisher

1. `python scrapers/probe_sources.py --host <domain>` — is it WordPress? does it
   publish RSS? how deep does a topic query actually reach?
2. WordPress → just run `scrapers/wp_deep.py <base> --name <slug>`. Otherwise
   write a scraper in `scrapers/`, modelled on `lokmat_kumbh_scraper.py`.
3. Write the 13-column schema into a sqlite state file under `data/state/`, and
   label with `kumbh_terms.classify` — never a local copy of the rules.
4. Register the state file in `pipeline/build_corpus.py` → `SOURCES`.
5. Re-run the pipeline and update this README's tables from the new counts.

Two failure modes worth checking for explicitly, because both look like success:
a listing page that returns HTTP 200 with a **generic fallback** rather than your
topic, and a trailing URL number that looks like a story id but is a **section**
id shared by thousands of articles. Both are documented in
`scrapers/lokmat_kumbh_scraper.py`.
